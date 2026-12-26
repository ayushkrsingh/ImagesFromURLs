"""Threaded HTTP server for IMGbundle web app."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import signal
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from extractor import (
    ExtractOptions,
    JobStore,
    _build_summary_payload,
    build_zip_bytes,
    run_extraction,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
JOB_STORE = JobStore()

FILE_ROUTE_RE = re.compile(r"^/api/file/([a-f0-9]+)/([a-zA-Z0-9_]+)$")
JOB_ROUTE_RE = re.compile(r"^/api/job/([a-f0-9]+)$")
ZIP_ROUTE_RE = re.compile(r"^/api/download-zip/([a-f0-9]+)$")


class IMGbundleHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        sys.stderr.write(f"[IMGbundle] {self.address_string()} - {format % args}\n")

    def _send_json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json_body(self) -> dict:
        length_hdr = self.headers.get("Content-Length", "0")
        try:
            length = int(length_hdr)
        except ValueError:
            raise ValueError("Invalid Content-Length")
        if length > 2 * 1024 * 1024:
            raise ValueError("Request body too large")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("Invalid JSON request body")

    def _serve_static(self, rel_path: str) -> None:
        clean = unquote(rel_path).lstrip("/")
        if not clean:
            clean = "index.html"
        full_path = os.path.realpath(os.path.join(PUBLIC_DIR, clean))
        public_real = os.path.realpath(PUBLIC_DIR)
        if not full_path.startswith(public_real + os.sep) and full_path != public_real:
            self._send_error_json("Forbidden", HTTPStatus.FORBIDDEN)
            return
        if os.path.isdir(full_path):
            full_path = os.path.join(full_path, "index.html")
        if not os.path.isfile(full_path):
            self._send_error_json("Not found", HTTPStatus.NOT_FOUND)
            return

        ctype, _ = mimetypes.guess_type(full_path)
        if full_path.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif full_path.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif full_path.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif full_path.endswith(".svg"):
            ctype = "image/svg+xml"
        elif full_path.endswith(".ttf"):
            ctype = "font/ttf"
        elif full_path.endswith(".woff2"):
            ctype = "font/woff2"
        elif not ctype:
            ctype = "application/octet-stream"

        with open(full_path, "rb") as f:
            data = f.read()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _send_sse(self, event: str, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        msg = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        self.wfile.write(msg)
        self.wfile.flush()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"status": "ok"})
            return

        # Live streaming extraction via Server-Sent Events (SSE).
        if path == "/api/extract-stream":
            raw_url = (qs.get("url") or [""])[0].strip()
            if not raw_url:
                self._send_error_json("Missing 'url' query parameter.", 400)
                return

            opt_dict = {k: v[0] for k, v in qs.items() if k != "url" and v}
            options = ExtractOptions.from_dict(opt_dict)

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.close_connection = True

            def on_event(evt_name: str, payload: dict) -> None:
                try:
                    self._send_sse(evt_name, payload)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    raise

            try:
                run_extraction(raw_url, options, JOB_STORE, on_event=on_event)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:
                try:
                    self._send_sse("error", {"message": str(exc)})
                except OSError:
                    pass
            return

        # Serve verified image file from job cache (inline preview or single download).
        m_file = FILE_ROUTE_RE.match(path)
        if m_file:
            job_id, item_id = m_file.group(1), m_file.group(2)
            job = JOB_STORE.get_job(job_id)
            if not job:
                self._send_error_json("Extraction session expired or not found.", 404)
                return
            item = job.get_item(item_id)
            if not item or not os.path.isfile(item.file_path):
                self._send_error_json("Image not found.", 404)
                return
            with open(item.file_path, "rb") as f:
                data = f.read()
            download = (qs.get("download") or ["0"])[0] == "1"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", item.mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=1800")
            if download:
                safe_name = item.filename.replace('"', "")
                self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.end_headers()
            self.wfile.write(data)
            return

        # Retrieve job details.
        m_job = JOB_ROUTE_RE.match(path)
        if m_job:
            job = JOB_STORE.get_job(m_job.group(1))
            if not job:
                self._send_error_json("Extraction session expired or not found.", 404)
                return
            summary = _build_summary_payload(job)
            summary["images"] = [i.public_dict(job.job_id) for i in job.items]
            self._send_json(summary)
            return

        # Direct GET download-zip fallback.
        m_zip = ZIP_ROUTE_RE.match(path)
        if m_zip:
            job = JOB_STORE.get_job(m_zip.group(1))
            if not job:
                self._send_error_json("Extraction session expired or not found.", 404)
                return
            ids_param = (qs.get("ids") or [""])[0].strip()
            selected_ids = [s for s in ids_param.split(",") if s] if ids_param else None
            folders = (qs.get("folders") or ["0"])[0] == "1"
            manifest = (qs.get("manifest") or ["1"])[0] != "0"
            try:
                zip_bytes, zip_name, count = build_zip_bytes(
                    job,
                    selected_ids=selected_ids,
                    organize_folders=folders,
                    include_manifest=manifest,
                )
            except ValueError as e:
                self._send_error_json(str(e), 400)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(zip_bytes)))
            self.send_header("Content-Disposition", f'attachment; filename="{zip_name}"')
            self.send_header("X-Image-Count", str(count))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(zip_bytes)
            return

        # Serve static frontend files.
        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        # Non-streaming JSON extraction API.
        if path == "/api/extract":
            try:
                body = self._read_json_body()
                raw_url = str(body.get("url", "")).strip()
                options = ExtractOptions.from_dict(body.get("options"))
                job = run_extraction(raw_url, options, JOB_STORE)
                summary = _build_summary_payload(job)
                summary["images"] = [i.public_dict(job.job_id) for i in job.items]
                self._send_json(summary)
            except ValueError as e:
                self._send_error_json(str(e), 400)
            except Exception as e:
                self._send_error_json(str(e), 502)
            return

        # Pack selected images into a ZIP download.
        if path == "/api/download-zip":
            try:
                body = self._read_json_body()
                job_id = str(body.get("job_id", "")).strip()
                job = JOB_STORE.get_job(job_id)
                if not job:
                    self._send_error_json("Extraction session expired or not found. Please extract again.", 404)
                    return
                selected_ids = body.get("selected_ids")
                if selected_ids is not None and not isinstance(selected_ids, list):
                    raise ValueError("selected_ids must be a list of image IDs.")
                folders = bool(body.get("organize_folders", False))
                manifest = bool(body.get("include_manifest", True))
                zip_bytes, zip_name, count = build_zip_bytes(
                    job,
                    selected_ids=selected_ids,
                    organize_folders=folders,
                    include_manifest=manifest,
                )
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.send_header("Content-Disposition", f'attachment; filename="{zip_name}"')
                self.send_header("X-Image-Count", str(count))
                self.send_header("X-Zip-Filename", zip_name)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(zip_bytes)
            except ValueError as e:
                self._send_error_json(str(e), 400)
            except Exception:
                traceback.print_exc()
                self._send_error_json("Failed to build ZIP archive.", 500)
            return

        self._send_error_json("Endpoint not found.", 404)


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), IMGbundleHandler)
    server.daemon_threads = True

    def _shutdown(signum, frame):
        sys.stderr.write("\n[IMGbundle] Shutting down...\n")
        server.server_close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    print(f"IMGbundle running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    host_arg = os.environ.get("HOST", "127.0.0.1")
    port_arg = int(os.environ.get("PORT", "8765"))
    run_server(host_arg, port_arg)
