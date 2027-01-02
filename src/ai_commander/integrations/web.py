"""Recuperation web SECURISEE (bibliotheque standard uniquement).

Protections : permission « acceder_web » + arret d'urgence + journal ; http/https seulement ;
pas d'identifiants dans l'URL ; adresses privees, locales et de metadonnees cloud refusees
(SSRF), y compris apres chaque redirection ; redirections limitees et revalidees ; taille et
duree maximales ; types de contenu autorises ; listes de domaines autorises/interdits.

Limite connue : la verification d'adresse precede la connexion ; un attaquant maitrisant le DNS
pourrait changer la reponse entre-temps (« DNS rebinding »). Complete par un pare-feu sortant.
"""
import ipaddress
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from ai_commander import __version__
from ai_commander.core.errors import FetchError

ACTION_WEB = "acceder_web"
ALLOWED_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "application/pdf", "application/json")
USER_AGENT = f"AI-COMMANDER/{__version__} (lecture automatique ; non interactive)"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # les redirections sont suivies a la main, une par une
        return None


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes


def _split(value: str | None) -> list[str]:
    return [d.strip().lower() for d in (value or "").split(",") if d.strip()]


class WebGateway:
    def __init__(self, commander=None, max_bytes: int = 5_000_000, timeout: float = 15, max_redirects: int = 5,
                 allow_private: bool = False, allow_domains: list[str] | None = None,
                 deny_domains: list[str] | None = None):
        self.commander = commander
        self.max_bytes = max_bytes
        self.timeout = timeout
        self.max_redirects = max_redirects
        self.allow_private = allow_private
        self.allow_domains = allow_domains if allow_domains is not None else _split(os.environ.get("AI_COMMANDER_WEB_ALLOW"))
        self.deny_domains = deny_domains if deny_domains is not None else _split(os.environ.get("AI_COMMANDER_WEB_DENY"))

    # ---- controles d'URL
    @staticmethod
    def _matches(host: str, domains: list[str]) -> bool:
        return any(host == d or host.endswith("." + d) for d in domains)

    def _check_ip(self, ip_text: str, host: str) -> None:
        ip = ipaddress.ip_address(ip_text.split("%")[0])
        if self.allow_private:
            return
        if not ip.is_global or ip.is_multicast:
            raise FetchError(f"Adresse refusee (privee, locale ou reservee) : {host} -> {ip}")

    def check_url(self, url: str) -> str:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            raise FetchError(f"Schema refuse : {parsed.scheme or '(aucun)'} (http et https seulement)")
        if parsed.username or parsed.password:
            raise FetchError("Identifiants dans l'URL refuses")
        host = (parsed.hostname or "").lower()
        if not host:
            raise FetchError("URL sans hote")
        if self.deny_domains and self._matches(host, self.deny_domains):
            raise FetchError(f"Domaine interdit : {host}")
        if self.allow_domains and not self._matches(host, self.allow_domains):
            raise FetchError(f"Domaine hors de la liste autorisee : {host}")
        try:
            self._check_ip(host, host)               # hote donne sous forme d'adresse
        except ValueError:                            # c'est un nom : on controle chaque adresse resolue
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                           type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                raise FetchError(f"Nom introuvable : {host}") from exc
            for info in infos:
                self._check_ip(info[4][0], host)
        return host

    # ---- recuperation
    def fetch(self, url: str, project_id: int | None = None) -> FetchResult:
        if self.commander is not None:
            self.commander.ensure_running()
            if project_id is None:
                raise FetchError("Un projet est requis pour verifier l'autorisation « acceder_web »")
            self.commander.require_permission(project_id, ACTION_WEB)
        opener = urllib.request.build_opener(_NoRedirect)
        current = url
        for _ in range(self.max_redirects + 1):
            host = self.check_url(current)
            request = urllib.request.Request(current, headers={
                "User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/pdf;q=0.9,*/*;q=0.1"})
            try:
                response = opener.open(request, timeout=self.timeout)
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location")
                    if not location:
                        raise FetchError("Redirection sans destination") from exc
                    current = urllib.parse.urljoin(current, location)
                    continue
                raise FetchError(f"Reponse HTTP {exc.code} pour {host}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise FetchError(f"Source injoignable ({host}) : {exc}") from exc
            with response:
                content_type = response.headers.get_content_type()
                if content_type not in ALLOWED_TYPES:
                    raise FetchError(f"Type de contenu refuse : {content_type}")
                deadline = time.monotonic() + max(self.timeout * 2, 1)
                chunks, size = [], 0
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise FetchError(f"Contenu trop volumineux (> {self.max_bytes} octets)")
                    if time.monotonic() > deadline:
                        raise FetchError("Lecture trop lente : abandon")
                    chunks.append(chunk)
                status = response.status
            if self.commander is not None:
                path = urllib.parse.urlsplit(current).path[:80]      # jamais la requete (peut contenir un jeton)
                self.commander.store.log_event(project_id, "web_lecture", f"{host}{path}")
            return FetchResult(current, status, content_type, b"".join(chunks))
        raise FetchError(f"Trop de redirections (> {self.max_redirects})")
