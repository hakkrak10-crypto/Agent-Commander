"""Memoire de projet : stockage SQLite (fichier unique, aucun serveur a installer)."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ai_commander.core.models import (
    AuthDecision, Authorization, ChatMessage, ChatSession, Deliverable, Evaluation, MemoryItem, Mission,
    MissionStatus, Producer, Project, StandingGrant, Task, TaskStatus, ValidationStatus,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    budget REAL
);
CREATE TABLE IF NOT EXISTS objectives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_constraints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    title TEXT NOT NULL,
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_deps (
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    depends_on INTEGER NOT NULL REFERENCES tasks(id),
    PRIMARY KEY (task_id, depends_on)
);
CREATE TABLE IF NOT EXISTS authorizations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    action TEXT NOT NULL,
    decision TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS producers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    capabilities TEXT NOT NULL DEFAULT '[]',
    est_cost_per_call REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS missions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    producer_id INTEGER NOT NULL REFERENCES producers(id),
    status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    brief TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliverables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id INTEGER NOT NULL REFERENCES missions(id),
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    claimed_success INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL REFERENCES deliverables(id),
    status TEXT NOT NULL,
    report TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    producer_id INTEGER REFERENCES producers(id),
    mission_id INTEGER REFERENCES missions(id),
    cost REAL NOT NULL DEFAULT 0,
    estimated INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    tokens_estimated INTEGER NOT NULL DEFAULT 0,
    cost_unknown INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    project_id INTEGER REFERENCES projects(id),
    kind TEXT NOT NULL DEFAULT 'note',
    topic TEXT,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'utilisateur',
    reliability TEXT NOT NULL DEFAULT 'hypothese',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    archived INTEGER NOT NULL DEFAULT 0,
    supersedes INTEGER REFERENCES memory_items(id)
);
CREATE TABLE IF NOT EXISTS chat_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    language TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES chat_sessions(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS standing_grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    category TEXT NOT NULL,
    max_uses INTEGER,
    uses INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    expires_at TEXT
);
-- Prix par million de jetons, lus chez le fournisseur (catalogue de modeles) et caches ici
-- avec leur date de recuperation. Aucune valeur n'est inventee : une ligne absente veut dire
-- « prix inconnu », et 0 n'est jamais enregistre (0 = non renseigne, convention du depot).
-- Modeles enregistres a la main : hors instantane, hors liste du fournisseur. Leurs prix et
-- leur support des outils sont ceux que l'utilisateur declare ; NULL veut dire « non renseigne ».
CREATE TABLE IF NOT EXISTS custom_models (
    model_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'openrouter',
    price_in REAL,
    price_out REAL,
    supports_tools INTEGER,
    free INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_prices (
    model_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT '',
    price_in REAL NOT NULL,
    price_out REAL NOT NULL,
    supports_tools INTEGER NOT NULL DEFAULT 0,
    free INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL,
    source TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProjectStore:
    def __init__(self, db_path: str = ":memory:"):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.backup_path: str | None = None
        self._backup_before_migration()
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _backup_before_migration(self) -> None:
        """Copie la base existante AVANT toute migration (jamais de migration sans sauvegarde)."""
        if self.db_path == ":memory:":
            return
        names = {r["name"] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "projects" not in names:
            return  # base neuve : rien a sauvegarder
        pending = not {"memory_items", "standing_grants", "chat_sessions", "chat_messages",
                       "model_prices", "custom_models"} <= names
        if not pending and "projects" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(projects)")}
            pending = "budget" not in cols
        if not pending and "custom_models" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(custom_models)")}
            pending = "free" not in cols
        if not pending and "model_prices" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(model_prices)")}
            pending = "free" not in cols
        if not pending and "usage_log" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(usage_log)")}
            pending = not {"tokens_estimated", "cost_unknown"} <= cols
        if not pending and "authorizations" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(authorizations)")}
            pending = "revoked_at" not in cols
        if not pending and "standing_grants" in names:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(standing_grants)")}
            pending = "expires_at" not in cols
        if not pending:
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = f"{self.db_path}.bak-{stamp}"
        dst = sqlite3.connect(target)
        try:
            self.conn.backup(dst)
        finally:
            dst.close()
        self.backup_path = target

    def _migrate(self) -> None:
        """Migrations ADDITIVES uniquement (aucune suppression de donnees)."""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(projects)")}
        if "budget" not in cols:
            self.conn.execute("ALTER TABLE projects ADD COLUMN budget REAL")
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(usage_log)")}
        if "tokens_estimated" not in cols:
            self.conn.execute("ALTER TABLE usage_log ADD COLUMN tokens_estimated INTEGER NOT NULL DEFAULT 0")
        if "cost_unknown" not in cols:
            self.conn.execute("ALTER TABLE usage_log ADD COLUMN cost_unknown INTEGER NOT NULL DEFAULT 0")
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(model_prices)")}
        if "free" not in cols:
            self.conn.execute("ALTER TABLE model_prices ADD COLUMN free INTEGER NOT NULL DEFAULT 0")
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(custom_models)")}
        if "free" not in cols:
            self.conn.execute("ALTER TABLE custom_models ADD COLUMN free INTEGER NOT NULL DEFAULT 0")
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(authorizations)")}
        if "revoked_at" not in cols:
            self.conn.execute("ALTER TABLE authorizations ADD COLUMN revoked_at TEXT")
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(standing_grants)")}
        if "expires_at" not in cols:
            self.conn.execute("ALTER TABLE standing_grants ADD COLUMN expires_at TEXT")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _insert(self, sql: str, params: tuple = ()) -> int:
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur.lastrowid

    def _exec(self, sql: str, params: tuple = ()) -> None:
        self.conn.execute(sql, params)
        self.conn.commit()

    # ---- reglages internes
    def set_setting(self, key: str, value: str) -> None:
        self._exec(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        r = self.conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return r["value"] if r else default

    def delete_setting(self, key: str) -> None:
        self._exec("DELETE FROM app_settings WHERE key = ?", (key,))

    # ---- prix des modeles (cache local du catalogue)
    def replace_model_prices(self, rows: list[dict], fetched_at: str, source: str) -> int:
        """Remplace la table de prix en une transaction : tout ou rien, jamais un melange
        de deux lectures. Chaque ligne : model_id, provider, price_in, price_out,
        supports_tools, free.

        `free` est un fait distinct d'un prix : un modele publie a 0 est gratuit, un modele sans
        prix n'a pas de ligne du tout. Les deux ne se confondent jamais.
        """
        values = [
            (row["model_id"], row.get("provider", ""), float(row["price_in"]), float(row["price_out"]),
             1 if row.get("supports_tools") else 0, 1 if row.get("free") else 0, fetched_at, source)
            for row in rows
        ]
        with self.conn:
            self.conn.execute("DELETE FROM model_prices")
            self.conn.executemany(
                "INSERT INTO model_prices (model_id, provider, price_in, price_out, supports_tools,"
                " free, fetched_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)
        return len(values)

    # ---- modeles enregistres a la main (hors instantane)
    def add_custom_model(self, model_id: str, provider: str, price_in: float | None,
                         price_out: float | None, supports_tools: bool | None,
                         free: bool = False) -> None:
        """Enregistre ou met a jour un modele declare par l'utilisateur.

        `free` est une declaration explicite : le modele est gratuit, distinct d'un modele dont
        les prix ne sont pas renseignes.
        """
        self._exec(
            "INSERT INTO custom_models (model_id, provider, price_in, price_out, supports_tools,"
            " free, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(model_id) DO UPDATE SET"
            " provider = excluded.provider, price_in = excluded.price_in,"
            " price_out = excluded.price_out, supports_tools = excluded.supports_tools,"
            " free = excluded.free",
            (model_id, provider, price_in, price_out,
             None if supports_tools is None else int(supports_tools), int(free), now_iso()),
        )

    def get_custom_model(self, model_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM custom_models WHERE model_id = ?", (model_id,)).fetchone()
        return dict(r) if r else None

    def list_custom_models(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM custom_models ORDER BY model_id")]

    def delete_custom_model(self, model_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM custom_models WHERE model_id = ?", (model_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def get_model_price(self, model_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM model_prices WHERE model_id = ?", (model_id,)).fetchone()
        return dict(r) if r else None

    def list_model_prices(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM model_prices ORDER BY model_id").fetchall()
        return [dict(r) for r in rows]

    def model_prices_fetched_at(self) -> str | None:
        """Date de la derniere lecture des prix (None si la table est vide)."""
        r = self.conn.execute("SELECT MAX(fetched_at) AS date FROM model_prices").fetchone()
        return r["date"] if r and r["date"] else None

    # ---- projets
    def create_project(self, name: str, description: str = "") -> int:
        return self._insert(
            "INSERT INTO projects (name, description, created_at) VALUES (?, ?, ?)",
            (name, description, now_iso()),
        )

    def get_project(self, project_id: int) -> Project | None:
        r = self.conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return Project(**dict(r)) if r else None

    def list_projects(self) -> list[Project]:
        rows = self.conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
        return [Project(**dict(r)) for r in rows]

    def set_budget(self, project_id: int, amount: float | None) -> None:
        self._exec("UPDATE projects SET budget = ? WHERE id = ?", (amount, project_id))

    # ---- objectifs et contraintes
    def add_objective(self, project_id: int, text: str) -> int:
        return self._insert("INSERT INTO objectives (project_id, text) VALUES (?, ?)", (project_id, text))

    def add_constraint(self, project_id: int, text: str) -> int:
        return self._insert("INSERT INTO project_constraints (project_id, text) VALUES (?, ?)", (project_id, text))

    def list_objectives(self, project_id: int) -> list[str]:
        rows = self.conn.execute("SELECT text FROM objectives WHERE project_id = ? ORDER BY id", (project_id,))
        return [r["text"] for r in rows]

    def list_constraints(self, project_id: int) -> list[str]:
        rows = self.conn.execute("SELECT text FROM project_constraints WHERE project_id = ? ORDER BY id", (project_id,))
        return [r["text"] for r in rows]

    # ---- taches
    def add_task(self, project_id: int, title: str, criteria: str, depends_on: list[int]) -> int:
        task_id = self._insert(
            "INSERT INTO tasks (project_id, title, acceptance_criteria, status) VALUES (?, ?, ?, ?)",
            (project_id, title, criteria, TaskStatus.A_PREPARER.value),
        )
        for dep in depends_on:
            self.conn.execute("INSERT INTO task_deps (task_id, depends_on) VALUES (?, ?)", (task_id, dep))
        self.conn.commit()
        return task_id

    def _row_to_task(self, r: sqlite3.Row) -> Task:
        deps = self.conn.execute(
            "SELECT depends_on FROM task_deps WHERE task_id = ? ORDER BY depends_on", (r["id"],)
        ).fetchall()
        return Task(
            id=r["id"], project_id=r["project_id"], title=r["title"],
            acceptance_criteria=r["acceptance_criteria"], status=TaskStatus(r["status"]),
            depends_on=[d["depends_on"] for d in deps],
        )

    def get_task(self, task_id: int) -> Task | None:
        r = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(r) if r else None

    def list_tasks(self, project_id: int) -> list[Task]:
        rows = self.conn.execute("SELECT * FROM tasks WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()
        return [self._row_to_task(r) for r in rows]

    def set_task_status(self, task_id: int, status: TaskStatus) -> None:
        self._exec("UPDATE tasks SET status = ? WHERE id = ?", (status.value, task_id))

    # ---- autorisations
    def add_authorization(self, project_id: int, action: str) -> int:
        return self._insert(
            "INSERT INTO authorizations (project_id, action, decision, created_at) VALUES (?, ?, ?, ?)",
            (project_id, action, AuthDecision.EN_ATTENTE.value, now_iso()),
        )

    def _row_to_auth(self, r: sqlite3.Row) -> Authorization:
        return Authorization(
            id=r["id"], project_id=r["project_id"], action=r["action"],
            decision=AuthDecision(r["decision"]), created_at=r["created_at"],
            decided_at=r["decided_at"], revoked_at=r["revoked_at"],
        )

    def get_authorization(self, auth_id: int) -> Authorization | None:
        r = self.conn.execute("SELECT * FROM authorizations WHERE id = ?", (auth_id,)).fetchone()
        return self._row_to_auth(r) if r else None

    def list_authorizations(self, project_id: int) -> list[Authorization]:
        rows = self.conn.execute(
            "SELECT * FROM authorizations WHERE project_id = ? ORDER BY id", (project_id,)
        ).fetchall()
        return [self._row_to_auth(r) for r in rows]

    def set_authorization_decision(self, auth_id: int, decision: AuthDecision) -> None:
        self._exec(
            "UPDATE authorizations SET decision = ?, decided_at = ? WHERE id = ?",
            (decision.value, now_iso(), auth_id),
        )

    def revoke_authorization(self, auth_id: int) -> None:
        """Retire une autorisation (accordee ou en attente) sans effacer son histoire."""
        self._exec("UPDATE authorizations SET revoked_at = ? WHERE id = ?", (now_iso(), auth_id))

    # ---- journal
    def log_event(self, project_id: int | None, kind: str, detail: str) -> None:
        self._insert(
            "INSERT INTO events (project_id, kind, detail, created_at) VALUES (?, ?, ?, ?)",
            (project_id, kind, detail, now_iso()),
        )

    def list_events(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT created_at, kind, detail FROM events WHERE project_id = ? ORDER BY id", (project_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ---- producteurs
    def _row_to_producer(self, r: sqlite3.Row) -> Producer:
        return Producer(
            id=r["id"], name=r["name"], kind=r["kind"],
            capabilities=json.loads(r["capabilities"]), est_cost_per_call=r["est_cost_per_call"],
        )

    def add_producer(self, name: str, kind: str, capabilities: list[str], est_cost: float) -> int:
        return self._insert(
            "INSERT INTO producers (name, kind, capabilities, est_cost_per_call) VALUES (?, ?, ?, ?)",
            (name, kind, json.dumps(capabilities, ensure_ascii=False), est_cost),
        )

    def get_producer(self, producer_id: int) -> Producer | None:
        r = self.conn.execute("SELECT * FROM producers WHERE id = ?", (producer_id,)).fetchone()
        return self._row_to_producer(r) if r else None

    def get_producer_by_name(self, name: str) -> Producer | None:
        r = self.conn.execute("SELECT * FROM producers WHERE name = ?", (name,)).fetchone()
        return self._row_to_producer(r) if r else None

    def list_producers(self) -> list[Producer]:
        rows = self.conn.execute("SELECT * FROM producers ORDER BY id").fetchall()
        return [self._row_to_producer(r) for r in rows]

    # ---- missions
    def _row_to_mission(self, r: sqlite3.Row) -> Mission:
        return Mission(
            id=r["id"], project_id=r["project_id"], task_id=r["task_id"], producer_id=r["producer_id"],
            status=MissionStatus(r["status"]), attempt=r["attempt"], brief=r["brief"], created_at=r["created_at"],
        )

    def create_mission(self, project_id: int, task_id: int, producer_id: int, brief: str) -> int:
        return self._insert(
            "INSERT INTO missions (project_id, task_id, producer_id, status, attempt, brief, created_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?)",
            (project_id, task_id, producer_id, MissionStatus.PRETE.value, brief, now_iso()),
        )

    def get_mission(self, mission_id: int) -> Mission | None:
        r = self.conn.execute("SELECT * FROM missions WHERE id = ?", (mission_id,)).fetchone()
        return self._row_to_mission(r) if r else None

    def list_missions(self, project_id: int) -> list[Mission]:
        rows = self.conn.execute("SELECT * FROM missions WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()
        return [self._row_to_mission(r) for r in rows]

    def latest_mission_for_task(self, task_id: int) -> Mission | None:
        r = self.conn.execute(
            "SELECT * FROM missions WHERE task_id = ? ORDER BY id DESC LIMIT 1", (task_id,)
        ).fetchone()
        return self._row_to_mission(r) if r else None

    def update_mission(self, mission_id: int, status: MissionStatus | None = None,
                       attempt: int | None = None, brief: str | None = None) -> None:
        if status is not None:
            self._exec("UPDATE missions SET status = ? WHERE id = ?", (status.value, mission_id))
        if attempt is not None:
            self._exec("UPDATE missions SET attempt = ? WHERE id = ?", (attempt, mission_id))
        if brief is not None:
            self._exec("UPDATE missions SET brief = ? WHERE id = ?", (brief, mission_id))

    # ---- livrables
    def _row_to_deliverable(self, r: sqlite3.Row) -> Deliverable:
        return Deliverable(
            id=r["id"], mission_id=r["mission_id"], version=r["version"], content=r["content"],
            claimed_success=bool(r["claimed_success"]), created_at=r["created_at"],
        )

    def add_deliverable(self, mission_id: int, version: int, content: str, claimed_success: bool) -> int:
        return self._insert(
            "INSERT INTO deliverables (mission_id, version, content, claimed_success, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (mission_id, version, content, int(claimed_success), now_iso()),
        )

    def get_deliverable(self, deliverable_id: int) -> Deliverable | None:
        r = self.conn.execute("SELECT * FROM deliverables WHERE id = ?", (deliverable_id,)).fetchone()
        return self._row_to_deliverable(r) if r else None

    def latest_deliverable(self, mission_id: int) -> Deliverable | None:
        r = self.conn.execute(
            "SELECT * FROM deliverables WHERE mission_id = ? ORDER BY id DESC LIMIT 1", (mission_id,)
        ).fetchone()
        return self._row_to_deliverable(r) if r else None

    def list_deliverables(self, mission_id: int) -> list[Deliverable]:
        rows = self.conn.execute(
            "SELECT * FROM deliverables WHERE mission_id = ? ORDER BY id", (mission_id,)
        ).fetchall()
        return [self._row_to_deliverable(r) for r in rows]

    # ---- evaluations
    def _row_to_evaluation(self, r: sqlite3.Row) -> Evaluation:
        return Evaluation(
            id=r["id"], deliverable_id=r["deliverable_id"], status=ValidationStatus(r["status"]),
            report=json.loads(r["report"]), created_at=r["created_at"],
        )

    def add_evaluation(self, deliverable_id: int, status: ValidationStatus, report: dict) -> int:
        return self._insert(
            "INSERT INTO evaluations (deliverable_id, status, report, created_at) VALUES (?, ?, ?, ?)",
            (deliverable_id, status.value, json.dumps(report, ensure_ascii=False), now_iso()),
        )

    def latest_evaluation_for_mission(self, mission_id: int) -> Evaluation | None:
        r = self.conn.execute(
            "SELECT e.* FROM evaluations e JOIN deliverables d ON d.id = e.deliverable_id "
            "WHERE d.mission_id = ? ORDER BY e.id DESC LIMIT 1", (mission_id,)
        ).fetchone()
        return self._row_to_evaluation(r) if r else None

    # ---- consommation et couts
    def add_usage(self, project_id: int, producer_id: int | None, mission_id: int | None,
                  cost: float, estimated: bool, tokens_in: int = 0, tokens_out: int = 0,
                  tokens_estimated: bool = False, cost_unknown: bool = False) -> None:
        """`cost_unknown` : le prix du modele n'etait pas connu. Le cout enregistre vaut 0 par
        convention, mais il ne doit jamais s'afficher comme un appel gratuit."""
        self._insert(
            "INSERT INTO usage_log (project_id, producer_id, mission_id, cost, estimated, tokens_in, tokens_out, "
            "created_at, tokens_estimated, cost_unknown) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project_id, producer_id, mission_id, cost, int(estimated), tokens_in, tokens_out, now_iso(),
             int(tokens_estimated), int(cost_unknown)),
        )

    def total_spent(self, project_id: int) -> float:
        r = self.conn.execute(
            "SELECT COALESCE(SUM(cost), 0) AS c FROM usage_log WHERE project_id = ?", (project_id,)
        ).fetchone()
        return float(r["c"])

    def usage_by_producer(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT COALESCE(p.name, '(planification)') AS producteur, COUNT(*) AS appels, "
            "SUM(u.cost) AS cout, SUM(u.estimated) AS estimes, SUM(u.tokens_in) AS tokens_in, "
            "SUM(u.tokens_out) AS tokens_out, SUM(u.tokens_estimated) AS tokens_estimes, "
            "SUM(u.cost_unknown) AS couts_inconnus "
            "FROM usage_log u LEFT JOIN producers p ON p.id = u.producer_id "
            "WHERE u.project_id = ? GROUP BY u.producer_id ORDER BY u.producer_id", (project_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def usage_by_mission(self, project_id: int) -> list[dict]:
        """Cout par mission, plus ce qui n'appartient a aucune mission (plan, discussion)."""
        rows = self.conn.execute(
            "SELECT u.mission_id AS mission_id, m.task_id AS tache_id, "
            "COALESCE(p.name, '(aucun)') AS producteur, COUNT(*) AS appels, "
            "SUM(u.cost) AS cout, SUM(u.estimated) AS estimes, "
            "SUM(u.tokens_in) AS tokens_in, SUM(u.tokens_out) AS tokens_out, "
            "SUM(u.cost_unknown) AS couts_inconnus "
            "FROM usage_log u LEFT JOIN producers p ON p.id = u.producer_id "
            "LEFT JOIN missions m ON m.id = u.mission_id "
            "WHERE u.project_id = ? GROUP BY u.mission_id "
            "ORDER BY u.mission_id IS NULL, u.mission_id",
            (project_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def producer_stats(self, producer_id: int) -> dict:
        attempts = self.conn.execute(
            "SELECT COUNT(*) AS n FROM deliverables d JOIN missions m ON m.id = d.mission_id "
            "WHERE m.producer_id = ?", (producer_id,)
        ).fetchone()["n"]
        rows = self.conn.execute(
            "SELECT e.status AS status, COUNT(*) AS n FROM deliverables d "
            "JOIN missions m ON m.id = d.mission_id "
            "JOIN evaluations e ON e.id = (SELECT MAX(id) FROM evaluations WHERE deliverable_id = d.id) "
            "WHERE m.producer_id = ? GROUP BY e.status", (producer_id,)
        ).fetchall()
        cost = self.conn.execute(
            "SELECT COALESCE(SUM(cost), 0) AS c FROM usage_log WHERE producer_id = ?", (producer_id,)
        ).fetchone()["c"]
        return {"attempts": attempts, "by_status": {r["status"]: r["n"] for r in rows}, "cost": float(cost)}

    # ---- evaluations d'une mission (toutes)
    def list_evaluations_for_mission(self, mission_id: int) -> list[Evaluation]:
        rows = self.conn.execute(
            "SELECT e.* FROM evaluations e JOIN deliverables d ON d.id = e.deliverable_id "
            "WHERE d.mission_id = ? ORDER BY e.id", (mission_id,)
        ).fetchall()
        return [self._row_to_evaluation(r) for r in rows]

    # ---- memoire intelligente
    def _row_to_memory(self, r: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            id=r["id"], scope=r["scope"], project_id=r["project_id"], kind=r["kind"], topic=r["topic"],
            content=r["content"], source=r["source"], reliability=r["reliability"],
            created_at=r["created_at"], updated_at=r["updated_at"], expires_at=r["expires_at"],
            archived=bool(r["archived"]), supersedes=r["supersedes"],
        )

    def add_memory_item(self, scope: str, project_id: int | None, kind: str, topic: str | None, content: str,
                        source: str, reliability: str, expires_at: str | None, supersedes: int | None,
                        now: str | None = None) -> int:
        stamp = now or now_iso()
        return self._insert(
            "INSERT INTO memory_items (scope, project_id, kind, topic, content, source, reliability, created_at, "
            "updated_at, expires_at, archived, supersedes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (scope, project_id, kind, topic, content, source, reliability, stamp, stamp, expires_at, supersedes),
        )

    def get_memory_item(self, item_id: int) -> MemoryItem | None:
        r = self.conn.execute("SELECT * FROM memory_items WHERE id = ?", (item_id,)).fetchone()
        return self._row_to_memory(r) if r else None

    def list_memory_items(self, scope: str | None = None, project_id: int | None = None,
                          only_project: bool = False) -> list[MemoryItem]:
        sql, params = "SELECT * FROM memory_items WHERE 1 = 1", []
        if scope is not None:
            sql += " AND scope = ?"
            params.append(scope)
        if only_project:
            sql += " AND project_id IS ?"
            params.append(project_id)
        elif project_id is not None:
            sql += " AND (project_id = ? OR project_id IS NULL)"
            params.append(project_id)
        rows = self.conn.execute(sql + " ORDER BY id", params).fetchall()
        return [self._row_to_memory(r) for r in rows]

    def update_memory_item(self, item_id: int, **fields) -> None:
        allowed = {"content", "reliability", "updated_at", "expires_at", "archived", "supersedes", "topic"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Champs non modifiables : {sorted(bad)}")
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._exec(f"UPDATE memory_items SET {cols} WHERE id = ?", (*fields.values(), item_id))

    def delete_memory_item(self, item_id: int) -> None:
        self._exec("UPDATE memory_items SET supersedes = NULL WHERE supersedes = ?", (item_id,))
        self._exec("DELETE FROM memory_items WHERE id = ?", (item_id,))

    # ---- mode chat : conversations et messages
    def _row_to_chat_session(self, r: sqlite3.Row) -> ChatSession:
        return ChatSession(
            id=r["id"], project_id=r["project_id"], language=r["language"],
            created_at=r["created_at"], updated_at=r["updated_at"],
        )

    def create_chat_session(self, project_id: int, language: str = "") -> int:
        stamp = now_iso()
        return self._insert(
            "INSERT INTO chat_sessions (project_id, language, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project_id, language, stamp, stamp),
        )

    def get_chat_session(self, session_id: int) -> ChatSession | None:
        r = self.conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
        return self._row_to_chat_session(r) if r else None

    def latest_chat_session(self, project_id: int) -> ChatSession | None:
        r = self.conn.execute(
            "SELECT * FROM chat_sessions WHERE project_id = ? ORDER BY id DESC LIMIT 1", (project_id,)
        ).fetchone()
        return self._row_to_chat_session(r) if r else None

    def list_chat_sessions(self, project_id: int) -> list[ChatSession]:
        rows = self.conn.execute(
            "SELECT * FROM chat_sessions WHERE project_id = ? ORDER BY id", (project_id,)
        ).fetchall()
        return [self._row_to_chat_session(r) for r in rows]

    def touch_chat_session(self, session_id: int, language: str | None = None) -> None:
        if language is None:
            self._exec("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now_iso(), session_id))
        else:
            self._exec("UPDATE chat_sessions SET language = ?, updated_at = ? WHERE id = ?",
                       (language, now_iso(), session_id))

    def _row_to_chat_message(self, r: sqlite3.Row) -> ChatMessage:
        return ChatMessage(
            id=r["id"], session_id=r["session_id"], role=r["role"], content=r["content"],
            created_at=r["created_at"], meta=json.loads(r["meta"]),
        )

    def add_chat_message(self, session_id: int, role: str, content: str, meta: dict | None = None) -> int:
        return self._insert(
            "INSERT INTO chat_messages (session_id, role, content, created_at, meta) VALUES (?, ?, ?, ?, ?)",
            (session_id, role, content, now_iso(), json.dumps(meta or {}, ensure_ascii=False)),
        )

    def list_chat_messages(self, session_id: int, limit: int | None = None) -> list[ChatMessage]:
        if limit is None:
            rows = self.conn.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id", (session_id,)
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM (SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?) "
                "ORDER BY id", (session_id, limit)
            ).fetchall()
        return [self._row_to_chat_message(r) for r in rows]

    # ---- autorisations permanentes (mode autorise)
    def _row_to_grant(self, r: sqlite3.Row) -> StandingGrant:
        return StandingGrant(
            id=r["id"], project_id=r["project_id"], category=r["category"], max_uses=r["max_uses"],
            uses=r["uses"], created_at=r["created_at"], revoked_at=r["revoked_at"],
            expires_at=r["expires_at"],
        )

    def add_grant(self, project_id: int, category: str, max_uses: int | None,
                  expires_at: str | None = None) -> int:
        return self._insert(
            "INSERT INTO standing_grants (project_id, category, max_uses, uses, created_at, expires_at) "
            "VALUES (?, ?, ?, 0, ?, ?)",
            (project_id, category, max_uses, now_iso(), expires_at),
        )

    def get_grant(self, grant_id: int) -> StandingGrant | None:
        r = self.conn.execute("SELECT * FROM standing_grants WHERE id = ?", (grant_id,)).fetchone()
        return self._row_to_grant(r) if r else None

    def list_grants(self, project_id: int, active_only: bool = True) -> list[StandingGrant]:
        sql = "SELECT * FROM standing_grants WHERE project_id = ?"
        if active_only:
            sql += " AND revoked_at IS NULL"
        rows = self.conn.execute(sql + " ORDER BY id", (project_id,)).fetchall()
        return [self._row_to_grant(r) for r in rows]

    def revoke_grant(self, grant_id: int) -> None:
        self._exec("UPDATE standing_grants SET revoked_at = ? WHERE id = ?", (now_iso(), grant_id))

    def use_grant(self, grant_id: int) -> None:
        self._exec("UPDATE standing_grants SET uses = uses + 1 WHERE id = ?", (grant_id,))
