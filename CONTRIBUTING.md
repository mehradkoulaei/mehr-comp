# Contributing to Mehr Comp (مهرکامپ)

Thanks for helping improve **Mehr Comp**! This project is designed to stay lightweight, fast, privacy-preserving, and framework-free.

## Project Structure

- `app.py` — Unified HTTP server & PEP 3333 WSGI `application`, Pillow image processing pipeline, security guards, gzip delivery, and SEO routes (`/robots.txt`, `/sitemap.xml`, `/privacy`, `/terms`)
- `passenger_wsgi.py` — WSGI entry point for LiteSpeed / Phusion Passenger / cPanel Python hosting
- `index.html` — Persian RTL landing page, Liquid Glass studio workspace, and structured data (JSON-LD)
- `static/app.css` — Obsidian Graphite + Liquid Glass design system and responsive layout styles
- `static/fonts.css` & `static/fonts/` — Self-hosted WOFF2 typography (`Geist`, `Geist Mono`, `Vazirmatn`)
- `static/client/` — Vanilla ES modules (`app.js`, `options.js`, `two-up.js`)
- `test_app.py` — Unit and integration test suite

## Development Workflow

1. Create and activate a virtual environment, then install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Run the full test suite and JavaScript syntax check before committing:
   ```bash
   python3 -m unittest -v test_app.py
   node --check static/client/app.js
   ```
3. Keep external runtime dependencies minimal (`Pillow` only), preserve self-hosted CSP compliance (`default-src 'self'`), and avoid writing uploaded user images to disk.
