"""File de travaux de l'API : un seul worker, des jobs persistes, une cle d'idempotence.

Pourquoi une file et pas un appel direct : `run_mission` peut bloquer jusqu'a
600 s chez un producteur. Une requete HTTP ne peut pas tenir si longtemps (un
reseau mobile coupe), et deux requetes rejouees ne doivent pas lancer deux
missions facturees. D'ou : POST rend un job (202), le worker l'execute, le
client interroge son etat.

Chaque job ouvre sa propre connexion SQLite (voir le backend dans api.py) :
aucun objet de base ne traverse un fil.

Au demarrage, les jobs restes « en_attente » ou « en_cours » sont marques en
echec : le serveur ne rejoue pas tout seul un travail qui peut couter de
l'argent. C'est honnete et ca se voit dans l'historique.
"""
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ai_commander.memory.project_store import now_iso

STATUSES = ("en_attente", "en_cours", "termine", "echec")
ACTIVE = ("en_attente", "en_cours")

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    idempotency_key TEXT,
    status TEXT NOT NULL,
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS api_jobs_idempotency
    ON api_jobs(idempotency_key) WHERE idempotency_key IS NOT NULL;
"""


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    idempotency_key: str | None
    status: str
    result: dict | None
    error: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class JobStore:
    """Jobs persistes dans la meme base que le reste. Une connexion par operation."""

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
    def _row(r: sqlite3.Row) -> Job:
        return Job(
            id=r["id"], kind=r["kind"], payload=json.loads(r["payload"]),
            idempotency_key=r["idempotency_key"], status=r["status"],
            result=json.loads(r["result"]) if r["result"] else None,
            error=r["error"], created_at=r["created_at"],
            started_at=r["started_at"], finished_at=r["finished_at"],
        )

    def get(self, job_id: int) -> Job | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM api_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        return self._row(row) if row else None

    def by_key(self, key: str) -> Job | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM api_jobs WHERE idempotency_key = ?", (key,)).fetchone()
        finally:
            conn.close()
        return self._row(row) if row else None

    def list(self, limit: int = 20) -> list[Job]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM api_jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
        return [self._row(r) for r in rows]

    def count_active(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM api_jobs WHERE status IN ('en_attente', 'en_cours')"
            ).fetchone()
        finally:
            conn.close()
        return int(row["n"])

    def create(self, kind: str, payload: dict, idempotency_key: str | None = None) -> tuple[Job, bool]:
        """Cree un job. Rend (job, cree). Une cle deja vue rend le job existant."""
        conn = self._connect()
        try:
            try:
                cur = conn.execute(
                    "INSERT INTO api_jobs (kind, payload, idempotency_key, status, created_at) "
                    "VALUES (?, ?, ?, 'en_attente', ?)",
                    (kind, json.dumps(payload, ensure_ascii=False), idempotency_key, now_iso()),
                )
                conn.commit()
                created = True
                job_id = cur.lastrowid
            except sqlite3.IntegrityError:
                conn.rollback()
                row = conn.execute(
                    "SELECT * FROM api_jobs WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if row is None:      # cle nulle ou course perdue : on ne devine pas
                    raise
                created = False
                job_id = row["id"]
            row = conn.execute("SELECT * FROM api_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        return self._row(row), created

    def claim_next(self) -> Job | None:
        """Prend le plus ancien job en attente et le passe en cours. Un seul worker appelle ceci."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM api_jobs WHERE status = 'en_attente' ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE api_jobs SET status = 'en_cours', started_at = ? WHERE id = ?",
                (now_iso(), row["id"]),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM api_jobs WHERE id = ?", (row["id"],)).fetchone()
        finally:
            conn.close()
        return self._row(row)

    def finish(self, job_id: int, status: str, result: dict | None = None, error: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"Statut de job inconnu : {status}")
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE api_jobs SET status = ?, result = ?, error = ?, finished_at = ? WHERE id = ?",
                (status, json.dumps(result, ensure_ascii=False) if result is not None else None,
                 error, now_iso(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def fail_interrupted(self) -> int:
        """Au demarrage : un job interrompu ne repart pas tout seul. Il est marque en echec."""
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE api_jobs SET status = 'echec', "
                "error = 'interrompu par un redemarrage du serveur : relance-le si necessaire', "
                "finished_at = ? WHERE status IN ('en_attente', 'en_cours')",
                (now_iso(),),
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


class JobWorker(threading.Thread):
    """Un seul fil d'execution : les jobs passent l'un apres l'autre."""

    def __init__(self, db_path: str | Path, handlers: dict[str, Callable[[dict], dict]],
                 poll_seconds: float = 0.5):
        super().__init__(name="ai-commander-jobs", daemon=True)
        self.store = JobStore(db_path)
        self.handlers = handlers
        self.poll_seconds = poll_seconds
        self._arret = threading.Event()      # pas « _stop » : Thread utilise deja ce nom

    def stop(self) -> None:
        self._arret.set()

    def run(self) -> None:
        while not self._arret.is_set():
            try:
                job = self.store.claim_next()
            except sqlite3.Error as exc:      # base verrouillee : on reessaie, le fil survit
                print(f"[jobs] base indisponible : {exc}")
                self._arret.wait(self.poll_seconds)
                continue
            if job is None:
                self._arret.wait(self.poll_seconds)
                continue
            handler = self.handlers.get(job.kind)
            if handler is None:
                self.store.finish(job.id, "echec", error=f"Type de job inconnu : {job.kind}")
                continue
            try:
                result = handler(job.payload)
                self.store.finish(job.id, "termine", result=result or {})
            except Exception as exc:      # frontiere : toute erreur est tracee, jamais de stack trace
                self.store.finish(job.id, "echec", error=str(exc)[:1000] or exc.__class__.__name__)
