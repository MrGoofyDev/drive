# GoofyDrive

GoofyDrive is a public, shared drive with a Flask API, a responsive HTML/CSS/JavaScript interface, SQLite metadata, and actual file bytes stored locally in `storage/uploads/`. It does not have accounts or access controls: anyone who can reach the server can browse, upload, download, modify, and delete shared content.

## Requirements and installation

Python 3.10+ and pip are required. From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Uploaded files are physically stored in `storage/uploads/`; deleted files go to `storage/trash/`. The `database/goofydrive.db` SQLite database stores metadata only. Data persists across server restarts.

## Network access

The server listens on `0.0.0.0:5000` by default. To use it from another device on the same Wi-Fi, find this computer's LAN IP (for example with `hostname -I`) and open `http://LAN-IP:5000` on the other device. Allow inbound TCP port 5000 in the computer's firewall if needed. Keep this process running while the drive is in use.

For temporary public internet access, install `cloudflared` using Cloudflare's official instructions and run:

```bash
cloudflared tunnel --url http://127.0.0.1:5000
```

**Important:** use `http://` for the tunnel's local service URL. Flask serves plain HTTP on port 5000; Cloudflare provides HTTPS to visitors and connects to Flask over HTTP. Do not configure the tunnel's origin/service URL as `https://127.0.0.1:5000` or `https://localhost:5000`. Sending HTTPS to Flask's HTTP port produces `400` log lines containing escaped bytes such as `\x16\x03\x01`—those are TLS handshake bytes, not a GoofyDrive upload or data error.

Check that the local origin is HTTP before starting the tunnel:

```bash
curl -I http://127.0.0.1:5000/
```

For a named tunnel, set its public hostname's service/origin to `http://127.0.0.1:5000` (or `http://localhost:5000`). For example, the `ingress` portion of `~/.cloudflared/config.yml` should look like:

```yaml
ingress:
  - hostname: drive.example.com
    service: http://127.0.0.1:5000
  - service: http_status:404
```

If you see the TLS-byte `400` lines, stop the tunnel, correct its local service URL to HTTP, and restart it. Cloudflare prints a temporary public URL for a quick tunnel. Anyone with that URL can use the drive; do not put sensitive files here. A quick tunnel is temporary and its URL can change. The Python server must remain running, and remote uploads are still written to this computer's disk.

## Limits and configuration

Set environment variables before starting the server:

| Variable | Default | Description |
|---|---:|---|
| `GOOFYDRIVE_HOST` | `0.0.0.0` | Bind address |
| `GOOFYDRIVE_PORT` | `5000` | HTTP port |
| `GOOFYDRIVE_MAX_UPLOAD_BYTES` | `1073741824` | Maximum request and individual file size (1 GiB) |
| `GOOFYDRIVE_STORAGE_LIMIT_BYTES` | `0` | Total disk usage limit; `0` means no GoofyDrive-specific cap |

For example, set a 200 MiB maximum file and a 10 GiB GoofyDrive storage cap:

```bash
export GOOFYDRIVE_MAX_UPLOAD_BYTES=209715200
export GOOFYDRIVE_STORAGE_LIMIT_BYTES=10737418240
python app.py
```

Actual free disk space is controlled by the host computer. Keep backups of both `database/goofydrive.db` and `storage/` if the data matters. The app does not execute uploaded files; it allows a predefined set of common file extensions, generates random internal disk names, and only serves file data through the file API.

## Features

- Public shared folders, nested organization, multi-file and drag-and-drop uploads with progress.
- Persistent SQLite metadata and UUID-backed local disk files.
- Rename, move, star, search, sort, download, preview, and public share links.
- Trash with recursive folder deletion, restore, and permanent deletion.
- Image, audio, video, PDF, and text previews; unsupported formats include a download option.
- Storage dashboard based on actual files on disk.
- Responsive light/dark interface, custom GoofyDrive logo and matching favicon.

REST endpoints are rooted at `/api`: `/items`, `/folders`, `/upload`, `/search`, `/recent`, `/starred`, `/trash`, `/stats`, `/share/<id>`, and `/files/<id>/{preview,download}`. Shared folder links open `/?share=<id>`; public file links use `/api/files/<id>/download`.

## Tests

Run the API tests with:

```bash
python -m unittest discover -s tests -v
```
