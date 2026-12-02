# Mehr Comp (مهرکامپ)

> **Mehr Comp** is an image compression, resizing, and format-conversion web app with a **Liquid Glass** RTL Persian UI, live split-slider comparison, lossless codec support, and RAM-only image processing.

Inspired by the workflow of [Squoosh](https://github.com/GoogleChromeLabs/squoosh), **Mehr Comp (مهرکامپ)** pairs a zero-framework vanilla ES module frontend with a hardened Python + Pillow backend.

---

## Privacy

All uploaded images are decoded, resized, and encoded **strictly in temporary RAM** inside the backend request lifecycle. No uploaded image or converted output is ever written to disk, stored in a database, or logged.

---

## Features

- **Format Conversion:** `PNG`, `WebP`, `JPEG`, `TIFF`, and `BMP` with lossless defaults (`lossless=True`, `exact=True` alpha preservation for WebP, `tiff_lzw` for TIFF) and quality control (`1–100`).
- **Smart Resizing & Resampling:** Scale by percentage (`scale`) or target width/height (`contain`, `cover`, `exact`) with `Lanczos3`, `Bicubic`, `Hamming`, and `Nearest`, plus no-upscale protection and passthrough when unchanged.
- **Metadata & Color Integrity:** Preserves ICC color profiles, EXIF orientation, and DPI metadata; auto-flattens RGBA alpha cleanly when targeting JPEG.
- **Live Two-Up Studio:** Interactive split-slider (`two-up`) and side-by-side comparison, zoom/pan controls, and instant byte-size delta reporting.
- **Batch Processing:** Multi-file selection and sanitized ZIP archive export via `POST /api/zip`.
- **Self-Hosted & Hardened:** Local WOFF2 fonts (`Geist`, `Geist Mono`, `Vazirmatn`), strict CSP (`default-src 'self'`), DNS-rebinding/Host & Origin checks, IP rate limiting, gzip compression, `/robots.txt`, and `/sitemap.xml`.

---

## Developing

### Prerequisites

- Python `3.10+` (tested on `3.12`)
- `Pillow>=10.0.0`

### Quickstart

```bash
git clone https://github.com/mehradkoulaei/mehr-comp.git
cd mehr-comp

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python3 app.py
```

The server starts on `http://127.0.0.1:8765` and opens in your default browser (pass `--no-browser` for headless mode).

### Configuration

Copy `.env.example` or export environment variables directly when deploying publicly behind a reverse proxy (such as Nginx or Caddy):

| Variable | Default | Description |
| :--- | :--- | :--- |
| `HOST` | `127.0.0.1` (`0.0.0.0` if `PORT` is set) | Bind address |
| `PORT` | `8765` | Listening port |
| `PUBLIC_URL` | Dynamic from `Host` | Canonical origin for `canonical`, Open Graph tags, `robots.txt`, and `sitemap.xml` |
| `TRUST_PROXY` | `0` | Set to `1` to honor `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-For` |
| `ALLOWED_HOSTS` | Localhost only when bound locally | Comma-separated allowed `Host` values |
| `MAX_UPLOAD_MB` | `100` | Maximum upload body size in megabytes |
| `RATE_LIMIT_PER_MIN` | `120` | Per-IP `POST` request limit per minute |

### Testing

```bash
python3 -m unittest -v test_app.py
node --check static/client/app.js
```

---

## Repository Structure

```text
mehr-comp/
├── app.py                # Python HTTP server, Pillow pipeline, security & SEO routes
├── index.html            # Landing page, studio workspace & JSON-LD structured data
├── test_app.py           # Unit, security & SEO regression tests
├── requirements.txt      # Python runtime dependencies
├── .env.example          # Sample public deployment environment configuration
├── CONTRIBUTING.md       # Contribution guidelines
├── LICENSE               # Apache-2.0 License
└── static/
    ├── app.css           # Liquid Glass & Obsidian Graphite styles
    ├── fonts.css         # Self-hosted @font-face declarations
    ├── og-image.png      # Open Graph preview card (1200x630)
    ├── fonts/            # Self-hosted WOFF2 font files
    └── client/           # Vanilla ES modules (app.js, options.js, two-up.js)
```

---

## License

Licensed under the [Apache License 2.0](LICENSE).
