# Media Tester

Local web-based test tool for:

- async video generation
- Gemini image generation
- OpenAI Images API compatible generation/editing with `gpt-image-2`,
  GPT Image 2.5 and 2.6 Flare/Sunburst (including `-max` aliases), and `seedream-5-pro`

Video models currently exposed in the UI include `kling-video-3.0`,
`kling-video-o3-omni`, `sora2`, `sora-v3-pro`, `sora-v3-fast`, `veo31-fast`,
and `gemini-omni-flash`.

`gemini-omni-flash` supports `16:9` / `9:16`, durations `4` / `6` / `8` /
`10` seconds, up to 5 reference images, and 1 reference video. The UI does not
show or send a resolution parameter for this model; the service handles its
output resolution internally.

`gemini-nano-banana-2.1` uses the Gemini `generateContent` endpoint. It supports
`1K`, `2K` (default), and `4K`; 14 aspect ratios (including `8:1` and `1:8`) plus
`auto`; and up to 14 reference images. Select it in the image tab and enter the
API key for an upstream server that exposes this model.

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
- `web/`: Web Frontend (HTML/JS/Tailwind)
- `tests/run_video_availability_check.py`: video test logic
- `tests/run_gemini_image_check.py`: image request logic. Gemini models use `generateContent`; GPT Image and Seedream models use `/v1/images/generations` and `/v1/images/edits`.

Notes:

- Configurations are auto-saved to the server-side SQLite database at `data/config.db`.
- Change the default login password before exposing the service on a public server.
- For OpenAI Images compatible models, leave reference images empty for text-to-image. Add image URLs to test image-to-image via `/v1/images/edits`.
