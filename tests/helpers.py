"""Faux serveur web local pour les tests (aucun acces a internet).

Porter de la v0.6.1 : les tests de lecture web tournent contre ce serveur, sur
127.0.0.1, donc sans reseau et sans dependre d'un site reel.
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def serve(routes: dict):
    """routes : chemin -> (statut, {en-tetes}, octets) ou fonction(chemin) -> ce triplet.
    Retourne (url_de_base, arreter, compteur_de_requetes)."""
    counter = {"n": 0, "paths": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            counter["n"] += 1
            counter["paths"].append(self.path)
            route = routes.get(self.path.split("?")[0])
            if route is None:
                self.send_response(404)
                self.end_headers()
                return
            status, headers, body = route(self.path) if callable(route) else route
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    return f"http://127.0.0.1:{server.server_address[1]}", stop, counter


def html(body: str) -> tuple:
    return 200, {"Content-Type": "text/html; charset=utf-8"}, body.encode("utf-8")
