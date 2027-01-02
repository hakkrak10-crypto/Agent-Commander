"""Jetons d'acces de l'API HTTP : scopes « read » et « run ».

Un jeton n'est affiche qu'une seule fois, a sa creation. La base ne garde que
son empreinte SHA-256 et un prefixe court pour le reconnaitre dans la liste.
Aucun jeton en clair n'est ecrit sur disque, ni dans le journal, ni dans une
reponse d'erreur.

Chaque operation ouvre sa propre connexion SQLite et la referme : aucun objet
de base ne traverse un fil, ce qui evite le piege classique du
ThreadingHTTPServer avec une connexion sqlite3 partagee.
"""
import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ai_commander.memory.project_store import now_iso

SCOPES = ("read", "run")
TOKEN_PREFIX = "ac_"
MIN_TOKEN_LENGTH = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    prefix TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    scopes TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);
"""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> str:
    """Jeton neuf : 32 octets d'entropie, prefixe lisible pour la liste."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def normalize_scopes(scopes) -> list[str]:
    if isinstance(scopes, str):
        scopes = [s.strip() for s in scopes.split(",")]
    cleaned = [s for s in dict.fromkeys(scopes or []) if s]
    unknown = [s for s in cleaned if s not in SCOPES]
    if unknown:
        raise ValueError(f"Scope inconnu : {', '.join(unknown)} (disponibles : {', '.join(SCOPES)})")
    if not cleaned:
        raise ValueError(f"Aucun scope demande (disponibles : {', '.join(SCOPES)})")
    return cleaned


@dataclass
class ApiToken:
    id: int
    name: str
    prefix: str
    scopes: list[str]
    created_at: str
    last_used_at: str | None = None
    revoked_at: str | None = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None

    def allows(self, scope: str) -> bool:
        """« run » couvre la lecture : un jeton d'action peut tout lire."""
        if not self.active:
            return False
        return scope in self.scopes or "run" in self.scopes


class TokenStore:
    """Acces aux jetons. Une connexion par operation, jamais partagee entre fils."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def ensure_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _row(r: sqlite3.Row) -> ApiToken:
        return ApiToken(
            id=r["id"], name=r["name"], prefix=r["prefix"],
            scopes=[s for s in r["scopes"].split(",") if s],
            created_at=r["created_at"], last_used_at=r["last_used_at"], revoked_at=r["revoked_at"],
        )

    def create(self, name: str, scopes) -> tuple[ApiToken, str]:
        """Cree un jeton. Le jeton en clair est rendu ici et nulle part ailleurs."""
        name = (name or "").strip()
        if not name:
            raise ValueError("Nom de jeton obligatoire (ex. « telephone »)")
        scopes = normalize_scopes(scopes)
        token = generate_token()
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO api_tokens (name, prefix, token_hash, scopes, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (name[:80], token[:10], hash_token(token), ",".join(scopes), now_iso()),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM api_tokens WHERE id = ?", (cur.lastrowid,)).fetchone()
        finally:
            conn.close()
        return self._row(row), token

    def list(self) -> list[ApiToken]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM api_tokens ORDER BY id").fetchall()
        finally:
            conn.close()
        return [self._row(r) for r in rows]

    def get(self, token_id: int) -> ApiToken | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM api_tokens WHERE id = ?", (token_id,)).fetchone()
        finally:
            conn.close()
        return self._row(row) if row else None

    def revoke(self, token_id: int) -> bool:
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (now_iso(), token_id),
            )
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    def authenticate(self, token: str | None) -> ApiToken | None:
        """Retrouve un jeton actif par empreinte. Ne compare jamais le clair."""
        if not token or len(token) < MIN_TOKEN_LENGTH:
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM api_tokens WHERE token_hash = ?", (hash_token(token),)
            ).fetchone()
            if row is None:
                return None
            entry = self._row(row)
            if not entry.active:
                return None
            conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (now_iso(), entry.id))
            conn.commit()
        finally:
            conn.close()
        return entry
