from __future__ import annotations

import mimetypes
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
ALLOWED_EXTENSIONS = {
    "7z", "aac", "ai", "apk", "avi", "bin", "bmp", "bz2", "c", "csv",
    "css", "doc", "docx", "eot", "epub", "flac", "gif", "go", "gz", "heic",
    "htm", "html", "ico", "ics", "jpeg", "jpg", "js", "json", "m4a", "m4v",
    "md", "mkv", "mov", "mp3", "mp4", "mpeg", "odp", "ods", "odt", "ogg",
    "otf", "pdf", "php", "png", "ppt", "pptx", "psd", "py", "rar", "rtf",
    "sh", "sql", "svg", "tar", "tif", "tiff", "ts", "ttf", "txt", "wav",
    "webm", "webp", "woff", "woff2", "xls", "xlsx", "xml", "yaml", "yml",
    "zip",
}
_storage_lock = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def _initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(path) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                parent_id TEXT REFERENCES items(id) ON DELETE SET NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('file', 'folder')),
                stored_name TEXT,
                size INTEGER NOT NULL DEFAULT 0,
                mime_type TEXT,
                starred INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT,
                original_parent_id TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_id, deleted_at);
            CREATE INDEX IF NOT EXISTS idx_items_deleted ON items(deleted_at);
            """
        )


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder="frontend", static_url_path="/static")
    app.config.from_mapping(
        DATABASE=str(BASE_DIR / "database" / "goofydrive.db"),
        UPLOAD_DIR=str(BASE_DIR / "storage" / "uploads"),
        TRASH_DIR=str(BASE_DIR / "storage" / "trash"),
        MAX_CONTENT_LENGTH=int(os.environ.get("GOOFYDRIVE_MAX_UPLOAD_BYTES", str(1024 * 1024 * 1024))),
        MAX_FILE_SIZE=int(os.environ.get("GOOFYDRIVE_MAX_UPLOAD_BYTES", str(1024 * 1024 * 1024))),
        STORAGE_LIMIT=int(os.environ.get("GOOFYDRIVE_STORAGE_LIMIT_BYTES", "0")),
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["TRASH_DIR"]).mkdir(parents=True, exist_ok=True)
    _initialize_database(Path(app.config["DATABASE"]))

    def connect() -> sqlite3.Connection:
        return _connect(Path(app.config["DATABASE"]))

    def item_path(item: sqlite3.Row, deleted: bool = False) -> Path:
        stored_name = item["stored_name"]
        if not stored_name or Path(stored_name).name != stored_name:
            abort(404)
        root = Path(app.config["TRASH_DIR"] if deleted else app.config["UPLOAD_DIR"]).resolve()
        target = (root / stored_name).resolve()
        if target.parent != root:
            abort(404)
        return target

    def get_item(item_id: str, include_deleted: bool = False) -> sqlite3.Row:
        with connect() as db:
            row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None or (row["deleted_at"] and not include_deleted):
            abort(404, description="Item not found")
        return row

    def require_folder(parent_id: str | None) -> None:
        if parent_id is None:
            return
        folder = get_item(parent_id)
        if folder["kind"] != "folder":
            abort(400, description="Destination must be a folder")

    def item_json(item: sqlite3.Row) -> dict:
        return {
            "id": item["id"],
            "parent_id": item["parent_id"],
            "name": item["name"],
            "kind": item["kind"],
            "size": item["size"],
            "mime_type": item["mime_type"],
            "starred": bool(item["starred"]),
            "created_at": item["created_at"],
            "updated_at": item["updated_at"],
            "deleted_at": item["deleted_at"],
            "share_url": f"/?share={item['id']}",
        }

    def descendants(db: sqlite3.Connection, folder_id: str) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        stack = [folder_id]
        while stack:
            current = stack.pop()
            children = db.execute(
                "SELECT * FROM items WHERE parent_id = ? AND deleted_at IS NULL", (current,)
            ).fetchall()
            rows.extend(children)
            stack.extend(row["id"] for row in children if row["kind"] == "folder")
        return rows

    def disk_usage() -> int:
        total = 0
        for directory in (Path(app.config["UPLOAD_DIR"]), Path(app.config["TRASH_DIR"])):
            for root, _, filenames in os.walk(directory):
                for filename in filenames:
                    try:
                        total += (Path(root) / filename).stat().st_size
                    except OSError:
                        continue
        return total

    @app.after_request
    def secure_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; frame-src 'self'; "
            "object-src 'self'; base-uri 'self'; form-action 'self'"
        )
        return response

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify(error="Upload exceeds the configured request size limit"), 413

    @app.errorhandler(HTTPException)
    def api_http_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return error

    @app.get("/")
    def index():
        return send_from_directory(BASE_DIR / "frontend", "index.html")

    @app.get("/favicon.svg")
    def favicon():
        return send_from_directory(BASE_DIR / "frontend", "favicon.svg", mimetype="image/svg+xml")

    @app.get("/api/items")
    def list_items():
        parent_id = request.args.get("parent_id") or None
        sort = request.args.get("sort", "name")
        order = "DESC" if request.args.get("order", "asc").lower() == "desc" else "ASC"
        columns = {"name": "name COLLATE NOCASE", "date": "updated_at", "size": "size"}
        if sort not in columns:
            abort(400, description="Unsupported sort field")
        if parent_id:
            require_folder(parent_id)
        with connect() as db:
            rows = db.execute(
                f"SELECT * FROM items WHERE parent_id IS ? AND deleted_at IS NULL "
                f"ORDER BY CASE kind WHEN 'folder' THEN 0 ELSE 1 END, {columns[sort]} {order}",
                (parent_id,),
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.get("/api/items/<item_id>")
    def item_detail(item_id: str):
        item = get_item(item_id)
        return jsonify(item=item_json(item))

    @app.get("/api/search")
    def search():
        query = request.args.get("q", "").strip()
        if not query:
            return jsonify(items=[])
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE deleted_at IS NULL AND name LIKE ? "
                "ORDER BY updated_at DESC LIMIT 300",
                (f"%{query[:200]}%",),
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.get("/api/recent")
    def recent():
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 100"
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.get("/api/starred")
    def starred():
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE deleted_at IS NULL AND starred = 1 "
                "ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.post("/api/folders")
    def create_folder():
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        parent_id = data.get("parent_id") or None
        if not name or len(name) > 255 or name in {".", ".."} or any(ord(char) < 32 for char in name):
            abort(400, description="Enter a valid folder name (1–255 characters)")
        require_folder(parent_id)
        item_id = uuid.uuid4().hex
        now = _now()
        with connect() as db:
            db.execute(
                "INSERT INTO items (id, parent_id, name, kind, created_at, updated_at) "
                "VALUES (?, ?, ?, 'folder', ?, ?)",
                (item_id, parent_id, name, now, now),
            )
        return jsonify(item=item_json(get_item(item_id))), 201

    @app.get("/api/folders")
    def list_folders():
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE kind = 'folder' AND deleted_at IS NULL "
                "ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.post("/api/upload")
    def upload():
        files = request.files.getlist("files")
        parent_id = request.form.get("parent_id") or None
        if not files or all(not file.filename for file in files):
            abort(400, description="Choose at least one file")
        require_folder(parent_id)
        results, errors = [], []
        upload_root = Path(app.config["UPLOAD_DIR"])
        max_file_size = int(app.config["MAX_FILE_SIZE"])
        with _storage_lock:
            for file in files:
                original = file.filename or ""
                safe_name = secure_filename(original)
                ext = Path(safe_name).suffix.lower().lstrip(".")
                if not safe_name or len(original) > 255 or ext not in ALLOWED_EXTENSIONS:
                    errors.append({"name": original, "error": "Unsupported or invalid file extension"})
                    continue
                stored_name = f"{uuid.uuid4().hex}{Path(safe_name).suffix.lower()}"
                target = upload_root / stored_name
                try:
                    for _ in range(5):
                        try:
                            with target.open("xb") as output:
                                file.save(output)
                            break
                        except FileExistsError:
                            stored_name = f"{uuid.uuid4().hex}{Path(safe_name).suffix.lower()}"
                            target = upload_root / stored_name
                    else:
                        errors.append({"name": original, "error": "Could not allocate a unique storage name"})
                        continue
                    size = target.stat().st_size
                    if size > max_file_size:
                        target.unlink(missing_ok=True)
                        errors.append({"name": original, "error": "File exceeds the configured per-file limit"})
                        continue
                    limit = int(app.config["STORAGE_LIMIT"])
                    if limit and disk_usage() > limit:
                        target.unlink(missing_ok=True)
                        errors.append({"name": original, "error": "GoofyDrive storage limit reached"})
                        continue
                    item_id = uuid.uuid4().hex
                    now = _now()
                    mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
                    with connect() as db:
                        db.execute(
                            "INSERT INTO items "
                            "(id, parent_id, name, kind, stored_name, size, mime_type, created_at, updated_at) "
                            "VALUES (?, ?, ?, 'file', ?, ?, ?, ?, ?)",
                            (item_id, parent_id, original, stored_name, size, mime_type, now, now),
                        )
                    results.append(item_json(get_item(item_id)))
                except OSError as error:
                    target.unlink(missing_ok=True)
                    errors.append({"name": original, "error": str(error)})
                except sqlite3.Error:
                    target.unlink(missing_ok=True)
                    raise
        return jsonify(items=results, errors=errors), 201 if results else 400

    @app.patch("/api/items/<item_id>")
    def update_item(item_id: str):
        item = get_item(item_id)
        data = request.get_json(silent=True) or {}
        updates: dict[str, object] = {"updated_at": _now()}
        if "name" in data:
            name = str(data["name"]).strip()
            if not name or len(name) > 255 or name in {".", ".."} or any(ord(c) < 32 for c in name):
                abort(400, description="Enter a valid name (1–255 characters)")
            updates["name"] = name
        if "starred" in data:
            updates["starred"] = int(bool(data["starred"]))
        if "parent_id" in data:
            parent_id = data["parent_id"] or None
            require_folder(parent_id)
            if item["kind"] == "folder" and parent_id:
                with connect() as db:
                    if parent_id == item_id or any(
                        row["id"] == parent_id for row in descendants(db, item_id)
                    ):
                        abort(400, description="A folder cannot be moved inside itself")
            updates["parent_id"] = parent_id
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with connect() as db:
            db.execute(
                f"UPDATE items SET {assignments} WHERE id = ?",
                (*updates.values(), item_id),
            )
        return jsonify(item=item_json(get_item(item_id)))

    @app.delete("/api/items/<item_id>")
    def trash_item(item_id: str):
        item = get_item(item_id)
        deleted_at = _now()
        with _storage_lock:
            with connect() as db:
                rows = [item]
                if item["kind"] == "folder":
                    rows += descendants(db, item_id)
                for row in rows:
                    if row["kind"] == "file":
                        source = item_path(row)
                        target = item_path(row, deleted=True)
                        stored_name = row["stored_name"]
                        if target.exists():
                            while True:
                                stored_name = f"{uuid.uuid4().hex}{Path(row['stored_name']).suffix}"
                                target = Path(app.config["TRASH_DIR"]) / stored_name
                                if not target.exists():
                                    break
                            db.execute("UPDATE items SET stored_name = ? WHERE id = ?", (stored_name, row["id"]))
                        if source.exists():
                            os.rename(source, target)
                    db.execute(
                        "UPDATE items SET deleted_at = ?, original_parent_id = parent_id WHERE id = ?",
                        (deleted_at, row["id"]),
                    )
        return "", 204

    @app.get("/api/trash")
    def list_trash():
        with connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE deleted_at IS NOT NULL AND "
                "(original_parent_id IS NULL OR original_parent_id NOT IN "
                "(SELECT id FROM items WHERE deleted_at IS NOT NULL)) "
                "ORDER BY deleted_at DESC"
            ).fetchall()
        return jsonify(items=[item_json(row) for row in rows])

    @app.post("/api/trash/<item_id>/restore")
    def restore_item(item_id: str):
        item = get_item(item_id, include_deleted=True)
        if not item["deleted_at"]:
            abort(400, description="Item is not in Trash")
        with _storage_lock, connect() as db:
            rows = [item]
            if item["kind"] == "folder":
                rows += db.execute(
                    "WITH RECURSIVE tree(id) AS (SELECT id FROM items WHERE parent_id = ? "
                    "UNION ALL SELECT i.id FROM items i JOIN tree t ON i.parent_id = t.id) "
                    "SELECT i.* FROM items i JOIN tree t ON i.id = t.id WHERE i.deleted_at IS NOT NULL",
                    (item_id,),
                ).fetchall()
            parent = item["original_parent_id"]
            if parent:
                parent_row = db.execute(
                    "SELECT deleted_at, kind FROM items WHERE id = ?", (parent,)
                ).fetchone()
                if not parent_row or parent_row["deleted_at"] or parent_row["kind"] != "folder":
                    parent = None
            for row in rows:
                if row["kind"] == "file":
                    source = item_path(row, deleted=True)
                    target = item_path(row)
                    if target.exists():
                        stored_name = f"{uuid.uuid4().hex}{Path(row['stored_name']).suffix}"
                        target = Path(app.config["UPLOAD_DIR"]) / stored_name
                        while target.exists():
                            stored_name = f"{uuid.uuid4().hex}{Path(row['stored_name']).suffix}"
                            target = Path(app.config["UPLOAD_DIR"]) / stored_name
                        db.execute("UPDATE items SET stored_name = ? WHERE id = ?", (stored_name, row["id"]))
                    if source.exists():
                        os.rename(source, target)
                db.execute(
                    "UPDATE items SET deleted_at = NULL, parent_id = ?, updated_at = ? WHERE id = ?",
                    (parent if row["id"] == item_id else row["parent_id"], _now(), row["id"]),
                )
        return jsonify(item=item_json(get_item(item_id)))

    @app.delete("/api/trash/<item_id>")
    def permanently_delete(item_id: str):
        item = get_item(item_id, include_deleted=True)
        if not item["deleted_at"]:
            abort(400, description="Item is not in Trash")
        with _storage_lock, connect() as db:
            rows = [item]
            if item["kind"] == "folder":
                rows += db.execute(
                    "WITH RECURSIVE tree(id) AS (SELECT id FROM items WHERE parent_id = ? "
                    "UNION ALL SELECT i.id FROM items i JOIN tree t ON i.parent_id = t.id) "
                    "SELECT i.* FROM items i JOIN tree t ON i.id = t.id",
                    (item_id,),
                ).fetchall()
            for row in rows:
                if row["kind"] == "file":
                    item_path(row, deleted=True).unlink(missing_ok=True)
                db.execute("DELETE FROM items WHERE id = ?", (row["id"],))
        return "", 204

    @app.delete("/api/trash")
    def empty_trash():
        with _storage_lock, connect() as db:
            rows = db.execute("SELECT * FROM items WHERE deleted_at IS NOT NULL").fetchall()
            for row in rows:
                if row["kind"] == "file":
                    item_path(row, deleted=True).unlink(missing_ok=True)
            db.execute("DELETE FROM items WHERE deleted_at IS NOT NULL")
        return "", 204

    @app.get("/api/files/<item_id>/download")
    def download(item_id: str):
        item = get_item(item_id)
        if item["kind"] != "file":
            abort(400, description="Folders cannot be downloaded as files")
        path = item_path(item)
        if not path.is_file():
            abort(404, description="Stored file is missing")
        return send_file(path, as_attachment=True, download_name=item["name"], mimetype=item["mime_type"])

    @app.get("/api/files/<item_id>/preview")
    def preview(item_id: str):
        item = get_item(item_id)
        if item["kind"] != "file":
            abort(400, description="Folders cannot be previewed")
        path = item_path(item)
        if not path.is_file():
            abort(404, description="Stored file is missing")
        mime_type = item["mime_type"] or "application/octet-stream"
        extension = Path(item["name"]).suffix.lower()
        supported_text = {".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml", ".html", ".htm", ".css", ".js", ".py", ".sql", ".log"}
        if extension in supported_text:
            if item["size"] > 2 * 1024 * 1024:
                abort(413, description="Text preview is limited to 2 MB")
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                abort(415, description="This text file is not valid UTF-8")
            return jsonify(text=content, mime_type=mime_type)
        if mime_type.startswith(("image/", "video/", "audio/")) or mime_type == "application/pdf":
            response = send_file(path, mimetype=mime_type, as_attachment=False, download_name=item["name"])
            response.headers["Content-Disposition"] = "inline"
            if extension == ".svg":
                response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
            return response
        abort(415, description="Preview is not available for this file type")

    @app.get("/api/stats")
    def stats():
        with connect() as db:
            counts = db.execute(
                "SELECT SUM(CASE WHEN kind = 'file' THEN 1 ELSE 0 END) AS files, "
                "SUM(CASE WHEN kind = 'folder' THEN 1 ELSE 0 END) AS folders "
                "FROM items WHERE deleted_at IS NULL"
            ).fetchone()
            recent_rows = db.execute(
                "SELECT * FROM items WHERE kind = 'file' AND deleted_at IS NULL "
                "ORDER BY created_at DESC LIMIT 5"
            ).fetchall()
        used = disk_usage()
        total, used_os, free = __import__("shutil").disk_usage(Path(app.config["UPLOAD_DIR"]))
        return jsonify(
            files=counts["files"] or 0,
            folders=counts["folders"] or 0,
            uploaded_files=counts["files"] or 0,
            storage_used=used,
            storage_limit=int(app.config["STORAGE_LIMIT"]),
            disk_total=total,
            disk_free=free,
            recent=[item_json(row) for row in recent_rows],
        )

    @app.get("/api/share/<item_id>")
    def share(item_id: str):
        item = get_item(item_id)
        return jsonify(item=item_json(item))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("GOOFYDRIVE_HOST", "0.0.0.0"),
        port=int(os.environ.get("GOOFYDRIVE_PORT", "5000")),
        debug=False,
    )
