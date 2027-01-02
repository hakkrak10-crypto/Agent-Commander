"""Faux serveur web local pour les tests (aucun acces a internet).

Porter de la v0.6.1 : les tests de lecture web tournent contre ce serveur, sur
127.0.0.1, donc sans reseau et sans dependre d'un site reel.
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def serve(routes: dict, posts: dict | None = None):
    """routes : chemin -> (statut, {en-tetes}, octets) ou fonction(chemin) -> ce triplet.
    posts : meme chose pour les requetes POST ; le corps recu est garde dans counter["bodies"],
    les en-tetes dans counter["headers"]. Retourne (url_de_base, arreter, compteur)."""
    counter = {"n": 0, "paths": [], "bodies": [], "headers": []}

    def respond(handler, route, path: str) -> None:
        if route is None:
            handler.send_response(404)
            handler.end_headers()
            return
        status, headers, body = route(path) if callable(route) else route
        handler.send_response(status)
        for k, v in headers.items():
            handler.send_header(k, v)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            counter["n"] += 1
            counter["paths"].append(self.path)
            respond(self, routes.get(self.path.split("?")[0]), self.path)

        def do_POST(self):
            counter["n"] += 1
            counter["paths"].append(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            counter["bodies"].append(self.rfile.read(length))
            counter["headers"].append(dict(self.headers))
            respond(self, (posts or {}).get(self.path.split("?")[0]), self.path)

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
