"""Deep webpage image extraction, verification, caching, and ZIP packing engine."""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import html as html_lib
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import struct
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field, asdict
from html.parser import HTMLParser
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse, urlunparse
import xml.etree.ElementTree as ET

import requests
from PIL import Image, ImageFile

# Allow partially truncated JPEGs/PNGs to still be parsed for dimensions.
ImageFile.LOAD_TRUNCATED_IMAGES = True
# Guard against decompression bombs.
Image.MAX_IMAGE_PIXELS = 80_000_000

DEFAULT_CACHE_ROOT = os.path.join(tempfile.gettempdir(), "imgbundle_cache")
JOB_TTL_SECONDS = 30 * 60  # 30 minutes
MAX_HTML_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_CSS_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_CSS_FILES = 15
MAX_IMAGE_BYTES = 35 * 1024 * 1024  # 35 MB
DEFAULT_MAX_IMAGES = 250
HARD_MAX_IMAGES = 600
REQUEST_TIMEOUT_PAGE = (8, 18)
REQUEST_TIMEOUT_IMAGE = (6, 12)
REQUEST_TIMEOUT_CSS = (5, 10)
DOWNLOAD_WORKERS = 16

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".jpe", ".jfif",
    ".png", ".apng",
    ".gif",
    ".webp",
    ".avif",
    ".svg", ".svgz",
    ".ico", ".cur",
    ".bmp", ".dib",
    ".tif", ".tiff",
    ".heic", ".heif",
}

NON_IMAGE_EXTENSIONS = {
    ".css", ".js", ".mjs", ".cjs", ".json", ".xml", ".rss", ".atom",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp4", ".webm", ".ogg", ".mov", ".avi", ".mkv", ".mp3", ".wav", ".m4a",
    ".pdf", ".zip", ".tar", ".gz", ".rar", ".7z", ".doc", ".docx", ".xls", ".xlsx",
    ".txt", ".csv", ".md", ".wasm", ".map", ".php", ".asp", ".aspx", ".jsp",
}

FORMAT_TO_EXT = {
    "JPEG": ".jpg",
    "JPG": ".jpg",
    "PNG": ".png",
    "APNG": ".png",
    "GIF": ".gif",
    "WEBP": ".webp",
    "AVIF": ".avif",
    "SVG": ".svg",
    "ICO": ".ico",
    "BMP": ".bmp",
    "TIFF": ".tiff",
    "HEIC": ".heic",
    "HEIF": ".heif",
}

FORMAT_TO_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "APNG": "image/png",
    "GIF": "image/gif",
    "WEBP": "image/webp",
    "AVIF": "image/avif",
    "SVG": "image/svg+xml",
    "ICO": "image/x-icon",
    "BMP": "image/bmp",
    "TIFF": "image/tiff",
    "HEIC": "image/heic",
    "HEIF": "image/heif",
}

MIME_TO_FORMAT = {
    "image/jpeg": "JPEG",
    "image/jpg": "JPEG",
    "image/pjpeg": "JPEG",
    "image/png": "PNG",
    "image/x-png": "PNG",
    "image/apng": "APNG",
    "image/gif": "GIF",
    "image/webp": "WEBP",
    "image/avif": "AVIF",
    "image/svg+xml": "SVG",
    "image/x-icon": "ICO",
    "image/vnd.microsoft.icon": "ICO",
    "image/ico": "ICO",
    "image/bmp": "BMP",
    "image/x-ms-bmp": "BMP",
    "image/tiff": "TIFF",
    "image/heic": "HEIC",
    "image/heif": "HEIF",
}

LAZY_IMG_ATTRS = (
    "src",
    "data-src",
    "data-original",
    "data-original-src",
    "data-lazy-src",
    "data-lazy",
    "data-lazyload",
    "data-url",
    "data-hi-res-src",
    "data-highres",
    "data-full-src",
    "data-full-url",
    "data-large-src",
    "data-zoom-image",
    "data-zoom",
    "data-img",
    "data-image",
    "data-echo",
    "data-src-retina",
    "data-retina",
    "data-thumb",
    "data-bg",
    "data-bg-src",
    "data-background",
    "data-background-image",
    "data-fallback-src",
    "data-hires",
)

SRCSET_ATTRS = (
    "srcset",
    "data-srcset",
    "data-lazy-srcset",
    "data-original-srcset",
    "imagesrcset",
)

BG_DATA_ATTRS = (
    "data-bg",
    "data-bg-src",
    "data-background",
    "data-background-image",
    "data-bgset",
    "data-bg-multi",
)

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

WIKIMEDIA_USER_AGENT = "IMGbundle/1.0 (Local image extractor utility; https://localhost)"

IMAGE_ACCEPT_HEADER = (
    "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
)

CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE | re.DOTALL)
CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\(\s*(['"]?)(.*?)\1\s*\)|(['"])(.*?)\3)""",
    re.IGNORECASE,
)
SCRIPT_URL_RE = re.compile(
    r"""(?:https?:)?\\?/\\?/[a-zA-Z0-9._-]+(?:\.[a-zA-Z0-9._-]+)+(?::\d+)?"""
    r"""(?:\\?/[^\s"'<>\\(){}\[\],;]+)*\.(?:jpe?g|png|webp|avif|gif|svg|bmp|tiff?)"""
    r"""(?:\?[^\s"'<>\\(){}\[\]]*)?""",
    re.IGNORECASE,
)
IMAGE_EXT_URL_RE = re.compile(r"\.(?:jpe?g|jpe|jfif|png|apng|gif|webp|avif|svg|ico|bmp|tiff?|heic|heif)$", re.I)

INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
MULTI_UNDERSCORE_RE = re.compile(r"[_\-\s]{2,}")
GENERIC_FILENAMES = {
    "image", "img", "photo", "pic", "picture", "file", "download", "view",
    "media", "asset", "thumbnail", "thumb", "index", "default", "unnamed", "get",
    "serve", "render", "proxy", "raw", "content", "attachment",
}

# Cloud metadata / link-local ranges that should never be fetched.
BLOCKED_NETWORKS = [
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
]


@dataclass
class ExtractOptions:
    include_css: bool = True
    include_inline_svg: bool = True
    include_data_uri: bool = True
    include_linked_images: bool = True
    include_script_images: bool = True
    include_meta_icons: bool = True
    deduplicate: bool = True
    max_images: int = DEFAULT_MAX_IMAGES

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "ExtractOptions":
        if not isinstance(data, dict):
            return cls()
        def _bool(key: str, default: bool) -> bool:
            val = data.get(key, default)
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.lower() in ("1", "true", "yes", "on")
            return bool(val)

        try:
            max_images = int(data.get("max_images", DEFAULT_MAX_IMAGES))
        except (TypeError, ValueError):
            max_images = DEFAULT_MAX_IMAGES
        max_images = max(1, min(HARD_MAX_IMAGES, max_images))

        return cls(
            include_css=_bool("include_css", True),
            include_inline_svg=_bool("include_inline_svg", True),
            include_data_uri=_bool("include_data_uri", True),
            include_linked_images=_bool("include_linked_images", True),
            include_script_images=_bool("include_script_images", True),
            include_meta_icons=_bool("include_meta_icons", True),
            deduplicate=_bool("deduplicate", True),
            max_images=max_images,
        )


@dataclass
class ImageCandidate:
    url: str
    source: str  # img, srcset, lazy, picture, css, meta, icon, link, svg, data-uri, script, json-ld, video
    alt: str = ""
    order: int = 0
    raw_bytes: Optional[bytes] = None
    mime_hint: Optional[str] = None
    filename_hint: Optional[str] = None


@dataclass
class ImageItem:
    id: str
    filename: str
    url: str
    source: str
    format: str
    mime: str
    width: int
    height: int
    size: int
    alt: str
    sha256: str
    file_path: str = field(repr=False)
    is_inline: bool = False
    is_duplicate: bool = False
    order: int = 0

    def public_dict(self, job_id: str) -> dict:
        return {
            "id": self.id,
            "filename": self.filename,
            "url": self.url if not self.is_inline else self.url[:120],
            "source": self.source,
            "format": self.format,
            "mime": self.mime,
            "width": self.width,
            "height": self.height,
            "size": self.size,
            "alt": self.alt,
            "is_inline": self.is_inline,
            "is_duplicate": self.is_duplicate,
            "order": self.order,
            "preview_url": f"/api/file/{job_id}/{self.id}",
        }


@dataclass
class SkippedItem:
    url: str
    source: str
    reason: str


@dataclass
class ExtractionJob:
    job_id: str
    source_url: str
    final_url: str
    page_title: str
    created_at: float
    cache_dir: str
    items: List[ImageItem] = field(default_factory=list)
    skipped: List[SkippedItem] = field(default_factory=list)
    total_candidates: int = 0
    stylesheets_scanned: int = 0
    duration_ms: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def get_item(self, item_id: str) -> Optional[ImageItem]:
        with self.lock:
            for item in self.items:
                if item.id == item_id:
                    return item
        return None


def _is_wikimedia_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host.endswith("wikimedia.org") or host.endswith("wikipedia.org") or host.endswith("wiktionary.org")


def _headers_for_url(url: str, accept: str, referer: Optional[str] = None) -> dict:
    headers = dict(BROWSER_HEADERS)
    headers["Accept"] = accept
    if _is_wikimedia_host(url):
        headers["User-Agent"] = WIKIMEDIA_USER_AGENT
        headers.pop("Sec-Fetch-Site", None)
        headers.pop("Sec-Fetch-Mode", None)
        headers.pop("Sec-Fetch-User", None)
        headers.pop("Sec-Fetch-Dest", None)
        headers.pop("Upgrade-Insecure-Requests", None)
    if referer:
        headers["Referer"] = referer
        if "Sec-Fetch-Site" in headers:
            src_host = urlparse(referer).netloc.lower()
            dst_host = urlparse(url).netloc.lower()
            headers["Sec-Fetch-Site"] = "same-origin" if src_host == dst_host else "cross-site"
            headers["Sec-Fetch-Mode"] = "no-cors"
            headers["Sec-Fetch-Dest"] = "image"
            headers.pop("Sec-Fetch-User", None)
            headers.pop("Upgrade-Insecure-Requests", None)
    return headers


def normalize_input_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Please enter a website URL.")
    if url.startswith("//"):
        url = "https:" + url
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.")
    if not parsed.netloc:
        raise ValueError("Invalid URL: missing domain name.")
    # Strip fragment; preserve query string.
    normalized = urlunparse((
        parsed.scheme.lower(),
        parsed.netloc,
        parsed.path or "/",
        parsed.params,
        parsed.query,
        "",
    ))
    return normalized


def validate_safe_url(url: str, block_private: Optional[bool] = None) -> None:
    """Validate scheme and block cloud-metadata / unsafe addresses."""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Blocked URL scheme: {parsed.scheme}")
    host = parsed.hostname
    if not host:
        raise ValueError("Missing host in URL")

    if block_private is None:
        block_private = os.environ.get("BLOCK_PRIVATE_URLS", "0") == "1"

    try:
        ip_obj = ipaddress.ip_address(host)
        ips = [ip_obj]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            ips = [ipaddress.ip_address(info[4][0]) for info in infos]
        except socket.gaierror:
            # Let requests raise a cleaner DNS error later.
            return

    for ip_obj in ips:
        for net in BLOCKED_NETWORKS:
            if ip_obj in net:
                raise ValueError(f"Access to restricted address {ip_obj} is blocked.")
        if block_private and (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved):
            raise ValueError(f"Access to private address {ip_obj} is blocked.")


def clean_url_candidate(raw: str, base_url: str) -> Optional[str]:
    if not raw:
        return None
    val = html_lib.unescape(raw).strip()
    if not val:
        return None
    # Strip wrapping quotes that occasionally survive CSS/HTML parsing.
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        val = val[1:-1].strip()
    if not val or val.startswith(("#", "javascript:", "mailto:", "tel:", "about:", "blob:", "chrome:")):
        return None
    if val.lower().startswith("data:"):
        return val
    # Skip unexpanded template placeholders.
    if "{{" in val or "${" in val or val.startswith("<%"):
        return None
    try:
        resolved = urljoin(base_url, val)
        parsed = urlparse(resolved)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        # Strip fragment.
        return urlunparse((
            parsed.scheme.lower(),
            parsed.netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            "",
        ))
    except Exception:
        return None


def parse_srcset(srcset_value: str) -> List[Tuple[str, float]]:
    """Parse HTML srcset attribute robustly, preserving commas inside URLs.

    Returns list of (url, score) where score reflects pixel width or density.
    """
    if not srcset_value:
        return []
    text = html_lib.unescape(srcset_value).strip()
    if not text:
        return []

    entries: List[Tuple[str, float]] = []
    i = 0
    n = len(text)
    while i < n:
        # Skip whitespace and stray commas.
        while i < n and text[i] in " \t\n\r,":
            i += 1
        if i >= n:
            break

        # Read URL token up to whitespace.
        url_start = i
        while i < n and text[i] not in " \t\n\r":
            i += 1
        url_token = text[url_start:i]

        # If a URL had no descriptor and ended with a comma, strip the trailing comma.
        if url_token.endswith(",") and not url_token.lower().startswith("data:"):
            # Could be multiple URLs without descriptors separated by commas.
            url_token = url_token.rstrip(",")
            if url_token:
                entries.append((url_token, 1.0))
            continue

        # Handle data URI containing comma with descriptor or no descriptor.
        if url_token.lower().startswith("data:"):
            # Data URIs generally end at whitespace (before descriptor) or end of string.
            pass

        # Skip whitespace before optional descriptor.
        while i < n and text[i] in " \t\n\r":
            i += 1

        # Read descriptor up to next comma (if any).
        desc_start = i
        while i < n and text[i] != ",":
            i += 1
        descriptor = text[desc_start:i].strip()
        if i < n and text[i] == ",":
            i += 1

        score = 1.0
        if descriptor:
            m_w = re.match(r"^(\d+(?:\.\d+)?)w$", descriptor, re.I)
            m_x = re.match(r"^(\d+(?:\.\d+)?)x$", descriptor, re.I)
            if m_w:
                score = float(m_w.group(1))
            elif m_x:
                score = float(m_x.group(1)) * 1000.0
        if url_token:
            entries.append((url_token, score))

    return entries


def pick_best_from_srcset(srcset_value: str) -> List[str]:
    """Return URLs from srcset ordered highest resolution first."""
    parsed = parse_srcset(srcset_value)
    if not parsed:
        return []
    parsed.sort(key=lambda item: item[1], reverse=True)
    return [parsed[0][0]]


def is_likely_image_url(url: str) -> bool:
    parsed = urlparse(url)
    path_lower = unquote(parsed.path).lower()
    # Skip MediaWiki HTML description pages (e.g. /wiki/File:Example.jpg) which are always text/html.
    if re.search(r"/wiki/(?:file|image|media):", path_lower):
        return False
    ext = os.path.splitext(path_lower)[1]
    if ext in IMAGE_EXTENSIONS:
        return True
    if ext in NON_IMAGE_EXTENSIONS:
        return False
    # Handle URLs with format hints in query parameters (e.g. ?fm=jpg&w=800 or ?format=webp).
    qs = parse_qs(parsed.query.lower())
    for key in ("fm", "format", "ext", "type", "output"):
        for val in qs.get(key, []):
            if val.lstrip(".") in ("jpg", "jpeg", "png", "webp", "avif", "gif", "svg", "bmp", "ico"):
                return True
    return False


def is_definitely_non_image_url(url: str) -> bool:
    parsed = urlparse(url)
    path_lower = unquote(parsed.path).lower()
    ext = os.path.splitext(path_lower)[1]
    if ext in NON_IMAGE_EXTENSIONS:
        # Exception: Next.js or proxy endpoints like /image.php?url=foo.jpg
        if not any(k in parsed.query.lower() for k in ("url=", "src=", "img=", "image=")):
            return True
    return False


def decode_data_uri(data_uri: str) -> Optional[Tuple[bytes, str]]:
    """Decode a data:image/... URI into (bytes, mime)."""
    if not data_uri.lower().startswith("data:image/"):
        return None
    try:
        header, payload = data_uri.split(",", 1)
    except ValueError:
        return None
    meta = header[5:]  # after "data:"
    is_base64 = ";base64" in meta.lower()
    mime = meta.split(";", 1)[0].strip().lower()
    try:
        if is_base64:
            # Remove whitespace/newlines from base64 payload.
            compact = re.sub(r"\s+", "", payload)
            # Fix missing padding if needed.
            pad = (-len(compact)) % 4
            if pad:
                compact += "=" * pad
            raw = base64.b64decode(compact)
        else:
            raw = unquote(payload).encode("utf-8")
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            return None
        return raw, mime
    except Exception:
        return None


def parse_svg_dimensions(svg_bytes: bytes) -> Tuple[int, int]:
    """Extract best-effort (width, height) from SVG markup."""
    try:
        text = svg_bytes[:8192].decode("utf-8", errors="ignore")
        # Look only in the opening <svg ...> tag.
        m_tag = re.search(r"<svg\b[^>]*>", text, re.IGNORECASE | re.DOTALL)
        if not m_tag:
            return 0, 0
        tag = m_tag.group(0)

        def _parse_len(attr_name: str) -> float:
            m = re.search(rf"""\b{attr_name}\s*=\s*['"]\s*([0-9]+(?:\.[0-9]+)?)(?:px)?\s*['"]""", tag, re.I)
            return float(m.group(1)) if m else 0.0

        w = _parse_len("width")
        h = _parse_len("height")
        if w > 0 and h > 0:
            return int(round(w)), int(round(h))

        m_vb = re.search(
            r"""\bviewBox\s*=\s*['"]\s*[-0-9.]+\s+[-0-9.]+\s+([0-9.]+)\s+([0-9.]+)\s*['"]""",
            tag,
            re.I,
        )
        if m_vb:
            vb_w = float(m_vb.group(1))
            vb_h = float(m_vb.group(2))
            if vb_w > 0 and vb_h > 0:
                return int(round(vb_w)), int(round(vb_h))
    except Exception:
        pass
    return 0, 0


def parse_isobmff_dimensions(data: bytes) -> Tuple[int, int]:
    """Parse width/height from AVIF/HEIC 'ispe' box without external codecs."""
    idx = data.find(b"ispe")
    while idx != -1 and idx + 16 <= len(data):
        # Box layout: 4-byte size | 'ispe' | 1-byte version | 3-byte flags | 4-byte width | 4-byte height
        try:
            width, height = struct.unpack(">II", data[idx + 8: idx + 16])
            if 1 <= width <= 50000 and 1 <= height <= 50000:
                return width, height
        except struct.error:
            pass
        idx = data.find(b"ispe", idx + 4)
    return 0, 0


def detect_svg(data: bytes) -> bool:
    head = data[:2048].lstrip()
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:].lstrip()
    lower = head.lower()
    if lower.startswith(b"<svg"):
        return True
    if lower.startswith(b"<?xml") and b"<svg" in lower:
        return True
    if lower.startswith(b"<!doctype svg"):
        return True
    return False


def ensure_svg_xmlns(svg_text: str) -> bytes:
    """Ensure standalone SVG files include xmlns so browsers render them properly."""
    text = svg_text.strip()
    m = re.match(r"(<svg\b)([^>]*)(>)", text, re.IGNORECASE | re.DOTALL)
    if m and "xmlns=" not in m.group(2).lower():
        attrs = m.group(2)
        text = f'{m.group(1)} xmlns="http://www.w3.org/2000/svg"{attrs}{m.group(3)}{text[m.end():]}'
    if not text.lstrip().startswith("<?xml"):
        text = '<?xml version="1.0" encoding="UTF-8"?>\n' + text
    return text.encode("utf-8")


def sniff_image_info(data: bytes, content_type: str = "", url: str = "") -> Optional[Tuple[str, str, int, int]]:
    """Validate raw bytes as an image and return (format, mime, width, height).

    Returns None if bytes are not a valid image (e.g., HTML error page).
    """
    if not data or len(data) < 12:
        return None

    head = data[:64]
    head_lower = head.lstrip().lower()

    # Reject HTML/JSON/plain error responses immediately.
    if head_lower.startswith((b"<!doctype html", b"<html", b"<head", b"<script", b"{\"error", b"{\"message")):
        return None

    # 1. SVG detection (before Pillow, since Pillow doesn't open SVG).
    if detect_svg(data):
        w, h = parse_svg_dimensions(data)
        return "SVG", "image/svg+xml", w, h

    # 2. AVIF / HEIC / HEIF magic bytes (ftyp box).
    if len(data) >= 16 and data[4:8] == b"ftyp":
        brand = data[8:12].lower()
        compat = data[16:48].lower()
        if brand in (b"avif", b"avis") or b"avif" in compat or b"avis" in compat:
            w, h = parse_isobmff_dimensions(data)
            return "AVIF", "image/avif", w, h
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
            mime = "image/heic" if brand.startswith(b"he") else "image/heif"
            fmt = "HEIC" if brand.startswith(b"he") else "HEIF"
            w, h = parse_isobmff_dimensions(data)
            return fmt, mime, w, h

    # 3. Pillow verification for raster formats (PNG, JPEG, GIF, WEBP, ICO, BMP, TIFF...).
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt_raw = (img.format or "").upper()
            width, height = img.size
            if fmt_raw == "MPO":
                fmt_raw = "JPEG"
            elif fmt_raw == "JPEG2000":
                fmt_raw = "JP2"
            if fmt_raw:
                mime = FORMAT_TO_MIME.get(fmt_raw, MIME_TO_FORMAT.get(content_type.split(";")[0].strip().lower(), "image/" + fmt_raw.lower()))
                if not mime.startswith("image/"):
                    mime = "image/jpeg"
                return fmt_raw, mime, int(width), int(height)
    except Exception:
        pass

    # 4. Fallback magic-byte checks for rare valid headers Pillow failed to open.
    if data[:4] == b"\x00\x00\x01\x00":
        return "ICO", "image/x-icon", 0, 0
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG", "image/png", 0, 0
    if data[:3] == b"\xff\xd8\xff":
        return "JPEG", "image/jpeg", 0, 0
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF", "image/gif", 0, 0
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP", "image/webp", 0, 0

    return None


def extract_urls_from_css(css_text: str, base_url: str) -> Tuple[List[str], List[str]]:
    """Return (image_urls, imported_stylesheet_urls) found inside CSS text."""
    image_urls: List[str] = []
    imports: List[str] = []
    if not css_text:
        return image_urls, imports

    # Remove CSS comments so commented-out assets aren't picked up.
    cleaned = re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)

    for m in CSS_IMPORT_RE.finditer(cleaned):
        raw = m.group(2) or m.group(4) or ""
        resolved = clean_url_candidate(raw, base_url)
        if resolved and not resolved.startswith("data:"):
            imports.append(resolved)

    for m in CSS_URL_RE.finditer(cleaned):
        raw = m.group(2) or ""
        resolved = clean_url_candidate(raw, base_url)
        if not resolved:
            continue
        if resolved.lower().startswith("data:image/"):
            image_urls.append(resolved)
        elif not resolved.lower().startswith("data:") and not is_definitely_non_image_url(resolved):
            # Ignore fragment-only SVG filter refs like url(#clip).
            image_urls.append(resolved)

    return image_urls, imports


def _collect_json_image_urls(obj, out: List[str], key_hint: str = "") -> None:
    """Recursively collect image URLs from JSON-LD or structured JSON data."""
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith(("http://", "https://", "//")):
            if key_hint in ("image", "logo", "thumbnail", "thumbnailurl", "contenturl", "poster", "avatar", "photo", "icon"):
                out.append(s)
            elif IMAGE_EXT_URL_RE.search(urlparse(s).path):
                out.append(s)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in ("image", "images", "logo", "thumbnail", "thumbnailurl", "contenturl", "poster", "avatar", "photo", "icon", "src", "url"):
                _collect_json_image_urls(v, out, kl)
            else:
                _collect_json_image_urls(v, out, key_hint if kl == "@id" else "")
    elif isinstance(obj, list):
        for item in obj[:200]:
            _collect_json_image_urls(item, out, key_hint)


class DeepImageHTMLParser(HTMLParser):
    """Standards-compliant HTML parser that discovers images from every common source."""

    def __init__(self, page_url: str, options: ExtractOptions) -> None:
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.base_url = page_url
        self.options = options

        self.title_parts: List[str] = []
        self._in_title = False
        self._in_style = False
        self._style_chunks: List[str] = []
        self._in_script = False
        self._script_type = ""
        self._script_chunks: List[str] = []
        self._in_noscript = False
        self._noscript_chunks: List[str] = []
        self._svg_depth = 0
        self._svg_chunks: List[str] = []
        self._svg_label = ""
        self._svg_has_use_only = False
        self._svg_in_head_defs = False

        self.candidates: List[ImageCandidate] = []
        self.stylesheet_urls: List[str] = []
        self.style_blocks: List[str] = []
        self.noscript_htmls: List[str] = []
        self._order = 0

    def _add(
        self,
        raw_url: str,
        source: str,
        alt: str = "",
        raw_bytes: Optional[bytes] = None,
        mime_hint: Optional[str] = None,
        filename_hint: Optional[str] = None,
    ) -> None:
        if raw_bytes is not None:
            self._order += 1
            self.candidates.append(ImageCandidate(
                url=raw_url,
                source=source,
                alt=alt.strip()[:200],
                order=self._order,
                raw_bytes=raw_bytes,
                mime_hint=mime_hint,
                filename_hint=filename_hint,
            ))
            return

        resolved = clean_url_candidate(raw_url, self.base_url)
        if not resolved:
            return
        if resolved.lower().startswith("data:"):
            if not self.options.include_data_uri:
                return
            decoded = decode_data_uri(resolved)
            if not decoded:
                return
            data, mime = decoded
            self._order += 1
            digest = hashlib.sha1(data).hexdigest()[:10]
            self.candidates.append(ImageCandidate(
                url=f"data-uri://{digest}",
                source="data-uri",
                alt=alt.strip()[:200],
                order=self._order,
                raw_bytes=data,
                mime_hint=mime,
                filename_hint=filename_hint or f"embedded_{digest}",
            ))
            return

        if is_definitely_non_image_url(resolved):
            return

        self._order += 1
        self.candidates.append(ImageCandidate(
            url=resolved,
            source=source,
            alt=alt.strip()[:200],
            order=self._order,
            filename_hint=filename_hint,
        ))

    def _serialize_start_tag(self, tag: str, attrs: List[Tuple[str, Optional[str]]], closed: bool = False) -> str:
        parts = [f"<{tag}"]
        for k, v in attrs:
            if v is None:
                parts.append(f" {k}")
            else:
                escaped = html_lib.escape(v, quote=True)
                parts.append(f' {k}="{escaped}"')
        parts.append(" />" if closed else ">")
        return "".join(parts)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if k:
                attr_map[k.lower()] = v if v is not None else ""

        # Track inline <svg> capture (when not already inside <svg>).
        if self._svg_depth > 0:
            self._svg_depth += 1
            self._svg_chunks.append(self._serialize_start_tag(tag, attrs))
            # Capture <image href="..."> inside inline SVG too.
            if t == "image":
                href = attr_map.get("href") or attr_map.get("xlink:href")
                if href:
                    self._add(href, "svg", alt=self._svg_label)
            return

        if t == "svg":
            self._svg_depth = 1
            self._svg_label = attr_map.get("aria-label") or attr_map.get("title") or attr_map.get("id") or ""
            self._svg_chunks = [self._serialize_start_tag(tag, attrs)]
            return

        if t == "base" and attr_map.get("href"):
            candidate_base = urljoin(self.page_url, attr_map["href"])
            if urlparse(candidate_base).scheme in ("http", "https"):
                self.base_url = candidate_base
            return

        if t == "title":
            self._in_title = True
            return

        if t == "style":
            self._in_style = True
            self._style_chunks = []
            return

        if t == "script":
            self._in_script = True
            self._script_type = attr_map.get("type", "").lower()
            self._script_chunks = []
            return

        if t == "noscript":
            self._in_noscript = True
            self._noscript_chunks = []
            return

        # <img> tags — check src, srcset, and lazy-load attributes.
        if t == "img":
            alt = attr_map.get("alt") or attr_map.get("title") or ""
            # Prefer highest-res from srcset first so it gets recorded earlier.
            for sa in SRCSET_ATTRS:
                if attr_map.get(sa):
                    for u in pick_best_from_srcset(attr_map[sa]):
                        self._add(u, "srcset", alt=alt)
            for la in LAZY_IMG_ATTRS:
                val = attr_map.get(la)
                if val:
                    src_kind = "img" if la == "src" else "lazy"
                    self._add(val, src_kind, alt=alt)

        # <picture> / <source> tags.
        elif t == "source":
            alt = attr_map.get("alt") or ""
            stype = (attr_map.get("type") or "").lower()
            is_video_or_audio = stype.startswith(("video/", "audio/"))
            if not is_video_or_audio:
                for sa in SRCSET_ATTRS:
                    if attr_map.get(sa):
                        for u in pick_best_from_srcset(attr_map[sa]):
                            self._add(u, "srcset", alt=alt)
                if attr_map.get("src"):
                    self._add(attr_map["src"], "srcset", alt=alt)

        # <video poster="...">
        elif t == "video":
            poster = attr_map.get("poster") or attr_map.get("data-poster")
            if poster:
                self._add(poster, "video", alt=attr_map.get("title") or "video poster")

        # <input type="image" src="...">
        elif t == "input" and attr_map.get("type", "").lower() == "image":
            if attr_map.get("src"):
                self._add(attr_map["src"], "img", alt=attr_map.get("alt") or "")

        # <object data="...image">
        elif t == "object":
            data_url = attr_map.get("data", "")
            otype = attr_map.get("type", "").lower()
            if data_url and (otype.startswith("image/") or is_likely_image_url(data_url)):
                self._add(data_url, "img", alt=attr_map.get("title") or "")

        # <meta> Open Graph / Twitter / Microsoft tile images.
        elif t == "meta" and self.options.include_meta_icons:
            prop = (attr_map.get("property") or attr_map.get("name") or attr_map.get("itemprop") or "").lower()
            content = attr_map.get("content", "")
            if content and prop in (
                "og:image",
                "og:image:url",
                "og:image:secure_url",
                "twitter:image",
                "twitter:image:src",
                "msapplication-tileimage",
                "msapplication-square150x150logo",
                "msapplication-square310x310logo",
                "msapplication-wide310x150logo",
                "image",
                "thumbnail",
            ):
                self._add(content, "meta", alt=prop)

        # <link> stylesheets, icons, preloaded images.
        elif t == "link":
            rel = (attr_map.get("rel") or "").lower()
            rel_tokens = set(rel.split())
            href = attr_map.get("href", "")
            if "stylesheet" in rel_tokens and href and self.options.include_css:
                resolved = clean_url_candidate(href, self.base_url)
                if resolved and not resolved.startswith("data:"):
                    self.stylesheet_urls.append(resolved)
            elif self.options.include_meta_icons:
                if href and rel_tokens & {"icon", "apple-touch-icon", "apple-touch-icon-precomposed", "mask-icon", "fluid-icon", "image_src"}:
                    self._add(href, "icon", alt=" ".join(sorted(rel_tokens)))
                elif rel_tokens & {"preload"} and (attr_map.get("as") or "").lower() == "image":
                    if attr_map.get("imagesrcset"):
                        for u in pick_best_from_srcset(attr_map["imagesrcset"]):
                            self._add(u, "srcset", alt="preload")
                    if href:
                        self._add(href, "img", alt="preload")

        # <a href="..."> linking directly to an image file.
        elif t == "a" and self.options.include_linked_images:
            href = attr_map.get("href", "")
            if href and is_likely_image_url(href):
                resolved = clean_url_candidate(href, self.base_url)
                if resolved and not resolved.startswith("data:"):
                    self._add(resolved, "link", alt=attr_map.get("title") or attr_map.get("aria-label") or "")

        # Inline style="background-image: url(...)" on ANY element.
        if self.options.include_css:
            style_attr = attr_map.get("style", "")
            if style_attr and "url(" in style_attr.lower():
                css_urls, _ = extract_urls_from_css(style_attr, self.base_url)
                for u in css_urls:
                    self._add(u, "css", alt=attr_map.get("aria-label") or attr_map.get("title") or "")
            for bg_attr in BG_DATA_ATTRS:
                val = attr_map.get(bg_attr, "")
                if val:
                    if "url(" in val.lower():
                        css_urls, _ = extract_urls_from_css(val, self.base_url)
                        for u in css_urls:
                            self._add(u, "css")
                    elif not val.startswith(("#", "rgb", "linear-gradient", "radial-gradient")):
                        first_bg = val.split(",")[0].strip().split()[0]
                        self._add(first_bg, "css")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._svg_depth > 0:
            self._svg_chunks.append(self._serialize_start_tag(tag, attrs, closed=True))
            if t == "image":
                attr_map = {k.lower(): (v or "") for k, v in attrs if k}
                href = attr_map.get("href") or attr_map.get("xlink:href")
                if href:
                    self._add(href, "svg", alt=self._svg_label)
            return
        if t == "svg":
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._svg_depth > 0:
            self._svg_chunks.append(f"</{tag}>")
            self._svg_depth -= 1
            if self._svg_depth == 0:
                self._finalize_inline_svg()
            return

        if t == "title":
            self._in_title = False
        elif t == "style" and self._in_style:
            self._in_style = False
            if self.options.include_css:
                self.style_blocks.append("".join(self._style_chunks))
            self._style_chunks = []
        elif t == "script" and self._in_script:
            self._in_script = False
            if self.options.include_script_images:
                self._process_script_block("".join(self._script_chunks), self._script_type)
            self._script_chunks = []
        elif t == "noscript" and self._in_noscript:
            self._in_noscript = False
            raw = "".join(self._noscript_chunks).strip()
            if raw:
                self.noscript_htmls.append(raw)
            self._noscript_chunks = []

    def handle_data(self, data: str) -> None:
        if self._svg_depth > 0:
            self._svg_chunks.append(html_lib.escape(data))
            return
        if self._in_title:
            self.title_parts.append(data)
        if self._in_style:
            self._style_chunks.append(data)
        if self._in_script:
            self._script_chunks.append(data)
        if self._in_noscript:
            self._noscript_chunks.append(data)

    def _finalize_inline_svg(self) -> None:
        if not self.options.include_inline_svg:
            self._svg_chunks = []
            return
        svg_text = "".join(self._svg_chunks).strip()
        self._svg_chunks = []
        # Skip empty/trivial SVGs (e.g. sprite containers with only <defs>/<symbol> and zero graphics).
        if not svg_text or len(svg_text) < 40:
            return
        lower = svg_text.lower()
        has_drawable = any(
            marker in lower
            for marker in ("<path", "<circle", "<rect", "<ellipse", "<polygon", "<polyline", "<line", "<text", "<image")
        )
        # Skip hidden sprite sheets with <symbol> definitions and no direct viewBox graphic.
        if "<symbol" in lower and "display:none" in lower.replace(" ", ""):
            return
        if not has_drawable:
            return
        svg_bytes = ensure_svg_xmlns(svg_text)
        digest = hashlib.sha1(svg_bytes).hexdigest()[:10]
        label = sanitize_filename_stem(self._svg_label) if self._svg_label else ""
        hint = f"{label}_{digest}" if label else f"svg_{digest}"
        self._add(
            raw_url=f"inline-svg://{digest}",
            source="svg",
            alt=self._svg_label or "inline SVG",
            raw_bytes=svg_bytes,
            mime_hint="image/svg+xml",
            filename_hint=hint,
        )

    def _process_script_block(self, text: str, script_type: str) -> None:
        if not text or len(text) > 2_000_000:
            return
        if "ld+json" in script_type or "application/json" in script_type:
            try:
                parsed = json.loads(text)
                found: List[str] = []
                _collect_json_image_urls(parsed, found)
                src = "json-ld" if "ld+json" in script_type else "script"
                for u in found[:100]:
                    self._add(u, src)
                return
            except Exception:
                pass

        # Scan JS/JSON blobs for escaped or literal image URLs.
        unescaped = (
            text.replace("\\u002F", "/")
            .replace("\\u002f", "/")
            .replace("\\u0026", "&")
            .replace("\\u003d", "=")
            .replace("\\u003D", "=")
            .replace("\\/", "/")
        )
        seen_local: Set[str] = set()
        for m in SCRIPT_URL_RE.finditer(unescaped):
            u = m.group(0)
            if u in seen_local:
                continue
            seen_local.add(u)
            if len(seen_local) > 120:
                break
            self._add(u, "script")


def sanitize_filename_stem(raw: str) -> str:
    stem = unquote(raw or "").strip()
    stem = INVALID_FILENAME_CHARS_RE.sub("_", stem)
    stem = re.sub(r"\s+", "_", stem)
    stem = MULTI_UNDERSCORE_RE.sub("_", stem)
    stem = stem.strip("._- ")
    if len(stem) > 72:
        stem = stem[:72].rstrip("._- ")
    return stem


def build_filename(candidate: ImageCandidate, fmt: str, index: int, used_names: Set[str]) -> str:
    ext = FORMAT_TO_EXT.get(fmt.upper(), ".bin")
    stem = ""

    if candidate.filename_hint:
        stem = sanitize_filename_stem(os.path.splitext(candidate.filename_hint)[0])
    else:
        parsed = urlparse(candidate.url)
        # If this is a Next.js / proxy URL with an inner image URL, prefer inner filename.
        qs = parse_qs(parsed.query)
        target_path = parsed.path
        for key in ("url", "src", "img", "image"):
            if qs.get(key):
                inner = unquote(qs[key][0])
                inner_path = urlparse(inner).path
                if inner_path and inner_path != "/":
                    target_path = inner_path
                    break
        base = os.path.basename(unquote(target_path))
        stem = sanitize_filename_stem(os.path.splitext(base)[0])

    # Fall back to alt text if URL basename is empty or too generic.
    if not stem or stem.lower() in GENERIC_FILENAMES or len(stem) < 2:
        alt_stem = sanitize_filename_stem(candidate.alt)
        if alt_stem and len(alt_stem) >= 2:
            stem = alt_stem

    if not stem:
        stem = f"image_{index:03d}"

    # Avoid reserved Windows filenames (CON, PRN, AUX, NUL, COM1..).
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "LPT1", "LPT2"}:
        stem = f"img_{stem}"

    name = f"{stem}{ext}"
    lower = name.lower()
    if lower not in used_names:
        used_names.add(lower)
        return name

    counter = 2
    while True:
        cand = f"{stem}_{counter}{ext}"
        if cand.lower() not in used_names:
            used_names.add(cand.lower())
            return cand
        counter += 1


def category_folder_for_item(item: ImageItem) -> str:
    if item.format == "SVG":
        return "vectors"
    if item.format == "ICO" or item.source == "icon" or (0 < max(item.width, item.height) <= 64):
        return "icons"
    if item.source == "css":
        return "backgrounds"
    if item.format in ("JPEG", "JPG", "PNG", "WEBP", "AVIF", "GIF", "BMP", "TIFF", "HEIC", "HEIF"):
        return "images"
    return "other"


def _read_limited(resp: requests.Response, max_bytes: int) -> Optional[bytes]:
    cl = resp.headers.get("Content-Length")
    if cl and cl.isdigit() and int(cl) > max_bytes:
        return None
    chunks: List[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=32768):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def fetch_page(url: str) -> Tuple[str, str, bytes, str]:
    """Fetch webpage HTML (or direct image bytes).

    Returns (final_url, content_type, body_bytes, encoding).
    """
    validate_safe_url(url)
    session = requests.Session()
    attempts = [url]
    # If user didn't explicitly supply http:// and https:// fails, caller can fallback.
    if url.startswith("https://"):
        attempts.append("http://" + url[len("https://"):])

    last_err: Optional[Exception] = None
    for target in attempts:
        for use_minimal_ua in (False, True):
            try:
                headers = _headers_for_url(target, BROWSER_HEADERS["Accept"])
                if use_minimal_ua:
                    headers = {
                        "User-Agent": WIKIMEDIA_USER_AGENT,
                        "Accept": "*/*",
                        "Accept-Language": "en-US,en;q=0.9",
                    }
                resp = session.get(
                    target,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT_PAGE,
                    allow_redirects=True,
                    stream=True,
                )
                validate_safe_url(resp.url)
                if resp.status_code in (403, 406, 429) and not use_minimal_ua:
                    resp.close()
                    continue
                if resp.status_code >= 400:
                    code = resp.status_code
                    resp.close()
                    last_err = RuntimeError(f"HTTP {code} while fetching {target}")
                    break
                ctype = resp.headers.get("Content-Type", "")
                limit = MAX_IMAGE_BYTES if ctype.lower().startswith("image/") else MAX_HTML_BYTES
                body = _read_limited(resp, limit)
                resp.close()
                if body is None:
                    raise RuntimeError("Response exceeded maximum allowed size.")
                encoding = resp.encoding or "utf-8"
                return resp.url, ctype, body, encoding
            except requests.exceptions.SSLError as e:
                last_err = e
                break
            except Exception as e:
                last_err = e
                if use_minimal_ua:
                    break

    raise RuntimeError(f"Could not fetch URL: {last_err}")


def fetch_binary(url: str, referer: str, max_bytes: int, timeout: Tuple[int, int]) -> Tuple[Optional[bytes], str, Optional[str]]:
    """Fetch image or CSS bytes with smart Referer / User-Agent fallback.

    Returns (bytes_or_none, content_type, error_reason).
    """
    try:
        validate_safe_url(url)
    except ValueError as e:
        return None, "", str(e)

    origin = f"{urlparse(referer).scheme}://{urlparse(referer).netloc}/" if referer else ""
    strategies = [
        _headers_for_url(url, IMAGE_ACCEPT_HEADER, referer=referer),
        _headers_for_url(url, IMAGE_ACCEPT_HEADER, referer=origin),
        {"User-Agent": WIKIMEDIA_USER_AGENT, "Accept": "*/*"},
    ]

    last_error = "Request failed"
    for idx, headers in enumerate(strategies):
        try:
            resp = requests.get(
                url,
                headers=headers,
                timeout=timeout,
                allow_redirects=True,
                stream=True,
            )
            try:
                validate_safe_url(resp.url)
            except ValueError as e:
                resp.close()
                return None, "", str(e)

            if resp.status_code == 200:
                ctype = resp.headers.get("Content-Type", "")
                body = _read_limited(resp, max_bytes)
                resp.close()
                if body is None:
                    return None, ctype, f"Exceeded size limit ({max_bytes // (1024 * 1024)} MB)"
                return body, ctype, None

            last_error = f"HTTP {resp.status_code}"
            resp.close()
            if resp.status_code in (401, 403, 404, 406, 410, 429):
                if resp.status_code in (404, 410):
                    return None, "", last_error
                continue
            if idx == 0 and resp.status_code >= 500:
                continue
            return None, "", last_error
        except requests.exceptions.Timeout:
            last_error = "Timeout"
            if idx >= 1:
                break
        except requests.exceptions.SSLError:
            last_error = "SSL error"
            break
        except requests.exceptions.RequestException as e:
            last_error = e.__class__.__name__
            if idx >= 1:
                break

    return None, "", last_error


def _extract_page_title(parser: DeepImageHTMLParser, final_url: str) -> str:
    raw = "".join(parser.title_parts).strip()
    raw = re.sub(r"\s+", " ", raw)
    if raw:
        return raw[:140]
    host = urlparse(final_url).netloc or final_url
    return host


def _dedupe_candidates(candidates: List[ImageCandidate]) -> List[ImageCandidate]:
    """Deduplicate identical candidate URLs while keeping richest metadata."""
    by_url: Dict[str, ImageCandidate] = {}
    priority = {
        "img": 10, "srcset": 11, "lazy": 9, "meta": 8, "link": 8,
        "css": 6, "icon": 7, "video": 7, "json-ld": 5, "script": 4,
        "svg": 10, "data-uri": 9,
    }
    for cand in candidates:
        key = cand.url
        existing = by_url.get(key)
        if not existing:
            by_url[key] = cand
            continue
        if priority.get(cand.source, 0) > priority.get(existing.source, 0):
            if not cand.alt and existing.alt:
                cand.alt = existing.alt
            cand.order = min(cand.order, existing.order)
            by_url[key] = cand
        elif not existing.alt and cand.alt:
            existing.alt = cand.alt
    result = list(by_url.values())
    result.sort(key=lambda c: c.order)
    return result


class JobStore:
    """Thread-safe disk-backed extraction job cache with automatic TTL cleanup."""

    def __init__(self, cache_root: str = DEFAULT_CACHE_ROOT, ttl_seconds: int = JOB_TTL_SECONDS) -> None:
        self.cache_root = cache_root
        self.ttl_seconds = ttl_seconds
        self._jobs: Dict[str, ExtractionJob] = {}
        self._lock = threading.Lock()
        os.makedirs(self.cache_root, exist_ok=True)

    def create_job(self, source_url: str, final_url: str, page_title: str) -> ExtractionJob:
        self.cleanup_expired()
        job_id = uuid.uuid4().hex[:16]
        cache_dir = os.path.join(self.cache_root, job_id)
        os.makedirs(cache_dir, exist_ok=True)
        job = ExtractionJob(
            job_id=job_id,
            source_url=source_url,
            final_url=final_url,
            page_title=page_title,
            created_at=time.time(),
            cache_dir=cache_dir,
        )
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> Optional[ExtractionJob]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and (time.time() - job.created_at) > self.ttl_seconds:
                self._remove_locked(job_id)
                return None
            return job

    def _remove_locked(self, job_id: str) -> None:
        job = self._jobs.pop(job_id, None)
        if job and os.path.isdir(job.cache_dir):
            shutil.rmtree(job.cache_dir, ignore_errors=True)

    def cleanup_expired(self) -> None:
        now = time.time()
        with self._lock:
            expired = [jid for jid, job in self._jobs.items() if (now - job.created_at) > self.ttl_seconds]
            for jid in expired:
                self._remove_locked(jid)

    def delete_job(self, job_id: str) -> None:
        with self._lock:
            self._remove_locked(job_id)


def run_extraction(
    raw_url: str,
    options: ExtractOptions,
    store: JobStore,
    on_event: Optional[Callable[[str, dict], None]] = None,
) -> ExtractionJob:
    """Extract, verify, download, and cache all images from raw_url."""
    t0 = time.monotonic()

    def emit(event_name: str, payload: dict) -> None:
        if on_event:
            on_event(event_name, payload)

    normalized = normalize_input_url(raw_url)
    emit("status", {"stage": "fetching_page", "message": f"Fetching {normalized}..."})

    final_url, ctype, body, encoding = fetch_page(normalized)

    # Case 1: The user pasted a direct link to an image file.
    direct_info = None
    if ctype.lower().startswith("image/") or (not ctype.lower().startswith(("text/html", "application/xhtml"))):
        direct_info = sniff_image_info(body, ctype, final_url)

    if direct_info is not None:
        fmt, mime, width, height = direct_info
        job = store.create_job(normalized, final_url, os.path.basename(urlparse(final_url).path) or "Direct Image")
        cand = ImageCandidate(url=final_url, source="img", alt="", order=1, raw_bytes=body, mime_hint=mime)
        used_names: Set[str] = set()
        filename = build_filename(cand, fmt, 1, used_names)
        img_id = "img_0001"
        file_path = os.path.join(job.cache_dir, f"{img_id}.bin")
        with open(file_path, "wb") as f:
            f.write(body)
        item = ImageItem(
            id=img_id,
            filename=filename,
            url=final_url,
            source="img",
            format=fmt,
            mime=mime,
            width=width,
            height=height,
            size=len(body),
            alt="",
            sha256=hashlib.sha256(body).hexdigest(),
            file_path=file_path,
            is_inline=False,
            order=1,
        )
        job.items.append(item)
        job.total_candidates = 1
        job.duration_ms = int((time.monotonic() - t0) * 1000)
        emit("meta", {
            "job_id": job.job_id,
            "source_url": normalized,
            "final_url": final_url,
            "page_title": job.page_title,
            "total_candidates": 1,
            "stylesheets_scanned": 0,
        })
        emit("image", {"item": item.public_dict(job.job_id), "checked": 1, "total": 1, "verified": 1, "skipped": 0})
        done_payload = _build_summary_payload(job)
        done_payload["images"] = [item.public_dict(job.job_id)]
        emit("done", done_payload)
        return job

    # Case 2: HTML document — decode accurately (prefer HTML meta charset over RFC-2616 ISO-8859-1 default).
    meta_charset = None
    head_ascii = body[:4096].decode("ascii", errors="ignore")
    m_cs = re.search(r'<meta[^>]+charset=["\']?\s*([a-zA-Z0-9._-]+)', head_ascii, re.IGNORECASE)
    if m_cs:
        meta_charset = m_cs.group(1)
    chosen_encoding = meta_charset or ("utf-8" if encoding.lower() in ("iso-8859-1", "latin-1") else encoding)
    try:
        html_text = body.decode(chosen_encoding, errors="replace")
    except LookupError:
        html_text = body.decode("utf-8", errors="replace")

    emit("status", {"stage": "parsing", "message": "Scanning HTML, srcset, lazy attributes, SVG, and structured data..."})

    parser = DeepImageHTMLParser(final_url, options)
    parser.feed(html_text)
    parser.close()

    # Re-parse any <noscript> inner HTML (common lazy-load fallback).
    for ns_html in parser.noscript_htmls:
        sub_parser = DeepImageHTMLParser(parser.base_url, options)
        sub_parser.feed(ns_html)
        sub_parser.close()
        for c in sub_parser.candidates:
            c.order = len(parser.candidates) + c.order
            parser.candidates.append(c)

    # Parse inline <style> blocks.
    stylesheets_scanned = 0
    stylesheet_queue: List[Tuple[str, str]] = []
    if options.include_css:
        for block in parser.style_blocks:
            css_imgs, _ = extract_urls_from_css(block, parser.base_url)
            for u in css_imgs:
                parser._add(u, "css")

        # Fetch linked external CSS stylesheets to find background images.
        unique_sheets = list(dict.fromkeys(parser.stylesheet_urls))[:MAX_CSS_FILES]
        if unique_sheets:
            emit("status", {
                "stage": "scanning_css",
                "message": f"Scanning {len(unique_sheets)} stylesheet(s) for background images...",
            })

            def _load_css(sheet_url: str) -> Tuple[str, Optional[bytes]]:
                raw, _ct, _err = fetch_binary(sheet_url, final_url, MAX_CSS_BYTES, REQUEST_TIMEOUT_CSS)
                return sheet_url, raw

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as css_pool:
                for sheet_url, css_bytes in css_pool.map(_load_css, unique_sheets):
                    if not css_bytes:
                        continue
                    stylesheets_scanned += 1
                    css_text = css_bytes.decode("utf-8", errors="replace")
                    css_imgs, _imports = extract_urls_from_css(css_text, sheet_url)
                    for u in css_imgs:
                        parser._add(u, "css")

    candidates = _dedupe_candidates(parser.candidates)
    total_found_raw = len(candidates)
    truncated = False
    if len(candidates) > options.max_images:
        # Prioritize real content images ahead of inline SVG UI icons and favicons when capping.
        cap_priority = {
            "srcset": 1, "img": 2, "lazy": 2, "link": 3, "video": 4,
            "meta": 5, "json-ld": 6, "css": 7, "data-uri": 8,
            "script": 9, "icon": 10, "svg": 11,
        }
        candidates.sort(key=lambda c: (cap_priority.get(c.source, 9), c.order))
        candidates = candidates[:options.max_images]
        candidates.sort(key=lambda c: c.order)
        truncated = True

    page_title = _extract_page_title(parser, final_url)
    job = store.create_job(normalized, final_url, page_title)
    job.total_candidates = len(candidates)
    job.stylesheets_scanned = stylesheets_scanned

    emit("meta", {
        "job_id": job.job_id,
        "source_url": normalized,
        "final_url": final_url,
        "page_title": page_title,
        "total_candidates": len(candidates),
        "total_found_raw": total_found_raw,
        "truncated": truncated,
        "stylesheets_scanned": stylesheets_scanned,
    })

    if not candidates:
        job.duration_ms = int((time.monotonic() - t0) * 1000)
        emit("done", _build_summary_payload(job))
        return job

    used_names: Set[str] = set()
    seen_hashes: Dict[str, ImageItem] = {}
    checked = 0
    seq_id = 0
    state_lock = threading.Lock()

    def _process_candidate(cand: ImageCandidate) -> Tuple[ImageCandidate, Optional[bytes], str, Optional[str]]:
        if cand.raw_bytes is not None:
            return cand, cand.raw_bytes, cand.mime_hint or "", None
        data, content_type, err = fetch_binary(cand.url, final_url, MAX_IMAGE_BYTES, REQUEST_TIMEOUT_IMAGE)
        return cand, data, content_type, err

    with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
        future_map = [pool.submit(_process_candidate, c) for c in candidates]
        for fut in concurrent.futures.as_completed(future_map):
            cand, data, content_type, err = fut.result()
            with state_lock:
                checked += 1
                current_checked = checked

            if data is None:
                skip = SkippedItem(url=cand.url, source=cand.source, reason=err or "Failed to download")
                with job.lock:
                    job.skipped.append(skip)
                emit("progress", {
                    "checked": current_checked,
                    "total": len(candidates),
                    "verified": len(job.items),
                    "skipped": len(job.skipped),
                })
                continue

            info = sniff_image_info(data, content_type, cand.url)
            if info is None:
                skip = SkippedItem(
                    url=cand.url,
                    source=cand.source,
                    reason=f"Not a valid image ({content_type.split(';')[0] or 'unknown'})",
                )
                with job.lock:
                    job.skipped.append(skip)
                emit("progress", {
                    "checked": current_checked,
                    "total": len(candidates),
                    "verified": len(job.items),
                    "skipped": len(job.skipped),
                })
                continue

            fmt, mime, width, height = info
            digest = hashlib.sha256(data).hexdigest()

            with state_lock:
                existing_item = seen_hashes.get(digest)
                is_dup = existing_item is not None
                if options.deduplicate and is_dup:
                    # Keep the candidate that appeared earlier on the page for deterministic filenames/URLs.
                    if cand.order < existing_item.order:
                        old_url = existing_item.url
                        old_source = existing_item.source
                        used_names.discard(existing_item.filename.lower())
                        existing_item.filename = build_filename(cand, fmt, existing_item.order, used_names)
                        existing_item.url = cand.url
                        existing_item.source = cand.source
                        existing_item.alt = cand.alt or existing_item.alt
                        existing_item.order = cand.order
                        skip_url, skip_src = old_url, old_source
                    else:
                        skip_url, skip_src = cand.url, cand.source
                    with job.lock:
                        job.skipped.append(SkippedItem(
                            url=skip_url,
                            source=skip_src,
                            reason="Duplicate image content",
                        ))
                    emit("progress", {
                        "checked": current_checked,
                        "total": len(candidates),
                        "verified": len(job.items),
                        "skipped": len(job.skipped),
                    })
                    continue
                seq_id += 1
                img_id = f"img_{seq_id:04d}"
                filename = build_filename(cand, fmt, seq_id, used_names)
                file_path = os.path.join(job.cache_dir, f"{img_id}.bin")
                with open(file_path, "wb") as f:
                    f.write(data)
                item = ImageItem(
                    id=img_id,
                    filename=filename,
                    url=cand.url,
                    source=cand.source,
                    format=fmt,
                    mime=mime,
                    width=width,
                    height=height,
                    size=len(data),
                    alt=cand.alt,
                    sha256=digest,
                    file_path=file_path,
                    is_inline=cand.raw_bytes is not None,
                    is_duplicate=is_dup,
                    order=cand.order,
                )
                if digest not in seen_hashes:
                    seen_hashes[digest] = item
                with job.lock:
                    job.items.append(item)

            emit("image", {
                "item": item.public_dict(job.job_id),
                "checked": current_checked,
                "total": len(candidates),
                "verified": len(job.items),
                "skipped": len(job.skipped),
            })

    with job.lock:
        job.items.sort(key=lambda i: i.order)
    job.duration_ms = int((time.monotonic() - t0) * 1000)
    done_payload = _build_summary_payload(job)
    done_payload["images"] = [i.public_dict(job.job_id) for i in job.items]
    emit("done", done_payload)
    return job


def _build_summary_payload(job: ExtractionJob) -> dict:
    total_bytes = sum(i.size for i in job.items)
    return {
        "job_id": job.job_id,
        "source_url": job.source_url,
        "final_url": job.final_url,
        "page_title": job.page_title,
        "total_candidates": job.total_candidates,
        "verified_count": len(job.items),
        "skipped_count": len(job.skipped),
        "total_bytes": total_bytes,
        "stylesheets_scanned": job.stylesheets_scanned,
        "duration_ms": job.duration_ms,
        "skipped": [asdict(s) for s in job.skipped[:200]],
    }


def make_zip_name(job: ExtractionJob) -> str:
    host = urlparse(job.final_url).netloc or "website"
    host = host.replace("www.", "")
    host = re.sub(r"[^a-zA-Z0-9.-]+", "-", host).strip("-")
    stamp = time.strftime("%Y%m%d-%H%M")
    return f"{host}-images-{stamp}.zip"


def build_zip_bytes(
    job: ExtractionJob,
    selected_ids: Optional[Iterable[str]] = None,
    organize_folders: bool = False,
    include_manifest: bool = True,
) -> Tuple[bytes, str, int]:
    """Pack selected (or all) verified images into an in-memory ZIP archive.

    Returns (zip_bytes, zip_filename, count_packed).
    """
    selected_set = set(selected_ids) if selected_ids is not None else None
    with job.lock:
        items = [
            item for item in job.items
            if (selected_set is None or item.id in selected_set) and os.path.isfile(item.file_path)
        ]

    if not items:
        raise ValueError("No images selected or available to pack.")

    buf = io.BytesIO()
    used_arcnames: Set[str] = set()
    manifest_entries: List[dict] = []

    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in items:
            folder = category_folder_for_item(item) if organize_folders else ""
            arcname = f"{folder}/{item.filename}" if folder else item.filename

            # Ensure unique path inside ZIP even when grouping.
            if arcname.lower() in used_arcnames:
                stem, ext = os.path.splitext(item.filename)
                n = 2
                while True:
                    cand = f"{folder}/{stem}_{n}{ext}" if folder else f"{stem}_{n}{ext}"
                    if cand.lower() not in used_arcnames:
                        arcname = cand
                        break
                    n += 1
            used_arcnames.add(arcname.lower())

            # Already-compressed raster formats benefit from STORED (faster, zero bloat).
            compress = zipfile.ZIP_DEFLATED if item.format in ("SVG", "BMP", "ICO", "TIFF") else zipfile.ZIP_STORED
            zf.write(item.file_path, arcname=arcname, compress_type=compress)

            manifest_entries.append({
                "file": arcname,
                "source_url": item.url,
                "source_type": item.source,
                "format": item.format,
                "width": item.width,
                "height": item.height,
                "size_bytes": item.size,
                "alt": item.alt,
                "sha256": item.sha256,
            })

        if include_manifest:
            manifest = {
                "source_page": job.final_url,
                "page_title": job.page_title,
                "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(job.created_at)),
                "image_count": len(manifest_entries),
                "total_bytes": sum(e["size_bytes"] for e in manifest_entries),
                "images": manifest_entries,
            }
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, indent=2, ensure_ascii=False),
                compress_type=zipfile.ZIP_DEFLATED,
            )

    zip_bytes = buf.getvalue()
    return zip_bytes, make_zip_name(job), len(items)
