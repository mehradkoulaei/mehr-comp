#!/usr/bin/env python3
"""Tests for Mehr Comp (مهرکامپ) image processing and HTTP endpoints."""

import io
import os
import threading
import unittest
from urllib.parse import unquote
import urllib.error
import urllib.request

from PIL import Image, ImageChops

import app


def _make_sample_bytes(mode: str = "RGB", size: tuple[int, int] = (120, 80), fmt: str = "PNG") -> bytes:
    im = Image.new(mode, size)
    px = im.load()
    for y in range(size[1]):
        for x in range(size[0]):
            if mode == "RGBA":
                px[x, y] = (x * 2 % 256, y * 3 % 256, (x + y) % 256, 200)
            else:
                px[x, y] = (x * 2 % 256, y * 3 % 256, (x + y) % 256)
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


class TestProcessImage(unittest.TestCase):
    def test_exact_passthrough_when_same_format_and_dimensions(self):
        raw = _make_sample_bytes("RGB", (64, 48), "PNG")
        out, mime, meta = app.process_image(raw, {"format": "SAME", "resizeMode": "keep"}, "sample.png")
        self.assertEqual(mime, "image/png")
        self.assertTrue(meta["passthrough"])
        self.assertTrue(meta["lossless"])
        self.assertEqual(out, raw)

    def test_lossless_format_conversion_preserves_exact_pixels(self):
        rgba_raw = _make_sample_bytes("RGBA", (60, 40), "PNG")
        rgba_src = Image.open(io.BytesIO(rgba_raw))

        for target in ("WEBP", "TIFF"):
            out, _, meta = app.process_image(rgba_raw, {"format": target, "resizeMode": "keep"}, "photo.png")
            self.assertTrue(meta["lossless"])
            self.assertFalse(meta["passthrough"])
            out_im = Image.open(io.BytesIO(out))
            self.assertEqual(out_im.size, rgba_src.size)
            diff = ImageChops.difference(rgba_src.convert("RGBA"), out_im.convert("RGBA"))
            self.assertIsNone(diff.getbbox(), f"Pixel mismatch on lossless RGBA conversion to {target}")

        rgb_raw = _make_sample_bytes("RGB", (60, 40), "PNG")
        rgb_src = Image.open(io.BytesIO(rgb_raw))
        out_bmp, _, meta_bmp = app.process_image(rgb_raw, {"format": "BMP", "resizeMode": "keep"}, "photo.png")
        self.assertTrue(meta_bmp["lossless"])
        out_bmp_im = Image.open(io.BytesIO(out_bmp))
        self.assertIsNone(ImageChops.difference(rgb_src, out_bmp_im.convert("RGB")).getbbox())

    def test_rgba_to_jpeg_flattens_alpha_with_max_quality(self):
        raw = _make_sample_bytes("RGBA", (50, 30), "PNG")
        out, mime, meta = app.process_image(raw, {"format": "JPEG", "resizeMode": "keep"}, "alpha.png")
        self.assertEqual(mime, "image/jpeg")
        self.assertFalse(meta["lossless"])
        self.assertEqual(meta["filename"], "alpha.jpg")
        out_im = Image.open(io.BytesIO(out))
        self.assertEqual(out_im.mode, "RGB")
        self.assertEqual(out_im.size, (50, 30))

    def test_scale_and_no_upscale_guard(self):
        raw = _make_sample_bytes("RGB", (100, 50), "PNG")
        out, _, meta = app.process_image(raw, {"format": "PNG", "resizeMode": "scale", "scalePct": 50}, "pic.png")
        self.assertEqual((meta["width"], meta["height"]), (50, 25))
        self.assertEqual(Image.open(io.BytesIO(out)).size, (50, 25))

        # With noUpscale=True, 200% must stay at original 100x50
        out2, _, meta2 = app.process_image(
            raw, {"format": "PNG", "resizeMode": "scale", "scalePct": 200, "noUpscale": True}, "pic.png"
        )
        self.assertTrue(meta2["passthrough"])
        self.assertEqual((meta2["width"], meta2["height"]), (100, 50))
        self.assertEqual(out2, raw)

    def test_dimensions_contain_cover_exact(self):
        raw = _make_sample_bytes("RGB", (200, 100), "PNG")

        _, _, m_contain = app.process_image(
            raw, {"format": "PNG", "resizeMode": "dimensions", "width": 100, "height": 100, "fitMode": "contain"}, "a.png"
        )
        self.assertEqual((m_contain["width"], m_contain["height"]), (100, 50))

        _, _, m_cover = app.process_image(
            raw, {"format": "PNG", "resizeMode": "dimensions", "width": 80, "height": 80, "fitMode": "cover"}, "a.png"
        )
        self.assertEqual((m_cover["width"], m_cover["height"]), (80, 80))

        _, _, m_exact = app.process_image(
            raw, {"format": "PNG", "resizeMode": "dimensions", "width": 120, "height": 90, "fitMode": "exact"}, "a.png"
        )
        self.assertEqual((m_exact["width"], m_exact["height"]), (120, 90))

    def test_real_workspace_jpeg_icc_and_resize(self):
        sample_path = os.path.join(os.path.dirname(__file__), "Gemini_Generated_Image_mnj1vymnj1vymnj1.jpeg")
        if not os.path.exists(sample_path):
            self.skipTest("Workspace sample image not present")
        with open(sample_path, "rb") as fh:
            raw = fh.read()
        out, mime, meta = app.process_image(
            raw, {"format": "WEBP", "resizeMode": "scale", "scalePct": 25}, os.path.basename(sample_path)
        )
        self.assertEqual(mime, "image/webp")
        self.assertTrue(meta["lossless"])
        self.assertEqual((meta["width"], meta["height"]), (448, 600))
        self.assertGreater(len(out), 0)

    def test_rejects_invalid_inputs_and_sanitizes_filenames(self):
        with self.assertRaises(ValueError):
            app.process_image(b"not an image", {"format": "PNG"})
        with self.assertRaises(ValueError):
            app.process_image(_make_sample_bytes(), {"format": "PNG", "resizeMode": "scale", "scalePct": 0})
        self.assertEqual(app.safe_filename("../../evil:name?.jpeg", ".png"), "evil_name_.png")

    def test_http_single_image_process_and_static_routes(self):
        server = app.LocalThreadingHTTPServer(("127.0.0.1", 0), app.ImageStudioHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            raw = _make_sample_bytes("RGB", (40, 20), "PNG")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/process?format=WEBP&resizeMode=scale&scalePct=50",
                data=raw,
                headers={"X-Filename": "my%20photo.png"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers["X-Width"], "20")
                self.assertEqual(resp.headers["X-Height"], "10")
                self.assertEqual(unquote(resp.headers["X-Filename"]), "my photo.webp")
                self.assertGreater(len(resp.read()), 0)

            # Removed /api/zip route returns 404
            req_zip = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/zip",
                data=raw,
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_zip:
                urllib.request.urlopen(req_zip)
            self.assertEqual(ctx_zip.exception.code, 404)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/client/app.js") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("application/javascript", resp.headers["Content-Type"])

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/static/../app.py")
            self.assertEqual(ctx.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()

    def test_palette_png_smooth_resize_and_webp_exact_alpha(self):
        pal_im = Image.new("P", (40, 40))
        pal_im.putpalette([0, 0, 0, 255, 255, 255] + [0] * 762)
        for y in range(10, 30):
            for x in range(10, 30):
                pal_im.putpixel((x, y), 1)
        pal_im.info["transparency"] = 0
        p_buf = io.BytesIO()
        pal_im.save(p_buf, "PNG")

        out_smooth, _, _ = app.process_image(
            p_buf.getvalue(), {"format": "PNG", "resizeMode": "scale", "scalePct": 50, "resample": "lanczos"}, "pal.png"
        )
        smooth_im = Image.open(io.BytesIO(out_smooth))
        self.assertEqual(smooth_im.mode, "RGBA")

        out_near, _, _ = app.process_image(
            p_buf.getvalue(), {"format": "PNG", "resizeMode": "scale", "scalePct": 50, "resample": "nearest"}, "pal.png"
        )
        self.assertEqual(Image.open(io.BytesIO(out_near)).mode, "P")

        # WebP exact=True keeps RGB values even under 0-alpha pixels
        rgba_im = Image.new("RGBA", (16, 16), (120, 45, 200, 0))
        rgba_im.putpixel((4, 4), (10, 20, 30, 180))
        r_buf = io.BytesIO()
        rgba_im.save(r_buf, "PNG")
        out_webp, _, meta_webp = app.process_image(r_buf.getvalue(), {"format": "WEBP"}, "exact.png")
        self.assertTrue(meta_webp["lossless"])
        self.assertIsNone(ImageChops.difference(rgba_im, Image.open(io.BytesIO(out_webp)).convert("RGBA")).getbbox())

    def test_jpeg_quality_and_invalid_resample(self):
        raw = _make_sample_bytes("RGB", (60, 40), "JPEG")
        _, _, meta_q80 = app.process_image(raw, {"format": "JPEG", "quality": 80}, "photo.jpg")
        self.assertFalse(meta_q80["passthrough"])
        self.assertEqual(meta_q80["quality"], 80)

        with self.assertRaises(ValueError):
            app.process_image(raw, {"format": "PNG", "resample": "bogus"}, "photo.jpg")

    def test_quality_slider_across_all_formats(self):
        raw_rgba = _make_sample_bytes("RGBA", (80, 60), "PNG")
        raw_rgb = _make_sample_bytes("RGB", (80, 60), "PNG")
        for fmt in ("SAME", "PNG", "WEBP", "TIFF", "BMP", "JPEG"):
            for payload in (raw_rgba, raw_rgb):
                out_bytes, _, meta = app.process_image(payload, {"format": fmt, "quality": 60}, "pic.png")
                self.assertFalse(meta["passthrough"])
                self.assertFalse(meta["lossless"])
                self.assertEqual(meta["quality"], 60)
                self.assertGreater(len(out_bytes), 0)
                self.assertEqual(Image.open(io.BytesIO(out_bytes)).size, (80, 60))

    def test_security_host_origin_fetch_site_and_headers(self):
        server = app.LocalThreadingHTTPServer(("127.0.0.1", 0), app.ImageStudioHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # Spoofed Host header (DNS rebinding) rejected on GET & POST
            req_bad_host = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/health",
                headers={"Host": f"evil.com:{port}"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_host:
                urllib.request.urlopen(req_bad_host)
            self.assertEqual(ctx_host.exception.code, 403)

            raw = _make_sample_bytes("RGB", (20, 20), "PNG")
            # Cross-origin Origin rejected on POST
            req_bad_origin = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/process?format=PNG",
                data=raw,
                headers={"Origin": "https://evil.com"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_origin:
                urllib.request.urlopen(req_bad_origin)
            self.assertEqual(ctx_origin.exception.code, 403)

            # Cross-site Sec-Fetch-Site rejected on POST
            req_bad_fetch = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/process?format=PNG",
                data=raw,
                headers={"Sec-Fetch-Site": "cross-site"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_fetch:
                urllib.request.urlopen(req_bad_fetch)
            self.assertEqual(ctx_fetch.exception.code, 403)

            # Same-origin POST succeeds
            req_ok = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/process?format=WEBP",
                data=raw,
                headers={
                    "Origin": f"http://127.0.0.1:{port}",
                    "Sec-Fetch-Site": "same-origin",
                },
                method="POST",
            )
            with urllib.request.urlopen(req_ok) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(resp.headers["X-Frame-Options"], "DENY")
                self.assertEqual(resp.headers["Cross-Origin-Resource-Policy"], "same-origin")

            # HTML responses carry self-hosted CSP & security headers
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as html_resp:
                self.assertEqual(html_resp.status, 200)
                csp = html_resp.headers["Content-Security-Policy"]
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertIn("font-src 'self'", csp)
                self.assertNotIn("fonts.googleapis.com", csp)
                self.assertEqual(html_resp.headers["Referrer-Policy"], "no-referrer")
                self.assertEqual(html_resp.headers["Server"], "MehrComp")

            # Self-hosted font CSS & WOFF2 served locally
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/fonts.css") as fcss_resp:
                self.assertEqual(fcss_resp.status, 200)
                fcss_text = fcss_resp.read().decode("utf-8")
                self.assertIn("/static/fonts/", fcss_text)

            # Public ALLOWED_HOSTS + HTTPS Origin behind proxy + Rate limit check
            old_allowed = os.environ.get("ALLOWED_HOSTS")
            old_rate = os.environ.get("RATE_LIMIT_PER_MIN")
            os.environ["ALLOWED_HOSTS"] = "img.example.com"
            os.environ["RATE_LIMIT_PER_MIN"] = "1"
            app._RATE_BUCKETS.clear()
            try:
                req_pub = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/process?format=PNG",
                    data=raw,
                    headers={
                        "Host": "img.example.com",
                        "Origin": "https://img.example.com",
                        "Sec-Fetch-Site": "same-origin",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req_pub) as pub_resp:
                    self.assertEqual(pub_resp.status, 200)

                # Second POST in same minute triggers 429 Too Many Requests
                with self.assertRaises(urllib.error.HTTPError) as ctx_rl:
                    urllib.request.urlopen(req_pub)
                self.assertEqual(ctx_rl.exception.code, 429)
            finally:
                app._RATE_BUCKETS.clear()
                if old_allowed is None:
                    os.environ.pop("ALLOWED_HOSTS", None)
                else:
                    os.environ["ALLOWED_HOSTS"] = old_allowed
                if old_rate is None:
                    os.environ.pop("RATE_LIMIT_PER_MIN", None)
                else:
                    os.environ["RATE_LIMIT_PER_MIN"] = old_rate
        finally:
            server.shutdown()
            server.server_close()

    def test_lazy_decode_corrupt_image_and_unusual_mode(self):
        # Truncated PNG passes header open, fails on lazy pixel decode -> clean ValueError
        valid_png = _make_sample_bytes("RGB", (64, 64), "PNG")
        truncated_png = valid_png[:60]
        with self.assertRaises(ValueError):
            app.process_image(truncated_png, {"format": "WEBP", "resizeMode": "scale", "scalePct": 50}, "bad.png")

        # 16-bit grayscale mode ("I;16") converts cleanly to WEBP
        i16_im = Image.new("I;16", (24, 24))
        i16_buf = io.BytesIO()
        i16_im.save(i16_buf, format="PNG")
        out_webp, mime, meta = app.process_image(i16_buf.getvalue(), {"format": "WEBP"}, "depth16.png")
        self.assertEqual(mime, "image/webp")
        self.assertEqual((meta["width"], meta["height"]), (24, 24))
        self.assertGreater(len(out_webp), 0)

    def test_wsgi_application_endpoint_and_security(self):
        import gzip
        import passenger_wsgi

        self.assertIs(passenger_wsgi.application, app.application)

        def call_wsgi(method: str, path: str, query: str = "", headers: dict[str, str] | None = None, body: bytes = b""):
            captured = {}

            def start_response(status_line, resp_headers):
                captured["status"] = status_line
                captured["headers"] = {k.lower(): v for k, v in resp_headers}

            environ = {
                "REQUEST_METHOD": method,
                "PATH_INFO": path,
                "QUERY_STRING": query,
                "SERVER_NAME": "mehrcomp.ir",
                "SERVER_PORT": "443",
                "wsgi.url_scheme": "https",
                "REMOTE_ADDR": "203.0.113.9",
                "wsgi.input": io.BytesIO(body),
            }
            if body:
                environ["CONTENT_LENGTH"] = str(len(body))
            for k, v in (headers or {}).items():
                environ[f"HTTP_{k.upper().replace('-', '_')}"] = v
            chunks = b"".join(app.application(environ, start_response))
            return captured["status"], captured["headers"], chunks

        old_allowed = os.environ.get("ALLOWED_HOSTS")
        os.environ["ALLOWED_HOSTS"] = "mehrcomp.ir"
        try:
            # Spoofed Host rejected
            st_bad, _, _ = call_wsgi("GET", "/", headers={"Host": "evil.com"})
            self.assertTrue(st_bad.startswith("403"))

            # Valid HTTPS GET / with gzip & canonical origin
            st_ok, h_ok, b_ok = call_wsgi("GET", "/", headers={"Host": "mehrcomp.ir", "Accept-Encoding": "gzip"})
            self.assertTrue(st_ok.startswith("200"))
            self.assertEqual(h_ok.get("content-encoding"), "gzip")
            self.assertIn("frame-ancestors 'none'", h_ok.get("content-security-policy", ""))
            html_out = gzip.decompress(b_ok).decode("utf-8")
            self.assertIn('<link rel="canonical" href="https://mehrcomp.ir/">', html_out)

            # POST /api/process works over WSGI
            raw = _make_sample_bytes("RGB", (32, 16), "PNG")
            st_p, h_p, b_p = call_wsgi(
                "POST",
                "/api/process",
                "format=WEBP&resizeMode=scale&scalePct=50",
                headers={"Host": "mehrcomp.ir", "Origin": "https://mehrcomp.ir", "X-Filename": "shot.png"},
                body=raw,
            )
            self.assertTrue(st_p.startswith("200"))
            self.assertEqual(h_p.get("content-type"), "image/webp")
            self.assertEqual(h_p.get("x-width"), "16")
            self.assertEqual(h_p.get("x-height"), "8")
            self.assertGreater(len(b_p), 0)

            # POST /api/zip is gone (404)
            st_z, _, _ = call_wsgi(
                "POST",
                "/api/zip",
                headers={"Host": "mehrcomp.ir", "Origin": "https://mehrcomp.ir"},
                body=raw,
            )
            self.assertTrue(st_z.startswith("404"))
        finally:
            if old_allowed is None:
                os.environ.pop("ALLOWED_HOSTS", None)
            else:
                os.environ["ALLOWED_HOSTS"] = old_allowed

    def test_seo_crawlability_metadata_schemas_and_gzip(self):
        import gzip
        import http.client
        import json
        import re

        server = app.LocalThreadingHTTPServer(("127.0.0.1", 0), app.ImageStudioHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{port}"
        try:
            # 1. /index.html -> 301 canonical redirect to /
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/index.html")
            res_redir = conn.getresponse()
            res_redir.read()
            self.assertEqual(res_redir.status, 301)
            self.assertEqual(res_redir.getheader("Location"), "/")
            conn.close()

            # 2. /robots.txt -> 200 text/plain with Sitemap & rules
            with urllib.request.urlopen(f"{origin}/robots.txt") as res:
                self.assertEqual(res.status, 200)
                robots_txt = res.read().decode("utf-8")
            self.assertIn("Allow: /static/", robots_txt)
            self.assertIn("Disallow: /api/", robots_txt)
            self.assertIn(f"Sitemap: {origin}/sitemap.xml", robots_txt)

            # 3. /sitemap.xml -> 200 application/xml listing /, /privacy, /terms
            with urllib.request.urlopen(f"{origin}/sitemap.xml") as res:
                self.assertEqual(res.status, 200)
                self.assertIn("xml", res.headers.get("Content-Type", ""))
                sitemap_xml = res.read().decode("utf-8")
            self.assertIn(f"<loc>{origin}/</loc>", sitemap_xml)
            self.assertIn(f"<loc>{origin}/privacy</loc>", sitemap_xml)
            self.assertIn(f"<loc>{origin}/terms</loc>", sitemap_xml)

            # 4. GET / with gzip -> Content-Encoding: gzip, Vary: Accept-Encoding, canonical, OG, preload, schemas
            req_root = urllib.request.Request(origin + "/", headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req_root) as res:
                self.assertEqual(res.status, 200)
                self.assertEqual(res.headers.get("Content-Encoding"), "gzip")
                self.assertIn("Accept-Encoding", res.headers.get("Vary", ""))
                html_body = gzip.decompress(res.read()).decode("utf-8")
            self.assertNotIn("__PUBLIC_ORIGIN__", html_body)
            self.assertIn(f'<link rel="canonical" href="{origin}/">', html_body)
            self.assertIn(f'content="{origin}/static/og-image.png"', html_body)
            self.assertIn('as="font" type="font/woff2"', html_body)

            ld_blocks = re.findall(
                r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
                html_body,
                flags=re.DOTALL,
            )
            self.assertGreaterEqual(len(ld_blocks), 2)
            parsed_ld = [json.loads(block) for block in ld_blocks]
            types = {item.get("@type"): item for item in parsed_ld}
            self.assertIn("WebApplication", types)
            self.assertIn("FAQPage", types)
            self.assertEqual(len(types["FAQPage"]["mainEntity"]), 6)

            # 5. /static/og-image.png -> 200 image/png 1200x630
            with urllib.request.urlopen(f"{origin}/static/og-image.png") as res:
                self.assertEqual(res.status, 200)
                self.assertEqual(res.headers.get("Content-Type"), "image/png")
                og_bytes = res.read()
            with Image.open(io.BytesIO(og_bytes)) as og_im:
                self.assertEqual(og_im.size, (1200, 630))

            # 6. HTML 404 -> noindex, nofollow
            req_404 = urllib.request.Request(f"{origin}/missing-page", headers={"Accept": "text/html"})
            with self.assertRaises(urllib.error.HTTPError) as ctx_404:
                urllib.request.urlopen(req_404)
            self.assertEqual(ctx_404.exception.code, 404)
            err_html = ctx_404.exception.read().decode("utf-8")
            self.assertIn('<meta name="robots" content="noindex, nofollow">', err_html)

            # 7. /static/fonts.css -> variable weight ranges & compact block count
            with urllib.request.urlopen(f"{origin}/static/fonts.css") as res:
                self.assertEqual(res.status, 200)
                fonts_css = res.read().decode("utf-8")
            self.assertIn("font-weight: 400 600;", fonts_css)
            self.assertLessEqual(fonts_css.count("@font-face"), 7)

            # 8. AI & LLM discoverability (/llms.txt + enriched /api/health + alternate link)
            self.assertIn(f'<link rel="alternate" type="text/markdown"', html_body)
            self.assertIn(f'href="{origin}/llms.txt"', html_body)

            req_llms = urllib.request.Request(f"{origin}/llms.txt", headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req_llms) as res:
                self.assertEqual(res.status, 200)
                self.assertIn("text/markdown", res.headers.get("Content-Type", ""))
                self.assertEqual(res.headers.get("Content-Encoding"), "gzip")
                llms_md = gzip.decompress(res.read()).decode("utf-8")
            self.assertIn("POST ", llms_md)
            self.assertIn("/api/process", llms_md)
            self.assertIn("window.mehrComp", llms_md)

            with urllib.request.urlopen(f"{origin}/api/health") as res:
                self.assertEqual(res.status, 200)
                health = json.loads(res.read().decode("utf-8"))
            self.assertTrue(health["ok"])
            self.assertEqual(health["service"], "MehrComp")
            self.assertTrue(health["singleImageOnly"])
            self.assertEqual(health["endpoints"]["llms"], "/llms.txt")
            self.assertEqual(health["limits"]["maxDimension"], app.MAX_DIMENSION)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
