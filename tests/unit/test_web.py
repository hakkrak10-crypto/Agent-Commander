"""Lecture web securisee : adresses internes refusees, redirections revalidees, permission.

Porter de la v0.6.1 (tests/unit/test_web.py). Les protections SSRF sont la partie
qui compte : chaque test qui les touche est repris tel quel, sans affaiblir une regle
pour le faire passer.
"""
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.errors import FetchError, PermissionDenied, StopActive
from ai_commander.integrations.web import ACTION_WEB, WebGateway
from ai_commander.memory.project_store import ProjectStore
from tests.helpers import html, serve


class WebSafetyTests(unittest.TestCase):
    def test_private_and_reserved_addresses_are_refused(self):
        gw = WebGateway()
        for url in ("http://127.0.0.1/", "http://10.0.0.5/x", "http://169.254.169.254/latest/meta-data/",
                    "http://[::1]/", "http://192.168.1.1/", "http://0.0.0.0/", "http://172.16.0.9/",
                    "http://100.64.0.1/", "http://2130706433/"):
            with self.assertRaises(FetchError, msg=url):
                gw.check_url(url)

    def test_a_public_address_literal_passes_the_check_without_network(self):
        self.assertEqual(WebGateway().check_url("https://93.184.216.34/page"), "93.184.216.34")

    def test_scheme_credentials_and_empty_host_are_refused(self):
        gw = WebGateway(allow_private=True)
        for url in ("file:///etc/passwd", "ftp://x/y", "javascript:alert(1)", "http://user:pw@127.0.0.1/", "http:///x", "//x/y"):
            with self.assertRaises(FetchError, msg=url):
                gw.check_url(url)

    def test_domain_lists(self):
        gw = WebGateway(allow_private=True, allow_domains=["127.0.0.1"])
        self.assertEqual(gw.check_url("http://127.0.0.1/"), "127.0.0.1")
        with self.assertRaises(FetchError):
            gw.check_url("http://10.0.0.1/")                        # hors liste autorisee
        deny = WebGateway(allow_private=True, deny_domains=["127.0.0.1"])
        with self.assertRaises(FetchError):
            deny.check_url("http://127.0.0.1/")
        self.assertTrue(WebGateway._matches("a.example.org", ["example.org"]))
        self.assertFalse(WebGateway._matches("badexample.org", ["example.org"]))


class WebFetchTests(unittest.TestCase):
    def setUp(self):
        self.big = b"x" * 3_000_000
        routes = {
            "/ok": html("<html><body><p>Bonjour</p></body></html>"),
            "/redir": (302, {"Location": "/ok"}, b""),
            "/loop": (302, {"Location": "/loop"}, b""),
            "/to-denied": None,
            "/bin": (200, {"Content-Type": "application/octet-stream"}, b"\x00\x01"),
            "/big": (200, {"Content-Type": "text/plain"}, self.big),
            "/err": (500, {"Content-Type": "text/plain"}, b"boom"),
            "/pdf": (200, {"Content-Type": "application/pdf"}, b"%PDF-1.4 ..."),
        }
        self.base, self.stop, self.counter = serve({k: v for k, v in routes.items() if v is not None})
        port = self.base.rsplit(":", 1)[1]
        self.stop()
        routes["/to-denied"] = (302, {"Location": f"http://localhost:{port}/ok"}, b"")
        self.base, self.stop, self.counter = serve({k: v for k, v in routes.items()})

    def tearDown(self):
        self.stop()

    def gw(self, **kw):
        return WebGateway(allow_private=True, **kw)

    def test_fetch_ok_and_redirect_followed(self):
        r = self.gw().fetch(self.base + "/redir")
        self.assertEqual((r.status, r.content_type, r.url), (200, "text/html", self.base + "/ok"))
        self.assertIn(b"Bonjour", r.body)

    def test_redirect_loop_and_too_many_redirects(self):
        with self.assertRaises(FetchError) as ctx:
            self.gw(max_redirects=3).fetch(self.base + "/loop")
        self.assertIn("redirections", str(ctx.exception))

    def test_every_redirect_hop_is_revalidated(self):
        with self.assertRaises(FetchError) as ctx:
            self.gw(deny_domains=["localhost"]).fetch(self.base + "/to-denied")
        self.assertIn("interdit", str(ctx.exception))

    def test_oversized_content_and_wrong_types_are_refused(self):
        with self.assertRaises(FetchError):
            self.gw(max_bytes=1_000_000).fetch(self.base + "/big")
        with self.assertRaises(FetchError):
            self.gw().fetch(self.base + "/bin")

    def test_http_errors_and_unreachable_hosts(self):
        for path in ("/err", "/absent"):
            with self.assertRaises(FetchError):
                self.gw().fetch(self.base + path)
        with self.assertRaises(FetchError):
            self.gw(timeout=1).fetch("http://127.0.0.1:1/")

    def test_default_gateway_blocks_the_local_server(self):
        with self.assertRaises(FetchError):
            WebGateway().fetch(self.base + "/ok")
        self.assertEqual(self.counter["n"], 0)                        # aucune requete n'est partie


class WebPermissionTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P")
        self.base, self.stop, _ = serve({"/ok": html("<p>Bonjour</p>")})
        self.gw = WebGateway(self.cmd, allow_private=True)

    def tearDown(self):
        self.stop()
        self.store.close()

    def test_denied_without_authorization_then_allowed(self):
        with self.assertRaises(PermissionDenied):
            self.gw.fetch(self.base + "/ok", self.p.id)
        a = self.cmd.request_authorization(self.p.id, ACTION_WEB)
        self.cmd.decide_authorization(a.id, True)
        self.assertEqual(self.gw.fetch(self.base + "/ok?token=SECRET123", self.p.id).status, 200)

    def test_log_keeps_host_and_path_but_never_the_query(self):
        a = self.cmd.request_authorization(self.p.id, ACTION_WEB)
        self.cmd.decide_authorization(a.id, True)
        self.gw.fetch(self.base + "/ok?token=SECRET123", self.p.id)
        details = " ".join(e["detail"] for e in self.store.list_events(self.p.id) if e["kind"] == "web_lecture")
        self.assertIn("/ok", details)
        self.assertNotIn("SECRET123", details)

    def test_project_required_and_emergency_stop(self):
        with self.assertRaises(FetchError):
            self.gw.fetch(self.base + "/ok")
        a = self.cmd.request_authorization(self.p.id, ACTION_WEB)
        self.cmd.decide_authorization(a.id, True)
        self.cmd.set_stopped(True)
        with self.assertRaises(StopActive):
            self.gw.fetch(self.base + "/ok", self.p.id)


if __name__ == "__main__":
    unittest.main()
