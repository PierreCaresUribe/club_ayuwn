"""Controles del servidor de prueba; sin conexión ni cambios en Render."""
import http.client
import io
import shutil
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import preview_web as preview


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).resolve().parents[1] / "build" / ("preview-tests-" + uuid.uuid4().hex)
        self.web = self.temp / "web"
        self.web.mkdir(parents=True)
        (self.web / "index.html").write_text("Portal", encoding="utf-8")
        (self.temp / "secret.txt").write_text("private", encoding="utf-8")
        self.root_patch = patch.object(preview, "WEB", self.web)
        self.root_patch.start()
        self.server = preview.ThreadingHTTPServer(("127.0.0.1", 0), preview.PreviewHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.root_patch.stop()
        assert self.temp.resolve().parent == (Path(__file__).resolve().parents[1] / "build").resolve()
        shutil.rmtree(self.temp)

    def call(self, path="/", method="GET", headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_static_response_disables_cache(self):
        status, headers, body = self.call()
        self.assertEqual((status, body), (200, b"Portal"))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_rejects_foreign_host_origin_and_absolute_target(self):
        with patch.object(preview, "build_opener") as opener:
            for headers in ({"Host": "attacker.invalid"}, {"Origin": "https://attacker.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
                self.assertEqual(self.call("/api/auth/login/", headers=headers)[0], 403)
            self.assertEqual(self.call("https://attacker.invalid/api/", headers={"Host": f"127.0.0.1:{self.server.server_port}"})[0], 400)
            opener.assert_not_called()

    def test_encoded_traversal_cannot_read_outside_web(self):
        for path in ("/../secret.txt", "/..%2fsecret.txt", "/..%5csecret.txt"):
            self.assertEqual(self.call(path)[0], 404)

    def test_forwards_only_fixed_api_and_allowed_headers(self):
        response = io.BytesIO(b'{"count":9}')
        response.code = 200
        response.headers = {"Content-Type": "application/json", "Set-Cookie": "never-forward"}
        with patch.object(preview, "build_opener") as factory:
            factory.return_value.open.return_value = response
            status, headers, body = self.call("/api/alumnas/", headers={"Authorization": "Bearer test-only", "Cookie": "never-forward", "X-Forwarded-For": "spoofed"})
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, preview.UPSTREAM + "/api/alumnas/")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-only")
            self.assertIsNone(request.get_header("Cookie"))
            self.assertIsNone(request.get_header("X-forwarded-for"))
            self.assertNotIn("Set-Cookie", headers)
            self.assertEqual((status, body), (200, b'{"count":9}'))

    def test_redirect_is_never_followed_or_returned_to_browser(self):
        with patch.object(preview, "build_opener") as factory:
            factory.return_value.open.side_effect = HTTPError(preview.UPSTREAM, 302, "redirect", {"Location": "https://attacker.invalid"}, io.BytesIO(b""))
            status, headers, _ = self.call("/api/alumnas/")
            self.assertEqual(status, 502)
            self.assertNotIn("Location", headers)
        self.assertIsNone(preview.NoRedirect().redirect_request(None, None, 302, "", {}, "https://attacker.invalid"))

    def test_rejects_large_body_and_mutation_of_static_assets(self):
        with patch.object(preview, "build_opener") as opener:
            self.assertEqual(self.call("/api/auth/login/", method="POST", body=b"x" * (preview.MAX_BODY + 1))[0], 413)
            self.assertEqual(self.call("/index.html", method="POST")[0], 405)
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
