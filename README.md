# Media Tester

Local web-based test tool for:

- async video generation
- Gemini image generation
- OpenAI Images API compatible generation/editing with `gpt-image-2`,
  GPT Image 2.5 and 2.6 Flare/Sunburst (including `-max` aliases), and `seedream-5-pro`

Video models are aligned with `fish2api` (`/v1/videos` async task contract: `POST /v1/videos` + `GET /v1/videos/{task_id}`)
and cover all 25 Fish video models: `kling-4-5`, `kling-4-0`, `kling-o3-pro`, `kling-3-pro`, `kling-2-6-pro`,
`grok-imagine-video`, `minimax-h3`, `minimax-h3-max`, `minimax-h3-max-turbo`, `minimax-sol-h3`, `minimax-h3-max-recast`,
`seedance-2.5`, `seedance-2.0`, `seedance-2.0-fast`, `seedance-2.0-mini`, `seedance-1-5-pro`, `wan-3-0`, `wan-3-0-prime`,
`happy-wan`, `happy-wan-prime`, `wand-vega-1-5-pro`, `wand-vega-1-0-pro`, `gemini-omni-flash-1.2`,
`gemini-omni-flash-1.2-upscale`, `heygen-video-1`.

The video panel renders parameters dynamically from a static capability table (`VIDEO_MODEL_CAPS` in `web/app.js`):

- generation mode / variant (`variant`): auto (chosen from the provided references) or any explicit variant of the current model
  (t2v, i2v with start/end frames, reference, reference_video, reference_video_start, edit, upscale, keyframes_audio, …)
- ratio, resolution, duration, count — filtered to the official options of the selected model/variant (hidden when the variant does not take the parameter)
- prompt (optional for `kling-3-pro` and `minimax-h3-max-recast`, not used by `gemini-omni-flash-1.2-upscale`), prompt enhancement,
  negative prompt (`kling-2-6-pro` / `kling-3-pro`) and audio toggle where supported
- reference slots per role: start frame / end frame (drag an image from the gallery, drop a local image, click to upload, or paste an image URL; the slot shows a thumbnail preview with source badge and clear/replace actions), reference images (URL / local upload / gallery),
  reference video URLs + local video uploads, reference audio URLs + local audio uploads, and source video (edit / upscale / recast)
- every uploaded or external reference is stored in this app's R2 first and then passed to fish2api as a public URL

`gemini-nano-banana-2.1` uses the Gemini `generateContent` endpoint. It supports
`1K`, `2K` (default), and `4K`; 14 aspect ratios (including `8:1` and `1:8`) plus
`auto`; and up to 14 reference images. Select it in the image tab and enter the
API key for an upstream server that exposes this model.

`gemini-nano-banana-3` uses the same Gemini `generateContent` request format.
It supports `1K`, `2K`, and `4K`; the same 14 aspect ratios (including `8:1`
and `1:8`) plus `auto`; and up to 14 reference images. It has its own saved API
key field in the image tab.

GPT Image 2.6 models are `gpt-image-2.6-flare`, `gpt-image-2.6-sunburst`,
`gpt-image-2.6-flare-max`, and `gpt-image-2.6-sunburst-max`. Standard models
offer `low`, `medium`, and `high`; `-max` adds `xhigh` and `max` without
forcing the highest quality. All four offer `1K`, `2K`, and `4K`, 12 aspect
ratios (including `4:5` and `6:5`), and up to 16 reference images. Each model
has its own saved API key field in the image tab.

For GPT Image 2, 2.5, and 2.6 (including `-max`), and Seedream 5 Pro, the tester
combines the selected resolution and ratio into the OpenAI Images `size` field
for generation and edits. For example, `2K` and `9:16` become
`"size": "1152x2048"`. No separate `aspect_ratio` is sent. Seedream remains limited
to `1K` and `2K`, and also supports `9:21` (e.g. `"size": "960x2240"` at `2K`).

### AI chat sidebar

The right side has a collapsible AI chat rail. The chat UI (message bubbles, streaming output, Markdown,
stop button) is rendered by the bundled [deep-chat](https://deepchat.dev) web component
(`web/vendor/deepChat.js`, MIT); conversations, context compression and memory are handled by this app's backend.

Configure the providers in **系统配置 → AI 对话模型** (stored in `data/config.db` as `config.chatProviders`):

- **DeepSeek**: Base URL (default `https://api.deepseek.com`) + API Key + optional model list
- **GPT**: Base URL (default `https://api.openai.com/v1`, also works with any OpenAI-compatible relay) + API Key + optional model list

API keys stay on the server and are never sent back to the browser. When the model list is left empty the backend
fetches `{baseUrl}/models` and filters out non-chat models; if that fails it falls back to the provider default models
and shows the error. Saving the system configuration refreshes the model picker in the chat rail. The general proxy
setting (`启用代理` + `代理地址`) is used for upstream chat requests; disable it for local/plain-HTTP relays.

Chat features:

- conversation list (switch / rename / delete), model picker per conversation, Enter to send / Shift+Enter for newline, stop button
- streaming replies with reasoning folded into the reply bubble (`reasoning_content` is stored with the message), token usage shown in the footer
- **long conversations**: every message is kept in `data/chat.db`. Before a request is sent, if the estimated input
  exceeds ~72% of the context budget (default 32000 tokens, configurable 4000–200000), older messages plus the previous
  rolling summary are merged into a new summary by a cheap summary model (defaults to another configured provider, or
  pick one explicitly in 对话设置). Raw messages are never deleted; the UI still shows the full history.
- **long-term memory**: when history is compressed the backend also extracts durable user facts/preferences into
  `chat_memories`; memories can be added, enabled/disabled or deleted in the chat panel and are injected into the
  system prompt on every request.
- **image messages**: click the image button in the input bar, paste an image, or drop image files; up to 4 images per
  message (configurable). Images are compressed on the server with Pillow before being sent to the model (longest side
  ≤ 1568 px, JPEG quality 85, target ≤ 600 KB with automatic quality/size fallback, EXIF orientation applied, alpha
  flattened on white, max 20 MB per original image). Compressed images are stored in `data/chat_uploads/{id}.jpg` with
  metadata in `chat_attachments`; the chat panel replays them via `GET /api/chat/uploads/{id}`. Image messages are sent as
  OpenAI multimodal content (`image_url` data URLs); only the most recent N images (default 6, ≤ 4 MB total) are resent on
  later turns, older ones become `[图片]` placeholders in the context while staying visible in history. The footer shows
  the compression result (e.g. `图片已压缩：12.37 MB → 586 KB（2 张）`).
- settings panel: system prompt, auto summary toggle, auto memory toggle, summary model, context budget, image
  compression (max side / JPEG quality / max images per message / history images resent)

Chat backend endpoints (all require login): `GET /api/chat/models`, `/api/chat/conversations` (list/create),
`/api/chat/conversations/{id}` (get/patch/delete), `POST /api/chat/conversations/{id}/messages` (JSON for text or
multipart/form-data with `content` + repeated `files` for images; SSE stream), `GET /api/chat/uploads/{id}` (compressed
chat image), `/api/chat/memories` (list/create/patch/delete), `/api/chat/settings` (get/put).
Chat data lives in `data/chat.db` (with `chat_uploads/` for compressed images); the existing `./data` volume in
`docker-compose.yml` already persists it.

Run:

Copy `.env.example` to `.env` and fill in the R2 credentials before starting.
R2 configuration is backend-only; credentials are never sent to the browser.

Double click `start.bat` on Windows.
Or manually via terminal:
```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app:app --host 0.0.0.0 --port 5800
```
Then open `http://127.0.0.1:5800` in your browser.

Default login:

- Username: `admin`
- Password: `admin`

Change the login username/password from the system configuration button in the top-right corner after signing in.

Docker:

```bash
docker compose up -d --build
```

Then open `http://server-ip:5800`.

### Task lifecycle and stuck previews

- Generating previews stay visible across gallery filters. **结束跟踪** ends local tracking,
  records the reason under **报错**, and stops browser polling; it does not cancel or refund
  an upstream generation. The original logs, remote task ID and any asset links are retained.
- Task status and final asset metadata are committed together. Late responses cannot overwrite
  an already ended task. Video polling also checks whether local tracking has ended.
- A watchdog checks total deadlines every 15 seconds: images default to 20 minutes, videos
  to 60 minutes (including submission, polling and storage). Override with
  `IMAGE_TASK_TIMEOUT_SECONDS` / `VIDEO_TASK_TIMEOUT_SECONDS` in the server environment.
- On startup, interrupted tasks are reconciled before accepting requests. Existing R2 assets
  are checked and restored to completed; other interrupted tasks become errors with an explanation.
  Remote video IDs are retained for result recovery; startup does not automatically resubmit or
  recover upstream video jobs.
- Run **one Uvicorn worker / one app container per database**, as in the supplied Dockerfile.
  Startup reconciliation assumes that an earlier executor has stopped; multiple workers sharing
  this SQLite database would require execution ownership/leases first.

Generated images, videos, thumbnails, and reference images/video/audio are stored
in Cloudflare R2. Images and image edits use memory buffers; videos are streamed
to multipart uploads with bounded memory. Video thumbnail extraction reads the
R2 URL and writes JPEG bytes to a pipe. The application does not create media
files in `downloads/` or `uploads/`. HTTP multipart parsing may use automatically
cleaned request-scoped temporary buffers; these are not a media library.

Reference images use R2 HTTPS URLs directly, including when reusing gallery
images. External reference URLs are imported into R2. The frontend no longer
requires a public address for the application server. Treat R2 asset URLs as
public. Downloads stream from R2 through an authenticated attachment endpoint.
Legacy `/downloads/...` URLs redirect to the corresponding R2 legacy object.

Runtime settings, API keys, and task metadata are stored in `data/config.db`.
Compose mounts only `./data`; it does not mount local media directories.

R2 environment variables:

```dotenv
R2_ACCESS_KEY_ID=your-access-key
R2_SECRET_ACCESS_KEY=your-secret-key
R2_ENDPOINT=https://your-account.r2.cloudflarestorage.com
R2_BUCKET=my-media
R2_PUBLIC_BASE_URL=https://pixelhublabs.online
R2_PREFIX=media-tester
```

### Migrate an existing installation

Use the new image with the existing `downloads/` temporarily mounted at
`/legacy-downloads`. Keep `data/` mounted at `/app/data` and inject `.env`.
The tool uploads to `media-tester/legacy/`, checkpoints a resumable manifest,
and verifies SHA-256 through public URLs when `--verify-public` is supplied.

```bash
python tools/migrate_to_r2.py --phase upload --source /legacy-downloads --verify-public
# Stop the web process before finalizing. A timestamped SQLite backup is made.
python tools/migrate_to_r2.py --phase finalize --source /legacy-downloads --verify-public
python tools/migrate_to_r2.py --phase verify
```

Finalization updates task media/thumbnail URLs, saved reference selections and
historical request URLs. Duplicated embedded media in diagnostics is summarized,
then SQLite is compacted. The backup preserves the original database. Source
media is never deleted by this tool. After validation it can be retained in an
offline backup; the running application does not need it.

Run `python tools/verify_r2.py` to exercise real image/reference/thumbnail storage,
9 MiB multipart uploads, and (when FFmpeg is available) real MP4 streaming,
thumbnail extraction and Range reads. Test objects are removed automatically.

Files:

- `app.py`: FastAPI Web Server
- `chat_backend.py`: AI chat backend (OpenAI-compatible streaming proxy, SQLite conversations/rolling summary/long-term memory, server-side image compression for chat attachments)
- `web/`: Web Frontend (HTML/JS/Tailwind); `web/chat.js` is the right-side chat panel, `web/vendor/deepChat.js` is the bundled deep-chat component
- `tests/test_chat_backend.py`: chat tests (provider discovery, store, SSE API, summary compression, memory extraction)
- `tests/test_chat_images.py`: chat image tests (compression, multipart upload, attachment replay, history image limit, summary placeholders)
- `tests/run_video_availability_check.py`: video test logic
- `tests/run_gemini_image_check.py`: image request logic. Gemini models use `generateContent`; GPT Image and Seedream models use `/v1/images/generations` and `/v1/images/edits`.

Notes:

- Configurations are auto-saved to the server-side SQLite database at `data/config.db` (chat provider keys are part of it; chat history/memories are in `data/chat.db`).
- Change the default login password before exposing the service on a public server.
- For OpenAI Images compatible models, leave reference images empty for text-to-image. Add image URLs to test image-to-image via `/v1/images/edits`.
## 对话创作

在 AI 对话顶部选择「仅对话」「确认生成」（默认）或「自动生成」。后两者使用原生 Function Calling，同条消息的并行与连续调用合计最多 10 项。确认模式可以逐项编辑或一次确认本批草稿。自动模式收到有效工具事件后由当前浏览器排队提交，刷新不会重放。未提交的草稿可从「待确认」恢复，已提交的任务在画廊查看。生成调用沿用系统配置中的模型密钥，支持文字、图片参考和首尾帧，具体以模型能力为准。

示例：「生成一张 9:16 的城市雨夜，2K」→「用图1做5秒推镜头视频」。上传和草稿共用会话内编号。新上传的原件随会话保存在 `data/chat_uploads`，发送给聊天模型的是压缩图；旧附件没有原件时使用已有压缩图。删除会话不删除画廊作品。结束跟踪只结束本地跟踪。

修改 `web/app.js` 模型能力表或模型密钥映射后，执行 `node scripts/export_creation_models.cjs` 更新后端目录，用 `node scripts/export_creation_models.cjs --check` 检查一致性。
