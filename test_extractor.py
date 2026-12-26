"""Automated test suite for IMGbundle extractor engine and HTTP server."""

from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests
from PIL import Image

from extractor import (
    ExtractOptions,
    JobStore,
    build_zip_bytes,
    parse_srcset,
    pick_best_from_srcset,
    run_extraction,
)
from server import IMGbundleHandler


def make_image_bytes(fmt: str, size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    mode = "RGBA" if fmt == "PNG" else "RGB"
    img = Image.new(mode, size, color)
    img.save(buf, format=fmt)
    return buf.getvalue()


ASSETS: dict[str, tuple[str, bytes]] = {}


def init_assets() -> None:
    png_hero = make_image_bytes("PNG", (320, 200), (20, 180, 220, 255))
    jpg_photo = make_image_bytes("JPEG", (400, 300), (230, 120, 40))
    webp_pic = make_image_bytes("WEBP", (260, 180), (90, 200, 110))
    gif_anim = make_image_bytes("GIF", (120, 120), (200, 50, 160))
    png_bg = make_image_bytes("PNG", (180, 180), (80, 90, 230, 255))
    png_lazy = make_image_bytes("PNG", (220, 140), (160, 220, 50, 255))
    png_noscript = make_image_bytes("PNG", (150, 150), (255, 200, 0, 255))
    png_og = make_image_bytes("PNG", (600, 315), (15, 25, 45, 255))
    png_linked = make_image_bytes("PNG", (500, 400), (220, 40, 80, 255))
    jpg_jsonld = make_image_bytes("JPEG", (350, 250), (40, 190, 140))
    jpg_script = make_image_bytes("JPEG", (280, 210), (190, 140, 40))
    jpg_srcset_hi = make_image_bytes("JPEG", (800, 600), (10, 100, 200))
    jpg_srcset_lo = make_image_bytes("JPEG", (200, 150), (12, 102, 202))
    png_poster = make_image_bytes("PNG", (300, 170), (120, 60, 180, 255))
    ico_fav = make_image_bytes("ICO", (32, 32), (34, 211, 238))
    svg_logo = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">'
        b'<rect width="100" height="100" rx="18" fill="#0f172a"/>'
        b'<circle cx="50" cy="50" r="30" fill="#22d3ee"/></svg>'
    )
    ASSETS.update({
        "/img/hero.png": ("image/png", png_hero),
        "/img/hero_duplicate.png": ("image/png", png_hero),  # Exact duplicate byte content
        "/img/photo.jpg": ("image/jpeg", jpg_photo),
        "/img/pic.webp": ("image/webp", webp_pic),
        "/img/anim.gif": ("image/gif", gif_anim),
        "/img/bg.png": ("image/png", png_bg),
        "/img/lazy.png": ("image/png", png_lazy),
        "/img/noscript.png": ("image/png", png_noscript),
        "/img/og.png": ("image/png", png_og),
        "/img/linked-full.png": ("image/png", png_linked),
        "/img/jsonld.jpg": ("image/jpeg", jpg_jsonld),
        "/img/script-escaped.jpg": ("image/jpeg", jpg_script),
        "/img/w_400,h_300/srcset-lo.jpg": ("image/jpeg", jpg_srcset_lo),
        "/img/w_1600,h_1200/srcset-hi.jpg": ("image/jpeg", jpg_srcset_hi),
        "/img/poster.png": ("image/png", png_poster),
        "/img/logo.svg": ("image/svg+xml", svg_logo),
        "/favicon.ico": ("image/x-icon", ico_fav),
        "/img/noext-endpoint": ("image/webp", make_image_bytes("WEBP", (240, 240), (240, 100, 100))),
        "/img/fake-image.jpg": ("text/html; charset=utf-8", b"<!doctype html><html><body>403 blocked</body></html>"),
    })


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        base = f"http://127.0.0.1:{self.server.server_port}"

        if path == "/":
            data_png = base64.b64encode(make_image_bytes("PNG", (64, 64), (255, 100, 0, 255))).decode()
            html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Fixture Gallery Page</title>
  <meta property="og:image" content="/img/og.png">
  <link rel="icon" href="/favicon.ico">
  <link rel="stylesheet" href="/styles/site.css">
</head>
<body>
  <img src="/img/hero.png" alt="Hero Banner">
  <img src="/img/hero_duplicate.png" alt="Duplicate Hero">
  <img srcset="/img/w_400,h_300/srcset-lo.jpg 400w, /img/w_1600,h_1200/srcset-hi.jpg 1600w" alt="Responsive Photo">
  <picture>
    <source srcset="/img/pic.webp 1x" type="image/webp">
    <img src="/img/photo.jpg" alt="Picture Photo">
  </picture>
  <img data-src="/img/lazy.png" alt="Lazy Image">
  <img src="/img/noext-endpoint?fm=webp&amp;w=240" alt="No Extension CDN">
  <img src="/img/anim.gif" alt="Animated GIF">
  <img src="/img/logo.svg" alt="SVG Logo">
  <img src="/img/fake-image.jpg" alt="Fake HTML page">
  <img src="/img/missing-404.jpg" alt="Broken 404">
  <img src="data:image/png;base64,{data_png}" alt="Embedded Data PNG">
  <video poster="/img/poster.png"></video>
  <a href="/img/linked-full.png">Full Resolution Link</a>
  <div style="background-image: url('/img/bg.png')"></div>
  <noscript><img src="/img/noscript.png" alt="Noscript Fallback"></noscript>
  <svg width="96" height="96" viewBox="0 0 96 96" aria-label="Inline Badge">
    <circle cx="48" cy="48" r="40" fill="#10b981"/>
    <path d="M30 48l12 12 24-24" stroke="#fff" stroke-width="6" fill="none"/>
  </svg>
  <script type="application/ld+json">{{"@context":"https://schema.org","image":"{base}/img/jsonld.jpg"}}</script>
  <script>window.__DATA__ = {{"thumb":"{base.replace("/", "\\/")}\\/img\\/script-escaped.jpg"}};</script>
</body>
</html>"""
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/styles/site.css":
            css = b"body { background-image: url('../img/bg.png'); } .missing { background: url('../img/404.png'); }"
            self.send_response(200)
            self.send_header("Content-Type", "text/css")
            self.send_header("Content-Length", str(len(css)))
            self.end_headers()
            self.wfile.write(css)
            return

        if path in ASSETS:
            ctype, body = ASSETS[path]
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(404)
        self.end_headers()


def run_tests() -> None:
    print("1) Testing srcset parser with commas inside URLs...")
    parsed = parse_srcset("/w_400,h_300/a.jpg 400w, /w_1600,h_1200/b.jpg 1600w")
    assert len(parsed) == 2, f"Expected 2 srcset entries, got {parsed}"
    best = pick_best_from_srcset("/w_400,h_300/a.jpg 400w, /w_1600,h_1200/b.jpg 1600w")
    assert best == ["/w_1600,h_1200/b.jpg"], f"Unexpected best srcset: {best}"
    print("   PASS")

    init_assets()
    fixture_srv = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    fixture_port = fixture_srv.server_port
    t_fix = threading.Thread(target=fixture_srv.serve_forever, daemon=True)
    t_fix.start()

    app_srv = ThreadingHTTPServer(("127.0.0.1", 0), IMGbundleHandler)
    app_port = app_srv.server_port
    t_app = threading.Thread(target=app_srv.serve_forever, daemon=True)
    t_app.start()

    fixture_url = f"http://127.0.0.1:{fixture_port}/"
    app_base = f"http://127.0.0.1:{app_port}"

    try:
        print("2) Testing POST /api/extract against rich local fixture...")
        r = requests.post(f"{app_base}/api/extract", json={"url": fixture_url}, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["page_title"] == "Fixture Gallery Page"
        assert data["stylesheets_scanned"] == 1
        filenames = {img["filename"] for img in data["images"]}
        formats = {img["format"] for img in data["images"]}
        sources = {img["source"] for img in data["images"]}
        print(f"   Verified: {data['verified_count']}, Skipped: {data['skipped_count']}, Formats: {sorted(formats)}")
        print(f"   Sources: {sorted(sources)}")

        expected_sources = {"img", "srcset", "lazy", "css", "svg", "data-uri", "meta", "icon", "link", "json-ld", "script", "video"}
        missing_src = expected_sources - sources
        assert not missing_src, f"Missing sources: {missing_src}"

        # Ensure highest-res srcset was selected.
        assert "srcset-hi.jpg" in filenames, f"srcset-hi.jpg missing from {filenames}"
        # Ensure extensionless endpoint got .webp extension from magic bytes / Pillow.
        assert any(name.endswith(".webp") and "noext" in name for name in filenames), f"noext webp missing: {filenames}"
        # Ensure duplicate hero image was deduplicated and the first-on-page filename won.
        hero_matches = [n for n in filenames if "hero" in n]
        assert hero_matches == ["hero.png"], f"Expected ['hero.png'], got {hero_matches}"
        # Ensure fake HTML error page disguised as .jpg was rejected.
        assert not any("fake-image" in n for n in filenames), f"Fake HTML leaked into results: {filenames}"
        # Ensure exact count (18 unique valid images across all 12 source types).
        print(f"   Files ({len(filenames)}): {sorted(filenames)}")
        assert len(filenames) == 18, f"Expected 18 unique valid images, got {len(filenames)}: {sorted(filenames)}"
        print("   PASS")

        print("3) Testing preview/single-file route & ZIP downloads (flat + grouped + manifest)...")
        first_img = data["images"][0]
        r_file = requests.get(f"{app_base}{first_img['preview_url']}", timeout=10)
        assert r_file.status_code == 200 and len(r_file.content) == first_img["size"]

        r_zip = requests.post(
            f"{app_base}/api/download-zip",
            json={"job_id": data["job_id"], "organize_folders": False, "include_manifest": True},
            timeout=20,
        )
        assert r_zip.status_code == 200
        assert r_zip.headers["Content-Type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
            names = zf.namelist()
            assert "manifest.json" in names
            assert len(names) == 19  # 18 images + manifest.json
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            assert manifest["image_count"] == 18
            for name in names:
                if name.endswith(".png") or name.endswith(".jpg") or name.endswith(".webp") or name.endswith(".gif"):
                    with Image.open(io.BytesIO(zf.read(name))) as im:
                        assert im.width > 0 and im.height > 0
                elif name.endswith(".svg"):
                    txt = zf.read(name).decode("utf-8")
                    assert 'xmlns="http://www.w3.org/2000/svg"' in txt

        # Grouped folders ZIP
        r_zip2 = requests.post(
            f"{app_base}/api/download-zip",
            json={
                "job_id": data["job_id"],
                "selected_ids": [i["id"] for i in data["images"][:5]],
                "organize_folders": True,
                "include_manifest": False,
            },
            timeout=20,
        )
        assert r_zip2.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r_zip2.content), "r") as zf:
            names2 = zf.namelist()
            assert "manifest.json" not in names2
            assert len(names2) == 5
            assert all("/" in n for n in names2), f"Expected folder paths, got {names2}"
        print("   PASS")

        print("4) Testing SSE streaming endpoint /api/extract-stream...")
        r_sse = requests.get(f"{app_base}/api/extract-stream", params={"url": fixture_url}, timeout=30)
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers["Content-Type"]
        assert "event: meta" in r_sse.text
        assert "event: image" in r_sse.text
        assert "event: done" in r_sse.text
        print("   PASS")

        print("5) Testing direct image URL extraction...")
        direct_url = f"{fixture_url}img/photo.jpg"
        r_dir = requests.post(f"{app_base}/api/extract", json={"url": direct_url}, timeout=15)
        assert r_dir.status_code == 200
        ddata = r_dir.json()
        assert ddata["verified_count"] == 1
        assert ddata["images"][0]["filename"] == "photo.jpg"
        assert ddata["images"][0]["width"] == 400 and ddata["images"][0]["height"] == 300
        print("   PASS")

        print("6) Testing static frontend serving & invalid URL handling...")
        r_idx = requests.get(f"{app_base}/", timeout=5)
        assert r_idx.status_code == 200 and "IMGbundle" in r_idx.text
        r_bad = requests.post(f"{app_base}/api/extract", json={"url": "file:///etc/passwd"}, timeout=5)
        assert r_bad.status_code == 400
        print("   PASS")

        print("\nALL LOCAL AUTOMATED TESTS PASSED!")
    finally:
        app_srv.shutdown()
        fixture_srv.shutdown()


if __name__ == "__main__":
    run_tests()
