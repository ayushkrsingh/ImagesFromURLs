# IMGbundle

A lightweight local web app that takes a website URL, finds and verifies its images, and packs your selection into a ZIP file, or you can download them separately.

## What it does

- Scans HTML, `srcset`, `<picture>`, lazy-load attributes, `<noscript>` fallbacks, inline and linked CSS stylesheets, inline SVGs, data URIs, Open Graph/favicon tags, video posters, direct image links, JSON-LD, and script-embedded URLs.
- Also accepts a direct link to an image file.
- Verifies downloaded files with Pillow and magic-byte checks (so broken links and HTML error pages are skipped), reads dimensions, assigns matching extensions, and skips duplicate files using SHA-256.
- Streams results into the gallery as they load, with filtering by format, minimum size, source, and search.
- Supports natural aspect-ratio masonry (`Original`) or uniform `Square` tiles, light and dark themes, a lightbox preview, and optional folder grouping or `manifest.json` inside the ZIP.

## Requirements

- Python 3.10+
- `requests`
- `Pillow`

## Quick start

```bash
git clone https://github.com/ayushkrsingh/ImagesFromURLs
cd ImagesFromURLs
pip install -r requirements.txt
python3 server.py
```

Open `http://127.0.0.1:8765` in your browser.

## Configuration

Optional environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `8765` | Server port |
| `BLOCK_PRIVATE_URLS` | `0` | Set to `1` to block private and loopback addresses |

## Project layout

```text
image-extractor/
├── server.py          # HTTP server and API endpoints
├── extractor.py       # Image discovery, verification, caching, and ZIP packing
├── test_extractor.py  # Local fixture and API tests
├── requirements.txt   # Python dependencies
└── public/
    ├── index.html
    ├── styles.css
    ├── app.js
    └── fonts/         # Self-hosted Montserrat variable font
```

## Notes

- Static HTML, server-rendered pages, CSS assets, and embedded JSON/script URLs are supported. Pages that render images exclusively with client-side JavaScript after load may not return every image.
