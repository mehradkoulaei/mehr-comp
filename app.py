#!/usr/bin/env python3
"""Mehr Comp (مهرکامپ) — lossless image format converter & resizer with a Liquid Glass web UI."""

from __future__ import annotations

import gzip
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import re
import socket
import struct
import sys
import threading
import time
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urlparse
import webbrowser

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "32")) * 1024 * 1024
MAX_DIMENSION = 16384
MAX_PIXELS = 100_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
PROCESS_SEMAPHORE = threading.BoundedSemaphore(4)
HOST_HEADER_RE = re.compile(r"^(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(:\d{1,5})?$")
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, list[float]] = {}
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; "
    "img-src 'self' blob: data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'"
)

FORMAT_SPECS: dict[str, tuple[str, str, bool, dict]] = {
    "PNG": ("image/png", ".png", True, {"compress_level": 6}),
    "WEBP": ("image/webp", ".webp", True, {"lossless": True, "quality": 100, "method": 4, "exact": True}),
    "TIFF": ("image/tiff", ".tiff", True, {"compression": "tiff_lzw"}),
    "BMP": ("image/bmp", ".bmp", True, {}),
    "JPEG": ("image/jpeg", ".jpg", False, {"quality": 100, "subsampling": 0, "optimize": True}),
}

FORMAT_ALIASES = {"JPG": "JPEG", "TIF": "TIFF"}
VALID_RESIZE_MODES = {"keep", "scale", "dimensions"}
VALID_FIT_MODES = {"contain", "cover", "exact"}
RESAMPLE_MAP: dict[str, Image.Resampling] = {
    "lanczos": Image.Resampling.LANCZOS,
    "bicubic": Image.Resampling.BICUBIC,
    "hamming": Image.Resampling.HAMMING,
    "nearest": Image.Resampling.NEAREST,
}
EXIF_ORIENTATION_TAG = 274
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))
STATIC_MIME = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".woff2": "font/woff2",
}
COMPRESSIBLE_PREFIXES = ("text/", "application/javascript", "application/xml", "image/svg+xml")


def _build_llms_txt(origin: str, max_mb: int) -> str:
    return (
        "# Mehr Comp (مهرکامپ)\n\n"
        "> Lossless & quality-controlled single-image converter and resizer in Python + Pillow, "
        "processing images strictly in temporary RAM with zero disk persistence.\n\n"
        f"- Canonical URL: {origin}/\n"
        f"- Health & Capabilities JSON: {origin}/api/health\n"
        f"- Image Processing Endpoint: POST {origin}/api/process\n\n"
        "## Capabilities & Limits\n\n"
        "- Processing Mode: Single image per request (stateless, RAM-only)\n"
        "- Formats (`format`): `SAME`, `PNG`, `WEBP`, `JPEG`, `TIFF`, `BMP`\n"
        "- Resize Modes (`resizeMode`): `keep`, `scale`, `dimensions`\n"
        "- Fit Modes (`fitMode` when `resizeMode=dimensions`): `contain`, `cover`, `exact`\n"
        "- Resampling Filters (`resample`): `lanczos`, `bicubic`, `hamming`, `nearest`\n"
        f"- Limits: `maxUploadMb={max_mb}`, `maxDimension={MAX_DIMENSION}`, `maxPixels={MAX_PIXELS}`\n\n"
        "## HTTP API (`POST /api/process`)\n\n"
        "Send raw image bytes as the HTTP request body (`Content-Type: application/octet-stream` or image MIME) "
        "and pass options as query parameters.\n\n"
        "### Query Parameters\n\n"
        "- `format`: Target format (`SAME` default, or `PNG`, `WEBP`, `JPEG`, `TIFF`, `BMP`)\n"
        "- `resizeMode`: `keep` (default), `scale`, or `dimensions`\n"
        "- `scalePct`: Integer percentage `1..400` (used when `resizeMode=scale`, default `100`)\n"
        "- `width`: Integer pixels `1..16384` (optional when `resizeMode=dimensions`)\n"
        "- `height`: Integer pixels `1..16384` (optional when `resizeMode=dimensions`)\n"
        "- `fitMode`: `contain` (default), `cover`, `exact`\n"
        "- `noUpscale`: `true` (default) or `false`\n"
        "- `resample`: `lanczos` (default), `bicubic`, `hamming`, `nearest`\n"
        "- `quality`: Integer `1..100` (default `100`; `100` uses lossless encoding for PNG/WEBP/TIFF/BMP)\n\n"
        "### Request & Response Headers\n\n"
        "- Request header `X-Filename`: Optional URL-encoded source filename (e.g. `photo.png`)\n"
        "- Response headers: `X-Orig-Width`, `X-Orig-Height`, `X-Orig-Format`, `X-Width`, `X-Height`, "
        "`X-Format`, `X-Lossless`, `X-Passthrough`, `X-Quality`, `X-Resample`, `X-Filename`\n"
        "- Errors: `400` invalid image/params, `403` invalid Host/Origin/Sec-Fetch-Site, `413` payload too large, "
        "`429` rate limit exceeded, `503` worker concurrency limit reached\n\n"
        "### Example (`curl`)\n\n"
        "```bash\n"
        f"curl -fsS -X POST \"{origin}/api/process?format=WEBP&quality=80&resizeMode=scale&scalePct=50\" \\\n"
        "  -H \"X-Filename: photo.png\" \\\n"
        "  --data-binary @photo.png \\\n"
        "  -o output.webp\n"
        "```\n\n"
        "## Browser & Keyboard Automation\n\n"
        "- Global hotkeys (EN & FA physical key layout): `O` pick file, `?` shortcuts modal, `Esc` close, "
        "`1..4` load demo samples on landing page.\n"
        "- Workspace hotkeys: `S` or `Ctrl/Cmd+S` download right output, `V` toggle slider/side-by-side, "
        "`B` cycle background, `+`/`-`/`0`/`Z` zoom controls, `[`/`]` adjust split slider, `L`/`R` toggle panels.\n"
        "- JS Bridge (`window.mehrComp`): `getState()`, `loadDemo(kind)`, `setOptions(side, patch)`, "
        "`setViewMode(mode)`, `setBackground(bg)`, `zoom(action)`, `openShortcuts()`, `closeWorkspace()`.\n"
        "- WebMCP: Automatically registers context tools via `navigator.modelContext.provideContext` when supported.\n"
    )


def canonical_format(fmt: str | None) -> str | None:
    if not fmt:
        return None
    upper = fmt.strip().upper()
    return FORMAT_ALIASES.get(upper, upper)


def safe_filename(raw_name: str, ext: str) -> str:
    base = os.path.basename(unquote(raw_name or "image").replace("\\", "/"))
    stem, _ = os.path.splitext(base)
    cleaned = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", "_", stem).strip(" .") or "image"
    return f"{cleaned}{ext}"


def _parse_int(value: object, name: str, minimum: int = 1, maximum: int = MAX_DIMENSION) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if parsed < minimum or parsed > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def _compute_target_size(orig_w: int, orig_h: int, opts: dict) -> tuple[int, int, str]:
    resize_mode = (opts.get("resizeMode") or "keep").strip().lower()
    if resize_mode not in VALID_RESIZE_MODES:
        raise ValueError(f"Unsupported resizeMode: {resize_mode}")

    no_upscale = bool(opts.get("noUpscale", True))

    if resize_mode == "keep":
        return orig_w, orig_h, "exact"

    if resize_mode == "scale":
        raw_pct = opts.get("scalePct", 100)
        try:
            pct = float(raw_pct)
        except (TypeError, ValueError) as exc:
            raise ValueError("scalePct must be a number.") from exc
        if not (1 <= pct <= 1000):
            raise ValueError("scalePct must be between 1 and 1000.")
        if no_upscale and pct > 100:
            pct = 100.0
        new_w = max(1, round(orig_w * pct / 100.0))
        new_h = max(1, round(orig_h * pct / 100.0))
        _validate_bounds(new_w, new_h)
        return new_w, new_h, "exact"

    fit_mode = (opts.get("fitMode") or "contain").strip().lower()
    if fit_mode not in VALID_FIT_MODES:
        raise ValueError(f"Unsupported fitMode: {fit_mode}")

    req_w = _parse_int(opts.get("width"), "width")
    req_h = _parse_int(opts.get("height"), "height")
    if req_w is None and req_h is None:
        raise ValueError("At least one of width or height is required.")

    if req_w is None:
        assert req_h is not None
        req_w = max(1, round(orig_w * (req_h / orig_h)))
    elif req_h is None:
        req_h = max(1, round(orig_h * (req_w / orig_w)))

    if fit_mode == "contain":
        scale = min(req_w / orig_w, req_h / orig_h)
        if no_upscale:
            scale = min(1.0, scale)
        new_w = max(1, round(orig_w * scale))
        new_h = max(1, round(orig_h * scale))
    else:
        if no_upscale:
            new_w = min(req_w, orig_w)
            new_h = min(req_h, orig_h)
        else:
            new_w = req_w
            new_h = req_h

    _validate_bounds(new_w, new_h)
    return new_w, new_h, fit_mode


def _validate_bounds(width: int, height: int) -> None:
    if width < 1 or height < 1 or width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise ValueError(f"Target dimensions {width}x{height} exceed 1..{MAX_DIMENSION}.")
    if width * height > MAX_PIXELS:
        raise ValueError(f"Target pixel count {width * height} exceeds {MAX_PIXELS}.")


def _quantize_for_size(im: Image.Image, quality: int) -> Image.Image:
    """Map quality 1..99 to an adaptive 2..256 color palette for lossless container formats."""
    colors = max(2, min(256, round(2 + (quality / 99.0) * 254)))
    has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    if has_alpha:
        return im.convert("RGBA").quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
    return im.convert("RGB").quantize(colors=colors, method=Image.Quantize.MEDIANCUT)


def _prepare_mode_for_format(im: Image.Image, target_fmt: str) -> Image.Image:
    if target_fmt in ("JPEG", "BMP"):
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            return bg
        return im.convert("RGB") if im.mode != "RGB" else im

    if im.mode == "CMYK" and target_fmt in ("PNG", "WEBP"):
        return im.convert("RGB")
    if im.mode in ("LA", "PA") and target_fmt == "TIFF":
        return im.convert("RGBA")
    if im.mode not in ("1", "L", "LA", "P", "PA", "RGB", "RGBA", "CMYK"):
        return im.convert("RGBA" if "A" in im.getbands() else "RGB")

    return im


def process_image(data: bytes, opts: dict | None = None, filename: str = "image") -> tuple[bytes, str, dict]:
    """Convert and/or resize image bytes with maximum fidelity and metadata preservation."""
    if not data:
        raise ValueError("Empty image payload.")

    opts = opts or {}
    try:
        with Image.open(io.BytesIO(data)) as src:
            orig_format = canonical_format(src.format) or "PNG"
            _validate_bounds(src.width, src.height)

            exif_obj = src.getexif()
            orientation = exif_obj.get(EXIF_ORIENTATION_TAG, 1)
            icc_profile = src.info.get("icc_profile")
            dpi = src.info.get("dpi")

            # Bake EXIF rotation into pixels only when rotated, keeping ICC & remaining EXIF.
            im = ImageOps.exif_transpose(src) if orientation != 1 else src.copy()
            if orientation != 1 and EXIF_ORIENTATION_TAG in exif_obj:
                exif_obj[EXIF_ORIENTATION_TAG] = 1
            exif_bytes = exif_obj.tobytes() if len(exif_obj) > 0 else b""
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError(f"Invalid or unsupported image: {exc}") from exc

    orig_w, orig_h = im.size

    requested_fmt = canonical_format(opts.get("format") or "SAME") or "SAME"
    if requested_fmt == "SAME":
        target_fmt = orig_format if orig_format in FORMAT_SPECS else "PNG"
    elif requested_fmt in FORMAT_SPECS:
        target_fmt = requested_fmt
    else:
        raise ValueError(f"Unsupported output format: {requested_fmt}")

    mime, ext, is_lossless, save_kwargs = FORMAT_SPECS[target_fmt]
    resample_key = (opts.get("resample") or "lanczos").strip().lower()
    if resample_key not in RESAMPLE_MAP:
        raise ValueError(f"Unsupported resample method: {resample_key}")
    resample_filter = RESAMPLE_MAP[resample_key]

    quality = _parse_int(opts.get("quality"), "quality", minimum=1, maximum=100)
    if quality is None:
        quality = 100

    new_w, new_h, fit_mode = _compute_target_size(orig_w, orig_h, opts)
    out_name = safe_filename(filename, ext)

    # Exact passthrough when format, dimensions, orientation, and quality (100) are unchanged.
    can_passthrough = (
        target_fmt == orig_format
        and (new_w, new_h) == (orig_w, orig_h)
        and orientation == 1
        and quality == 100
    )
    if can_passthrough:
        meta = {
            "origWidth": orig_w,
            "origHeight": orig_h,
            "origFormat": orig_format,
            "width": orig_w,
            "height": orig_h,
            "format": target_fmt,
            "lossless": is_lossless,
            "passthrough": True,
            "quality": quality,
            "resample": resample_key,
            "filename": out_name,
        }
        return data, mime, meta

    try:
        if (new_w, new_h) != (orig_w, orig_h):
            # Pillow falls back to nearest-neighbor on palette modes; promote before smooth resampling.
            if resample_key != "nearest" and im.mode in ("P", "PA"):
                im = im.convert("RGBA" if ("transparency" in im.info or im.mode == "PA") else "RGB")
            if fit_mode == "cover":
                im = ImageOps.fit(im, (new_w, new_h), method=resample_filter)
            else:
                im = im.resize((new_w, new_h), resample=resample_filter)

        im = _prepare_mode_for_format(im, target_fmt)

        kwargs = dict(save_kwargs)
        effective_lossless = is_lossless and quality == 100
        if target_fmt == "JPEG":
            kwargs["quality"] = quality
            kwargs["subsampling"] = 0 if quality >= 90 else 2
        elif target_fmt == "WEBP":
            if quality < 100:
                kwargs = {"lossless": False, "quality": quality, "method": 4}
        elif quality < 100:
            if target_fmt == "TIFF" and im.mode in ("RGB", "L"):
                kwargs = {"compression": "tiff_jpeg", "quality": quality}
            else:
                im = _quantize_for_size(im, quality)
                if target_fmt == "PNG":
                    kwargs = {"compress_level": 9, "optimize": True}

        if icc_profile and target_fmt != "BMP":
            kwargs["icc_profile"] = icc_profile
        if dpi and target_fmt in ("PNG", "JPEG", "TIFF"):
            kwargs["dpi"] = dpi
        if exif_bytes and target_fmt in ("PNG", "WEBP", "TIFF", "JPEG"):
            kwargs["exif"] = exif_bytes

        out = io.BytesIO()
        im.save(out, format=target_fmt, **kwargs)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, EOFError, struct.error, TypeError) as exc:
        raise ValueError(f"Invalid or unsupported image: {exc}") from exc

    meta = {
        "origWidth": orig_w,
        "origHeight": orig_h,
        "origFormat": orig_format,
        "width": im.width,
        "height": im.height,
        "format": target_fmt,
        "lossless": effective_lossless,
        "passthrough": False,
        "quality": quality,
        "resample": resample_key,
        "filename": out_name,
    }
    return out.getvalue(), mime, meta


def _render_glass_subpage(
    *,
    title_text: str,
    badge_text: str,
    heading_text: str,
    body_text: str,
    description_text: str = "",
    canonical_url: str | None = None,
    origin: str = "",
    robots_content: str = "index, follow",
    centered: bool = False,
) -> bytes:
    """Render an Obsidian Graphite Liquid Glass subpage (privacy, terms, 404)."""
    align_css = "text-align:center;align-items:center;" if centered else "text-align:start;align-items:flex-start;"
    safe_desc = html.escape(description_text or body_text, quote=True)
    canonical_tag = f"<link rel=\"canonical\" href=\"{html.escape(canonical_url, quote=True)}\">" if canonical_url else ""
    og_image = f"{html.escape(origin, quote=True)}/static/og-image.png" if origin else "/static/og-image.png"
    og_url_tag = f"<meta property=\"og:url\" content=\"{html.escape(canonical_url, quote=True)}\">" if canonical_url else ""
    return (
        "<!DOCTYPE html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">"
        "<meta name=\"theme-color\" content=\"#09090b\">"
        f"<meta name=\"robots\" content=\"{robots_content}\">"
        f"<title>{title_text} | مهرکامپ</title>"
        f"<meta name=\"description\" content=\"{safe_desc}\">"
        f"{canonical_tag}"
        "<meta property=\"og:type\" content=\"website\">"
        "<meta property=\"og:locale\" content=\"fa_IR\">"
        "<meta property=\"og:site_name\" content=\"مهرکامپ\">"
        f"{og_url_tag}"
        f"<meta property=\"og:title\" content=\"{title_text} | مهرکامپ\">"
        f"<meta property=\"og:description\" content=\"{safe_desc}\">"
        f"<meta property=\"og:image\" content=\"{og_image}\">"
        "<link rel=\"icon\" type=\"image/svg+xml\" href=\"/favicon.svg\">"
        "<link rel=\"stylesheet\" href=\"/static/fonts.css\">"
        "<style>"
        "*,*::before,*::after{box-sizing:border-box}"
        ":root{color-scheme:dark;--ease:cubic-bezier(0.22,1,0.36,1)}"
        "body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:24px;"
        "background:radial-gradient(95% 60% at 50% -14%,rgba(255,255,255,.10),rgba(228,228,231,.03) 54%,transparent 78%),"
        "radial-gradient(75% 55% at 88% 104%,rgba(255,255,255,.05),transparent 62%),#09090b;"
        "color:#f5f5f7;font-family:Geist,Vazirmatn,system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased;overflow-x:clip}"
        ".ambient-grid{position:fixed;inset:0;pointer-events:none;"
        "background-image:linear-gradient(to bottom,rgba(255,255,255,.026) 1px,transparent 1px),linear-gradient(to right,rgba(255,255,255,.026) 1px,transparent 1px);"
        "background-size:72px 72px;-webkit-mask-image:radial-gradient(ellipse 80% 65% at 50% 35%,#000 12%,transparent 80%);"
        "mask-image:radial-gradient(ellipse 80% 65% at 50% 35%,#000 12%,transparent 80%)}"
        ".card{position:relative;isolation:isolate;overflow:hidden;width:100%;max-width:520px;padding:32px;border-radius:28px;"
        "background:linear-gradient(152deg,rgba(255,255,255,.10) 0%,rgba(255,255,255,.03) 48%,rgba(255,255,255,.05) 100%),rgba(24,24,28,.54);"
        "-webkit-backdrop-filter:blur(28px) saturate(160%) brightness(1.05);backdrop-filter:blur(28px) saturate(160%) brightness(1.05);"
        "box-shadow:0 24px 60px -16px rgba(0,0,0,.72),0 8px 20px -6px rgba(0,0,0,.45),inset 0 1px 0 rgba(255,255,255,.22),inset 0 -1px 0 rgba(255,255,255,.06);"
        f"display:flex;flex-direction:column;gap:16px;{align_css}}}"
        ".card::before{content:'';position:absolute;inset:0;border-radius:inherit;padding:1px;"
        "background:linear-gradient(135deg,rgba(255,255,255,.36) 0%,rgba(255,255,255,.09) 36%,rgba(255,255,255,.03) 68%,rgba(255,255,255,.18) 100%);"
        "-webkit-mask:linear-gradient(#fff 0 0) content-box,linear-gradient(#fff 0 0);-webkit-mask-composite:xor;"
        "mask:linear-gradient(#fff 0 0) content-box,linear-gradient(#fff 0 0);mask-composite:exclude;pointer-events:none}"
        ".pill{display:inline-flex;align-items:center;gap:8px;padding:6px 14px;border-radius:9999px;"
        "background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.16);box-shadow:inset 0 1px 0 rgba(255,255,255,.22);"
        "font-size:12px;line-height:16px;color:#a1a1aa}"
        ".dot{width:7px;height:7px;border-radius:50%;background:#64d2ff;box-shadow:0 0 8px rgba(100,210,255,.55)}"
        "h1{margin:0;font-size:28px;line-height:36px;font-weight:600;letter-spacing:-0.01em;text-wrap:balance}"
        "p{margin:0 0 8px;color:#a1a1aa;font-size:15px;line-height:24px;text-wrap:pretty}"
        ".btn{display:inline-flex;align-items:center;justify-content:center;height:42px;padding:0 20px;border-radius:9999px;"
        "background:linear-gradient(180deg,#ffffff 0%,#e4e4e7 100%);color:#09090b;border:1px solid rgba(255,255,255,.72);"
        "box-shadow:0 12px 28px -8px rgba(255,255,255,.22),inset 0 1px 0 #ffffff;text-decoration:none;font-weight:600;font-size:14px;line-height:20px;"
        "transition:transform 200ms var(--ease),box-shadow 200ms var(--ease)}"
        "@media(hover:hover)and(pointer:fine){.btn:hover{transform:translateY(-1px);box-shadow:0 16px 32px -8px rgba(255,255,255,.28),inset 0 1px 0 #ffffff}}"
        ".btn:active{transform:scale(0.97);transition-duration:120ms}"
        ":focus-visible{outline:2px solid #64d2ff;outline-offset:2px}"
        "@media(prefers-reduced-motion:no-preference){.card{animation:enter 460ms var(--ease) both}@keyframes enter{from{opacity:0;transform:translateY(12px) scale(.985)}to{opacity:1;transform:none}}}"
        "@media(prefers-reduced-motion:reduce){.btn:hover,.btn:active{transform:none}}"
        "@media(prefers-reduced-transparency:reduce){.card{background:#18181b;-webkit-backdrop-filter:none;backdrop-filter:none}}"
        "@media(forced-colors:active){.card,.pill,.btn{border:1px solid CanvasText}}"
        "</style></head><body><div class=\"ambient-grid\" aria-hidden=\"true\"></div>"
        "<main class=\"card\">"
        f"<span class=\"pill\"><span class=\"dot\" aria-hidden=\"true\"></span><span>{badge_text}</span></span>"
        f"<h1>{heading_text}</h1><p>{body_text}</p>"
        "<a class=\"btn\" href=\"/\">بازگشت به استودیو</a></main></body></html>"
    ).encode("utf-8")


class LocalThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64


class ImageStudioHandler(BaseHTTPRequestHandler):
    server_version = "MehrComp"
    sys_version = ""
    timeout = 15

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean unless explicitly printed at startup.

_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
)

_HTTP_STATUS_TEXT: dict[int, str] = {
    200: "200 OK",
    301: "301 Moved Permanently",
    400: "400 Bad Request",
    403: "403 Forbidden",
    404: "404 Not Found",
    405: "405 Method Not Allowed",
    413: "413 Content Too Large",
    429: "429 Too Many Requests",
    503: "503 Service Unavailable",
}


def _trust_proxy() -> bool:
    return os.environ.get("TRUST_PROXY", "").strip().lower() in ("1", "true", "yes")


def _client_ip(headers: dict[str, str], peer_ip: str) -> str:
    if _trust_proxy():
        fwd = headers.get("x-forwarded-for", "").split(",")[0].strip()
        if fwd:
            return fwd
    return peer_ip


def _make_response(
    status: int,
    content_type: str,
    content: bytes,
    headers: dict[str, str],
    *,
    extra_headers: list[tuple[str, str]] | None = None,
    cache_control: str | None = None,
    include_csp: bool = False,
) -> tuple[int, list[tuple[str, str]], bytes]:
    payload = content
    compressed = False
    if (
        len(payload) >= 256
        and content_type.startswith(COMPRESSIBLE_PREFIXES)
        and "gzip" in headers.get("accept-encoding", "").lower()
    ):
        payload = gzip.compress(payload, compresslevel=6)
        compressed = True
    out_headers: list[tuple[str, str]] = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(payload))),
    ]
    if compressed:
        out_headers.append(("Content-Encoding", "gzip"))
    if content_type.startswith(COMPRESSIBLE_PREFIXES):
        out_headers.append(("Vary", "Accept-Encoding"))
    if include_csp:
        out_headers.append(("Content-Security-Policy", CSP_POLICY))
    if cache_control:
        out_headers.append(("Cache-Control", cache_control))
    if extra_headers:
        out_headers.extend(extra_headers)
    out_headers.extend(_SECURITY_HEADERS)
    return status, out_headers, payload


def _json_response(
    status: int,
    payload: dict,
    headers: dict[str, str],
    extra_headers: list[tuple[str, str]] | None = None,
) -> tuple[int, list[tuple[str, str]], bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _make_response(
        status,
        "application/json; charset=utf-8",
        body,
        headers,
        extra_headers=extra_headers,
    )


def _check_rate_limit(headers: dict[str, str], peer_ip: str) -> tuple[int, list[tuple[str, str]], bytes] | None:
    try:
        limit = int(os.environ.get("RATE_LIMIT_PER_MIN", "120"))
    except ValueError:
        limit = 120
    if limit <= 0:
        return None
    now = time.monotonic()
    cutoff = now - 60.0
    ip = _client_ip(headers, peer_ip)
    with _RATE_LOCK:
        if len(_RATE_BUCKETS) > 4096:
            stale = [k for k, ts in _RATE_BUCKETS.items() if not ts or ts[-1] < cutoff]
            for k in stale:
                del _RATE_BUCKETS[k]
            if len(_RATE_BUCKETS) > 4096:
                _RATE_BUCKETS.clear()
        bucket = [t for t in _RATE_BUCKETS.get(ip, ()) if t >= cutoff]
        if len(bucket) >= limit:
            _RATE_BUCKETS[ip] = bucket
            return _json_response(
                429,
                {"error": "Too many requests; please retry shortly."},
                headers,
                extra_headers=[("Retry-After", "60")],
            )
        bucket.append(now)
        _RATE_BUCKETS[ip] = bucket
    return None


def _verify_request(
    headers: dict[str, str],
    *,
    is_post: bool,
    bind_address: tuple[str, int] | None,
) -> tuple[int, list[tuple[str, str]], bytes] | None:
    host = headers.get("host", "").strip().lower()
    if not host or not HOST_HEADER_RE.fullmatch(host):
        return _json_response(403, {"error": "Forbidden host."}, headers)

    host_no_port = host.rsplit(":", 1)[0] if not host.endswith("]") and ":" in host else host
    allowed_env = [h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]

    if allowed_env:
        if host not in allowed_env and host_no_port not in allowed_env:
            return _json_response(403, {"error": "Forbidden host."}, headers)
    elif bind_address is not None and bind_address[0] in ("127.0.0.1", "::1") and not _trust_proxy():
        port = bind_address[1]
        local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if host not in local_hosts:
            return _json_response(403, {"error": "Forbidden host."}, headers)

    if is_post:
        fetch_site = headers.get("sec-fetch-site", "").strip().lower()
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return _json_response(403, {"error": "Cross-site requests are not allowed."}, headers)

        origin = headers.get("origin", "").strip()
        if origin:
            parsed_origin = urlparse(origin)
            expected_host = host
            if _trust_proxy():
                xf_host = headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
                if xf_host and HOST_HEADER_RE.fullmatch(xf_host):
                    expected_host = xf_host
            if parsed_origin.scheme not in ("http", "https") or parsed_origin.netloc.lower() != expected_host:
                return _json_response(403, {"error": "Cross-origin requests are not allowed."}, headers)
    return None


def _public_origin(
    headers: dict[str, str],
    bind_address: tuple[str, int] | None,
    default_scheme: str = "http",
) -> str:
    pub = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    if pub:
        return pub
    host = headers.get("host", "").strip().lower()
    scheme = "https" if default_scheme == "https" else "http"
    if _trust_proxy():
        xf_host = headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
        if xf_host and HOST_HEADER_RE.fullmatch(xf_host):
            host = xf_host
        xf_proto = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        if xf_proto in ("http", "https"):
            scheme = xf_proto
    if not host or not HOST_HEADER_RE.fullmatch(host):
        port = bind_address[1] if bind_address else 8765
        host = f"127.0.0.1:{port}"
    return f"{scheme}://{host}"


def handle_http_request(
    method: str,
    path_with_query: str,
    headers: dict[str, str],
    read_body: Callable[[], bytes],
    *,
    bind_address: tuple[str, int] | None = None,
    peer_ip: str = "127.0.0.1",
    default_scheme: str = "http",
) -> tuple[int, list[tuple[str, str]], bytes]:
    upper_method = method.upper()
    if upper_method not in ("GET", "HEAD", "POST"):
        return _json_response(405, {"error": "Method not allowed."}, headers)

    is_post = upper_method == "POST"
    err = _verify_request(headers, is_post=is_post, bind_address=bind_address)
    if err is not None:
        return err

    parsed = urlparse(path_with_query)

    if not is_post:
        if parsed.path == "/index.html":
            resp_headers = [("Location", "/"), ("Content-Length", "0"), *_SECURITY_HEADERS]
            return 301, resp_headers, b""

        origin = _public_origin(headers, bind_address, default_scheme=default_scheme)
        if parsed.path == "/":
            html_path = os.path.join(BASE_DIR, "index.html")
            with open(html_path, "r", encoding="utf-8") as fh:
                rendered = fh.read().replace("__PUBLIC_ORIGIN__", html.escape(origin, quote=True))
            return _make_response(
                200,
                "text/html; charset=utf-8",
                rendered.encode("utf-8"),
                headers,
                cache_control="no-cache",
                include_csp=True,
            )

        if parsed.path == "/robots.txt":
            robots = (
                "User-agent: *\n"
                "Allow: /\n"
                "Allow: /static/\n"
                "Allow: /llms.txt\n"
                "Disallow: /api/\n"
                f"Sitemap: {origin}/sitemap.xml\n"
            ).encode("utf-8")
            return _make_response(200, "text/plain; charset=utf-8", robots, headers, cache_control="public, max-age=3600")

        if parsed.path == "/llms.txt":
            max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            llms_body = _build_llms_txt(origin, max_mb).encode("utf-8")
            return _make_response(
                200,
                "text/markdown; charset=utf-8",
                llms_body,
                headers,
                cache_control="public, max-age=3600",
            )

        if parsed.path == "/sitemap.xml":
            esc_origin = html.escape(origin, quote=True)
            sitemap = (
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n"
                f"  <url><loc>{esc_origin}/</loc><changefreq>weekly</changefreq><priority>1.0</priority></url>\n"
                f"  <url><loc>{esc_origin}/privacy</loc><changefreq>monthly</changefreq><priority>0.4</priority></url>\n"
                f"  <url><loc>{esc_origin}/terms</loc><changefreq>monthly</changefreq><priority>0.4</priority></url>\n"
                "</urlset>\n"
            ).encode("utf-8")
            return _make_response(
                200,
                "application/xml; charset=utf-8",
                sitemap,
                headers,
                cache_control="public, max-age=3600",
            )

        if parsed.path.startswith("/static/"):
            rel_path = unquote(parsed.path[len("/static/"):]).lstrip("/")
            candidate = os.path.realpath(os.path.join(STATIC_DIR, rel_path))
            _, ext = os.path.splitext(candidate)
            ext_lower = ext.lower()
            mime_type = STATIC_MIME.get(ext_lower)
            if (
                mime_type
                and (candidate == STATIC_DIR or candidate.startswith(STATIC_DIR + os.sep))
                and os.path.isfile(candidate)
            ):
                with open(candidate, "rb") as fh:
                    content = fh.read()
                cache_val = "public, max-age=604800, immutable" if ext_lower in (".woff2", ".png") else "no-cache"
                return _make_response(200, mime_type, content, headers, cache_control=cache_val)
            return _json_response(404, {"error": "Static asset not found"}, headers)

        if parsed.path == "/favicon.svg":
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none">'
                '<defs><linearGradient id="g" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">'
                '<stop offset="0" stop-color="#27272a"/><stop offset="1" stop-color="#09090b"/></linearGradient></defs>'
                '<rect width="32" height="32" rx="9" fill="url(#g)"/>'
                '<rect x="0.5" y="0.5" width="31" height="31" rx="8.5" stroke="rgba(255,255,255,0.24)"/>'
                '<rect x="7" y="7" width="18" height="18" rx="4" stroke="#f5f5f7" stroke-width="1.6"/>'
                '<path d="M11 20l4-4 3 3 3-3" stroke="#f5f5f7" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
                '<circle cx="12" cy="12" r="1.5" fill="#64d2ff"/>'
                '</svg>'
            ).encode("utf-8")
            return _make_response(200, "image/svg+xml; charset=utf-8", svg, headers, cache_control="public, max-age=86400")

        if parsed.path in ("/privacy", "/terms"):
            is_privacy = parsed.path == "/privacy"
            title_text = "حریم خصوصی" if is_privacy else "شرایط استفاده"
            heading_text = "سیاست حریم خصوصی" if is_privacy else "شرایط استفاده از مهرکامپ"
            max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            body_text = (
                "تمام فایل‌های تصویری تنها به‌صورت موقت در حافظه (RAM) سرور پردازش می‌شوند، روی دیسک یا فضای ابری ذخیره نمی‌گردند و بلافاصله پس از ارسال خروجی پاک می‌شوند."
                if is_privacy
                else f"مهرکامپ (Mehr Comp) یک سرویس تحت وب برای تغییر فرمت و ابعاد تصاویر تا سقف {max_mb} مگابایت و ۱۶۳۸۴ پیکسل است. خروجی هر تصویر مستقیماً با بایت‌های پردازش‌شده در اختیار شما قرار می‌گیرد."
            )
            desc_text = (
                "سیاست حریم خصوصی مهرکامپ: پردازش موقت تصاویر در RAM بدون ذخیره‌سازی فایل‌ها."
                if is_privacy
                else "شرایط استفاده از سرویس آنلاین تغییر سایز و تبدیل فرمت تصویر مهرکامپ."
            )
            page = _render_glass_subpage(
                title_text=title_text,
                badge_text="مهرکامپ · پردازش موقت در RAM",
                heading_text=heading_text,
                body_text=body_text,
                description_text=desc_text,
                canonical_url=f"{origin}{parsed.path}",
                origin=origin,
                robots_content="index, follow",
            )
            return _make_response(200, "text/html; charset=utf-8", page, headers, include_csp=True)

        if parsed.path == "/api/health":
            max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            return _json_response(
                200,
                {
                    "ok": True,
                    "service": "MehrComp",
                    "singleImageOnly": True,
                    "formats": list(FORMAT_SPECS.keys()),
                    "resizeModes": sorted(VALID_RESIZE_MODES),
                    "fitModes": sorted(VALID_FIT_MODES),
                    "resamplers": list(RESAMPLE_MAP.keys()),
                    "limits": {
                        "maxUploadBytes": MAX_UPLOAD_BYTES,
                        "maxUploadMb": max_mb,
                        "maxDimension": MAX_DIMENSION,
                        "maxPixels": MAX_PIXELS,
                    },
                    "endpoints": {
                        "health": "/api/health",
                        "process": "/api/process",
                        "llms": "/llms.txt",
                    },
                },
                headers,
            )

        if not parsed.path.startswith("/api/") and "text/html" in headers.get("accept", ""):
            body = _render_glass_subpage(
                title_text="صفحه پیدا نشد",
                badge_text="خطای ۴۰۴",
                heading_text="۴۰۴ · صفحه پیدا نشد",
                body_text="مسیر درخواستی در مهرکامپ وجود ندارد.",
                description_text="صفحه درخواستی در مهرکامپ پیدا نشد.",
                origin=origin,
                robots_content="noindex, nofollow",
                centered=True,
            )
            return _make_response(404, "text/html; charset=utf-8", body, headers, include_csp=True)

        return _json_response(404, {"error": "Not found"}, headers)

    # POST routes (single-image processing only)
    if parsed.path != "/api/process":
        return _json_response(404, {"error": "Not found"}, headers)

    rl_err = _check_rate_limit(headers, peer_ip)
    if rl_err is not None:
        return rl_err

    if not PROCESS_SEMAPHORE.acquire(timeout=15):
        return _json_response(503, {"error": "Server busy; please retry."}, headers)

    try:
        try:
            body = read_body()
        except OverflowError as exc:
            return _json_response(413, {"error": str(exc)}, headers)
        except ValueError as exc:
            return _json_response(400, {"error": str(exc)}, headers)

        qs = parse_qs(parsed.query)
        first = lambda key, default=None: qs[key][0] if key in qs and qs[key] else default
        opts = {
            "format": first("format", "SAME"),
            "resizeMode": first("resizeMode", "keep"),
            "scalePct": first("scalePct", "100"),
            "width": first("width"),
            "height": first("height"),
            "fitMode": first("fitMode", "contain"),
            "noUpscale": first("noUpscale", "true").lower() != "false",
            "resample": first("resample", "lanczos"),
            "quality": first("quality", "100"),
        }
        raw_name = headers.get("x-filename", "image")
        try:
            out_bytes, mime, meta = process_image(body, opts=opts, filename=raw_name)
        except ValueError as exc:
            return _json_response(400, {"error": str(exc)}, headers)

        proc_headers: list[tuple[str, str]] = [
            ("Content-Type", mime),
            ("Content-Length", str(len(out_bytes))),
            ("X-Orig-Width", str(meta["origWidth"])),
            ("X-Orig-Height", str(meta["origHeight"])),
            ("X-Orig-Format", meta["origFormat"]),
            ("X-Width", str(meta["width"])),
            ("X-Height", str(meta["height"])),
            ("X-Format", meta["format"]),
            ("X-Lossless", "true" if meta["lossless"] else "false"),
            ("X-Passthrough", "true" if meta["passthrough"] else "false"),
            ("X-Quality", str(meta["quality"])),
            ("X-Resample", meta["resample"]),
            ("X-Filename", quote(meta["filename"])),
            *_SECURITY_HEADERS,
        ]
        return 200, proc_headers, out_bytes
    finally:
        PROCESS_SEMAPHORE.release()


def application(environ: dict, start_response: Callable) -> list[bytes]:
    """PEP 3333 WSGI entrypoint for LiteSpeed / Passenger / Gunicorn deployments."""
    headers: dict[str, str] = {}
    for key, val in environ.items():
        if key.startswith("HTTP_") and isinstance(val, str):
            headers[key[5:].replace("_", "-").lower()] = val
    if isinstance(environ.get("CONTENT_TYPE"), str):
        headers["content-type"] = environ["CONTENT_TYPE"]
    if isinstance(environ.get("CONTENT_LENGTH"), str):
        headers["content-length"] = environ["CONTENT_LENGTH"]
    if "host" not in headers:
        srv_name = environ.get("SERVER_NAME", "")
        srv_port = environ.get("SERVER_PORT", "")
        if srv_name:
            headers["host"] = f"{srv_name}:{srv_port}" if srv_port and srv_port not in ("80", "443") else srv_name

    def _read_wsgi_body() -> bytes:
        raw_len = headers.get("content-length", "0").strip()
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length <= 0:
            raise ValueError("Empty request body.")
        if length > MAX_UPLOAD_BYTES:
            raise OverflowError(f"Payload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
        stream = environ.get("wsgi.input")
        if stream is None:
            raise ValueError("Missing request body stream.")
        data = stream.read(length)
        if len(data) != length:
            raise ValueError("Incomplete request body.")
        return data

    method = (environ.get("REQUEST_METHOD") or "GET").upper()
    path_info = environ.get("PATH_INFO") or "/"
    query_str = environ.get("QUERY_STRING") or ""
    path_with_query = f"{path_info}?{query_str}" if query_str else path_info
    status, resp_headers, body = handle_http_request(
        method,
        path_with_query,
        headers,
        _read_wsgi_body,
        bind_address=None,
        peer_ip=str(environ.get("REMOTE_ADDR") or "127.0.0.1"),
        default_scheme=str(environ.get("wsgi.url_scheme") or "http").lower(),
    )
    status_line = _HTTP_STATUS_TEXT.get(status, f"{status} OK")
    start_response(status_line, resp_headers)
    if method == "HEAD":
        return [b""]
    return [body]


class ImageStudioHandler(BaseHTTPRequestHandler):
    server_version = "MehrComp"
    sys_version = ""
    timeout = 15

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean unless explicitly printed at startup.

    def _dispatch(self, method: str) -> None:
        req_headers = {k.lower(): v for k, v in self.headers.items()}

        def _read_socket_body() -> bytes:
            try:
                length = int(req_headers.get("content-length", "0"))
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if length <= 0:
                raise ValueError("Empty request body.")
            if length > MAX_UPLOAD_BYTES:
                raise OverflowError(f"Payload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("Incomplete request body.")
            return data

        status, resp_headers, body = handle_http_request(
            method,
            self.path,
            req_headers,
            _read_socket_body,
            bind_address=self.server.server_address,
            peer_ip=self.client_address[0],
            default_scheme="http",
        )
        self.send_response(status)
        for name, value in resp_headers:
            self.send_header(name, value)
        self.end_headers()
        if method != "HEAD" and body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_HEAD(self) -> None:
        self._dispatch("HEAD")

    def do_POST(self) -> None:
        self._dispatch("POST")


def _find_open_port(preferred: int = 8765) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                if port != 0:
                    return port
                sock.bind(("127.0.0.1", 0))
                return sock.getsockname()[1]
    return 0


def main() -> None:
    port = int(os.environ.get("PORT", _find_open_port(8765)))
    host = os.environ.get("HOST", "0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
    no_browser = "--no-browser" in sys.argv or host != "127.0.0.1"
    server = LocalThreadingHTTPServer((host, port), ImageStudioHandler)
    url = f"http://{host}:{server.server_address[1]}"
    print(f"Mehr Comp running at {url}")
    if not no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
