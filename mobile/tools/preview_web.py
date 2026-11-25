"""Portal local contra Render. Solo loopback; sin claves ni cambios de CORS."""
from __future__ import annotations

import argparse
import json
import mimetypes
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi

WEB = Path(__file__).resolve().parents[1] / "build" / "web"
UPSTREAM = "https://club-ayuwn.onrender.com"
MAX_BODY = 64 * 1024
MAX_RESPONSE = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PreviewHandler(BaseHTTPRequestHandler):
    server_version = "ClubLocalPreview"

    def log_message(self, format, *args):
        pass  # No registrar URL, cabeceras, credenciales ni datos personales.

    def _reply(self, status, body, content_type="application/json; charset=utf-8"):
        self.send_response(status)
        headers = {"Content-Type": content_type, "Content-Length": str(len(body)),
                   "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # El navegador puede cancelar al salir de una pantalla.

    def _error(self, status):
        self._reply(status, json.dumps({"detail": "Solicitud no disponible."}).encode())

    def _dispatch(self):
        port = self.server.server_port
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if f"http://{self.headers.get('Host', '')}" not in origins:
            return self._error(403)
        origin = self.headers.get("Origin")
        if (origin and origin not in origins) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self._error(403)
        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc or parsed.fragment or self.path.startswith("//"):
            return self._error(400)
        if parsed.path.startswith("/api/") or parsed.path == "/healthz/":
            return self._proxy()
        if self.command not in {"GET", "HEAD"}:
            return self._error(405)
        path = (WEB / (unquote(parsed.path).lstrip("/") or "index.html")).resolve()
        if not path.is_relative_to(WEB.resolve()) or not path.is_file():
            return self._error(404)
        content_type = {".js": "application/javascript", ".wasm": "application/wasm", ".svg": "image/svg+xml"}.get(path.suffix)
        self._reply(200, path.read_bytes(), content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream")

    def _proxy(self):
        if self.headers.get("Transfer-Encoding"):
            return self._error(400)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._error(400)
        if not 0 <= length <= MAX_BODY:
            return self._error(413)
        headers = {key: self.headers[key] for key in ("Authorization", "Content-Type", "Accept") if key in self.headers}
        request = Request(UPSTREAM + self.path, data=self.rfile.read(length) if length else None, headers=headers, method=self.command)
        opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
        try:
            try:
                response = opener.open(request, timeout=45)
            except HTTPError as error:
                response = error
            with response:
                body = response.read(MAX_RESPONSE + 1)
                if len(body) > MAX_RESPONSE or 300 <= response.code < 400:
                    return self._error(502)
                self._reply(response.code, body, response.headers.get("Content-Type", "application/json"))
        except (URLError, TimeoutError, OSError):
            self._error(502)

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = _dispatch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not (WEB / "main.dart.js").is_file():
        parser.error("Primero compila Flutter Web siguiendo mobile/WEB_DEMO.md.")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler)
    print(f"Club Ayuwn: http://127.0.0.1:{server.server_port}", flush=True)
    print("Conecta con Render y Neon. Usa cuentas de demostracion. Ctrl+C para detener.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
