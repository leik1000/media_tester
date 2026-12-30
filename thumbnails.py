"""Aspect-preserving previews and resumable R2 backfill (python thumbnails.py)."""
import io
import logging
import sqlite3
import subprocess
import uuid
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageOps
import r2_storage as r2


def ensure_dimensions(conn):
    columns = {row[1] for row in conn.execute('PRAGMA table_info(media_tasks)')}
    for name in ('thumbnail_width', 'thumbnail_height'):
        if name not in columns:
            conn.execute(f'ALTER TABLE media_tasks ADD COLUMN {name} INTEGER')


def image_thumbnail(data, asset_id):
    with Image.open(io.BytesIO(data)) as source:
        source.thumbnail((480, 480), Image.Resampling.LANCZOS)
        image = ImageOps.exif_transpose(source)
        output = io.BytesIO()
        image.save(output, 'WEBP', quality=80)
    name = f'thumb_{asset_id}.webp'
    key = r2.object_key('thumbnails/v2', name)
    asset = r2.upload_bytes(output.getvalue(), key, 'image/webp')
    return dict(thumbnail_url=asset['url'], thumbnail_filename=name,
                thumbnail_object_key=asset['object_key'], thumbnail_width=image.width,
                thumbnail_height=image.height)


def video_thumbnail(url, asset_id):
    # Apply rotation and display aspect ratio before converting to square pixels.
    filters = "scale=w='max(1,round(min(iw,min(480,480*dar))))':h='max(1,round(min(iw,min(480,480*dar))/dar))',setsar=1"
    for seek in ('1', '0'):
        result = subprocess.run([
            'ffmpeg', '-nostdin', '-loglevel', 'error', '-ss', seek, '-i', url,
            '-vf', filters, '-frames:v', '1', '-threads', '1', '-f', 'image2pipe',
            '-vcodec', 'png', 'pipe:1'], capture_output=True, timeout=30)
        if result.returncode == 0 and result.stdout:
            return image_thumbnail(result.stdout, asset_id)
    raise ValueError('No video frame')


def backfill_one(conn, row):
    task_id, kind, key, old_url = row
    asset_id = uuid.uuid4().hex
    if kind == 'video':
        url = r2.client().generate_presigned_url('get_object', Params={
            'Bucket': r2.settings()['bucket'], 'Key': key}, ExpiresIn=300)
        thumb = video_thumbnail(url, asset_id)
    else:
        with closing(r2.open_object(key)['Body']) as body:
            thumb = image_thumbnail(body.read(), asset_id)
    info = r2.head(thumb['thumbnail_object_key'])
    if not info or info['ContentLength'] <= 0 or info['ContentType'] != 'image/webp':
        raise ValueError('Thumbnail verification failed')
    with conn:
        updated = conn.execute('''UPDATE media_tasks SET thumbnail_url=:thumbnail_url,
            thumbnail_object_key=:thumbnail_object_key, thumbnail_filename=:thumbnail_filename,
            thumbnail_width=:thumbnail_width, thumbnail_height=:thumbnail_height
            WHERE id=:id AND status='completed' AND object_key=:key AND thumbnail_url IS :old
            AND thumbnail_width IS NULL''', {**thumb, 'id': task_id, 'key': key, 'old': old_url})
        return updated.rowcount


def backfill(db):
    with closing(sqlite3.connect(db, timeout=20)) as conn:
        ensure_dimensions(conn)
        rows = conn.execute('''SELECT id,type,object_key,thumbnail_url FROM media_tasks
            WHERE status='completed' AND object_key IS NOT NULL AND thumbnail_width IS NULL
            ORDER BY created_at DESC, id DESC''').fetchall()
        done = 0
        for i, row in enumerate(rows, 1):
            try:
                done += backfill_one(conn, row)
            except Exception as exc:
                logging.warning('Skipped %s: %s', row[0], type(exc).__name__)
            if i % 50 == 0 or i == len(rows):
                print(f'{i}/{len(rows)}, verified and updated: {done}', flush=True)
        return len(rows) - done


if __name__ == '__main__':
    import argparse
    import os
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', required=True)
    parser.parse_args()
    db = Path('data/config.db').resolve(strict=True)
    backup = db.with_name(f'config.before-thumbnails-{uuid.uuid4().hex[:10]}.db')
    os.umask(0o077)
    with closing(sqlite3.connect(db)) as src, closing(sqlite3.connect(backup)) as dest:
        src.backup(dest)
        if dest.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('Invalid backup')
    print('Backup:', backup, flush=True)
    raise SystemExit(int(bool(backfill(db))))
