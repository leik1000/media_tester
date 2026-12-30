import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app as media_app


class TaskLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for name, value in (("CONFIG_DB_PATH", Path(directory.name) / "config.db"), ("tasks_store", {})):
            patcher = patch.object(media_app, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        media_app.init_config_db()
        self.settings = {"model": "test", "prompt": "test", "request_timeout": 10}

    def create(self, task_id, kind="image"):
        media_app.db_create_task(task_id, kind, self.settings)
        store = {"type": kind, "status": "pending", "logs": []}
        media_app.tasks_store[task_id] = store
        return store

    def test_manual_end_is_idempotent_and_keeps_diagnostics(self):
        self.create("task", "video")
        media_app.db_update_task("task", status="running", remote_task_id="remote", logs=["submitted"])
        self.assertTrue(media_app.end_task_tracking("task", "manual"))
        self.assertFalse(media_app.end_task_tracking("task", "again"))
        task = media_app.db_get_task("task")
        self.assertEqual(task["status"], "error")
        self.assertEqual(task["apiTaskId"], "remote")
        self.assertEqual(task["logs"], ["submitted", "[系统] manual"])
        self.assertNotIn("task", media_app.tasks_store)
        self.assertIsNotNone(task["finishedAt"])

    def test_end_before_worker_starts_does_not_call_upstream(self):
        for kind, runner in (("image", media_app.run_image_task), ("video", media_app.run_video_task)):
            self.create(kind, kind)
            media_app.end_task_tracking(kind, "manual")
            with patch.object(media_app.image_runner, "create_image") as image, patch.object(media_app.video_runner, "create_task") as video:
                runner(kind, self.settings)
                image.assert_not_called()
                video.assert_not_called()

    def test_late_success_and_failure_cannot_overwrite_manual_end(self):
        for terminal in ("completed", "error", "failed"):
            store = self.create(terminal)
            media_app.end_task_tracking(terminal, "manual")
            store.update(error="late error", logs=["late logs"])
            media_app.db_mark_finished(terminal, store, terminal, local_url="https://test/late.png")
            task = media_app.db_get_task(terminal)
            self.assertEqual((task["status"], task["error"], task["url"]), ("error", "manual", None))
            with self.assertRaises(media_app.TaskTrackingEnded):
                media_app.db_mark_started(terminal, store)

    def test_manual_end_during_upload_wins_atomic_completion(self):
        self.create("task")

        def upload(*args):
            media_app.end_task_tracking("task", "manual")
            return {"url": "https://test/image.png", "filename": "image.png"}

        with patch.object(media_app.image_runner, "build_payload", return_value={}), \
             patch.object(media_app.image_runner, "create_image", return_value={}), \
             patch.object(media_app.image_runner, "extract_inline_image", return_value=(b"png", "image/png")), \
             patch.object(media_app, "save_image_asset", side_effect=upload):
            media_app.run_image_task("task", self.settings)
        task = media_app.db_get_task("task")
        self.assertEqual((task["status"], task["error"], task["url"]), ("error", "manual", None))

    def test_completed_task_is_not_changed_by_late_stop_request(self):
        store = self.create("task")
        media_app.db_mark_finished("task", store, "completed", local_url="https://test/image.png")
        self.assertFalse(media_app.end_task_tracking("task", "manual"))
        self.assertEqual(media_app.db_get_task("task")["status"], "completed")

    def test_deadline_only_ends_overdue_active_tasks(self):
        self.create("expired")
        self.create("healthy")
        store = self.create("done")
        media_app.db_mark_finished("done", store, "completed")
        with media_app.config_connection() as conn:
            conn.execute("UPDATE media_tasks SET deadline_at = ? WHERE id IN ('expired', 'done')", (time.time() - 1,))
        media_app.expire_overdue_tasks()
        self.assertEqual(media_app.db_get_task("expired")["status"], "error")
        self.assertIn("超过总时限", media_app.db_get_task("expired")["error"])
        self.assertEqual(media_app.db_get_task("healthy")["status"], "pending")
        self.assertEqual(media_app.db_get_task("done")["status"], "completed")

    def test_startup_restores_verified_asset_and_closes_orphans(self):
        self.create("saved")
        self.create("lost")
        media_app.db_update_task("saved", status="running", local_url="https://test/image.png", object_key="image.png")
        media_app.tasks_store.clear()  # Simulate a fresh process.
        with patch.object(media_app.r2, "head", return_value={"ContentLength": 123, "ContentType": "image/png"}) as head:
            media_app.reconcile_interrupted_tasks()
            media_app.reconcile_interrupted_tasks()
        head.assert_called_once_with("image.png")
        self.assertEqual(media_app.db_get_task("saved")["status"], "completed")
        self.assertIsNone(media_app.db_get_task("saved")["durationSeconds"])
        self.assertEqual(media_app.db_get_task("lost")["status"], "error")
        self.assertEqual(media_app.db_list_tasks()["active_tasks"], [])

    def test_missing_asset_does_not_become_success(self):
        self.create("missing")
        media_app.db_update_task("missing", local_url="https://test/missing.png", object_key="missing.png")
        with patch.object(media_app.r2, "head", return_value=None):
            media_app.reconcile_interrupted_tasks()
        task = media_app.db_get_task("missing")
        self.assertEqual(task["status"], "error")
        self.assertEqual(task["url"], "https://test/missing.png")

    def test_video_poll_checks_local_tracking_and_accepts_upstream_error(self):
        self.create("video", "video")
        settings = {**self.settings, "timeout": 60, "base_url": "https://test", "status_path": "/{task_id}",
                    "check_active": lambda: media_app.check_task_active("video")}
        media_app.end_task_tracking("video", "manual")
        with patch.object(media_app.video_runner, "request_json") as request:
            with self.assertRaises(media_app.TaskTrackingEnded):
                media_app.video_runner.poll_task(settings, "remote")
            request.assert_not_called()
        settings.pop("check_active")
        for status in ("error", "cancelled", "canceled"):
            with patch.object(media_app.video_runner, "request_json", return_value=(None, {"status": status})):
                self.assertEqual(media_app.video_runner.poll_task(settings, "remote")["status"], status)

    def test_endpoint_requires_login_and_returns_terminal_task(self):
        self.create("task")
        client = TestClient(media_app.app)
        self.addCleanup(client.close)
        with patch.object(media_app, "is_authenticated", return_value=False):
            self.assertEqual(client.post("/api/task/task/end-tracking").status_code, 401)
        with patch.object(media_app, "is_authenticated", return_value=True):
            response = client.post("/api/task/task/end-tracking")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["task"]["status"], "error")
            self.assertFalse(client.post("/api/task/task/end-tracking").json()["changed"])
            self.assertEqual(client.post("/api/task/missing/end-tracking").status_code, 404)

    def test_application_startup_reconciles_before_serving(self):
        self.create("old")
        media_app.tasks_store.clear()
        with TestClient(media_app.app) as client, patch.object(media_app, "is_authenticated", return_value=True):
            response = client.get("/api/tasks?filter=assets")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["active_tasks"], [])
            self.assertEqual(media_app.db_get_task("old")["status"], "error")


if __name__ == "__main__":
    unittest.main()
