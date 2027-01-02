"""API HTTP d'AI COMMANDER (v0.13) : la surface d'action du telephone.

Ce que c'est : une SECONDE surface, a cote du serveur de test local (app.py,
laisse intact). Elle expose le coeur reel — projets, taches, missions,
evaluations, couts — en JSON, derriere un jeton obligatoire sur chaque route
`/api/v1/*`.

Ce qu'elle ne fait pas, par construction. Ces verbes n'existent pas ici :
decider une autorisation, changer de mode, creer une autorisation permanente,
changer le budget, accepter ou refuser un plan, lever l'arret d'urgence,
lancer l'autopilot, ecrire dans la memoire. L'API peut restreindre et arreter,
jamais desserrer. Ce qui reste ainsi sur le serveur est liste dans
docs/API-HTTP.md.

La validation d'une tache EST exposee, parce que l'utilisateur la veut depuis
son telephone. Elle exige l'identifiant du livrable ET de l'evaluation
affiches : si un nouveau livrable est arrive entre-temps, le serveur refuse
(409) au lieu de valider ce que l'utilisateur n'a pas vu. Aucun `--force`.

Exposition : proxy public (Caddy ou nginx) qui termine TLS et relaie vers
127.0.0.1. L'API ecoute en boucle locale par defaut, et rien d'autre ne doit
etre derriere le proxy. Voir docs/API-HTTP.md.

Deux pieges du code, traites ici :
- `run_mission` peut bloquer 600 s : il tourne dans un job, pas dans la requete.
- sqlite3 n'est pas partage entre fils : chaque requete et chaque job ouvrent
  leur propre connexion, refermee aussitot.
"""
from ai_commander import __version__
import argparse
import json
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ai_commander.config import settings
from ai_commander.core.commander import Commander
from ai_commander.core.errors import (
    BudgetExceeded, CommanderError, DependencyError, MissionLimitError, PermissionDenied,
    PlanError, ProducerError, SandboxError, StopActive,
)
from ai_commander.core.models import MissionStatus, TaskStatus, ValidationStatus
from ai_commander.execution.command_gateway import CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.integrations.llm import make_client
from ai_commander.intelligence import planner
from ai_commander.intelligence.evaluation import VerificationEngine
from ai_commander.intelligence.reporting import build_bilan, render_bilan
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine
from ai_commander.producers.registry import ProducerRegistry

from . import serializers
from .auth import TokenStore
from .jobs import JobStore, JobWorker

VERSION = __version__   # une seule version pour tout le projet (ai_commander/__init__.py)
API_PREFIX = "/api/v1"
HOST = "127.0.0.1"                  # boucle locale : le proxy public est devant
DEFAULT_PORT = 8770
MAX_BODY_BYTES = 1024 * 1024        # 1 Mio : un livrable se lit, il ne s'envoie pas
MAX_TEXT = 2000
DEFAULT_LOG_LIMIT = 100
MAX_LOG_LIMIT = 500

# Statuts qu'un client peut demander. « validee » passe uniquement par la
# validation (avec preuve), « a_verifier »/« resultat_recu »/« a_corriger »
# sont poses par le moteur, jamais par un client.
CLIENT_TASK_STATUSES = {
    TaskStatus.A_PREPARER, TaskStatus.PRETE, TaskStatus.BLOQUEE, TaskStatus.ANNULEE,
}

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/favicon.ico": ("icon-192.png", "image/png"),
}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")

GET_ROUTES = [
    (r"^/api/v1/health$", "read", "get_health"),
    (r"^/api/v1/inbox$", "read", "get_inbox"),
    (r"^/api/v1/projects$", "read", "get_projects"),
    (r"^/api/v1/projects/(\d+)$", "read", "get_project"),
    (r"^/api/v1/projects/(\d+)/tasks$", "read", "get_project_tasks"),
    (r"^/api/v1/projects/(\d+)/tasks/(\d+)$", "read", "get_project_task"),
    (r"^/api/v1/projects/(\d+)/missions$", "read", "get_project_missions"),
    (r"^/api/v1/projects/(\d+)/cost$", "read", "get_project_cost"),
    (r"^/api/v1/projects/(\d+)/log$", "read", "get_project_log"),
    (r"^/api/v1/projects/(\d+)/bilan$", "read", "get_project_bilan"),
    (r"^/api/v1/projects/(\d+)/plan$", "read", "get_project_plan"),
    (r"^/api/v1/projects/(\d+)/authorizations$", "read", "get_project_authorizations"),
    (r"^/api/v1/projects/(\d+)/grants$", "read", "get_project_grants"),
    (r"^/api/v1/producers$", "read", "get_producers"),
    (r"^/api/v1/models$", "read", "get_models"),
    (r"^/api/v1/missions/(\d+)$", "read", "get_mission"),
    (r"^/api/v1/jobs$", "read", "get_jobs"),
    (r"^/api/v1/jobs/(\d+)$", "read", "get_job"),
]

POST_ROUTES = [
    (r"^/api/v1/projects$", "run", "post_project"),
    (r"^/api/v1/projects/(\d+)/objectives$", "run", "post_objective"),
    (r"^/api/v1/projects/(\d+)/constraints$", "run", "post_constraint"),
    (r"^/api/v1/projects/(\d+)/tasks$", "run", "post_task"),
    (r"^/api/v1/tasks/(\d+)/status$", "run", "post_task_status"),
    (r"^/api/v1/tasks/(\d+)/validate$", "run", "post_task_validate"),
    (r"^/api/v1/missions$", "run", "post_mission"),
    (r"^/api/v1/missions/(\d+)/run$", "run", "post_mission_run"),
    (r"^/api/v1/missions/(\d+)/evaluate$", "run", "post_mission_evaluate"),
    (r"^/api/v1/missions/(\d+)/correct$", "run", "post_mission_correct"),
    (r"^/api/v1/stop$", "run", "post_stop"),
    (r"^/api/v1/grants/(\d+)/revoke$", "run", "post_grant_revoke"),
    (r"^/api/v1/projects/(\d+)/model$", "run", "post_project_model"),
    (r"^/api/v1/tasks/(\d+)/model$", "run", "post_task_model"),
]


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def _not_found(message: str) -> ApiError:
    return ApiError(404, message)


def _entier(value, label: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(400, f"« {label} » doit etre un entier.") from None


def _text(value, label: str, max_len: int = MAX_TEXT, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(400, f"« {label} » doit etre un texte.")
    value = value.strip()
    if required and not value:
        raise ApiError(400, f"« {label} » est obligatoire.")
    if len(value) > max_len:
        raise ApiError(400, f"« {label} » trop long (max {max_len} caracteres).")
    return value


def _positive_int(value, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, f"« {label} » doit etre un entier.") from None
    if number <= 0:
        raise ApiError(400, f"« {label} » doit etre un entier positif.")
    return number


def _int_list(value, label: str) -> list[int]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ApiError(400, f"« {label} » doit etre une liste d'entiers.")
    return [_positive_int(v, label) for v in value]


@dataclass
class Session:
    store: ProjectStore
    commander: Commander
    registry: ProducerRegistry
    engine: MissionEngine


class Backend:
    """Ouvre une session courte par requete et execute les jobs dans leur propre connexion."""

    def __init__(self, db_path: str | Path, workspace: str | Path | None = None, llm_factory=None):
        self.db_path = str(db_path)
        if self.db_path == ":memory:":
            raise ValueError("L'API a besoin d'une base fichier (AI_COMMANDER_DB), pas de :memory:")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.workspace = str(workspace or settings.workspace_path())
        self.llm_factory = llm_factory or make_client
        self.tokens = TokenStore(self.db_path)
        self.tokens.ensure_schema()
        self.jobs = JobStore(self.db_path)
        self.jobs.ensure_schema()
        self.worker = JobWorker(self.db_path, {
            "mission_run": self.job_mission_run,
            "mission_evaluate": self.job_mission_evaluate,
        })

    def start(self) -> None:
        self.jobs.fail_interrupted()
        self.worker.start()

    def stop(self) -> None:
        self.worker.stop()

    @contextmanager
    def session(self):
        store = ProjectStore(self.db_path)
        try:
            commander = Commander(store)
            registry = ProducerRegistry(store, llm_factory=self.llm_factory)
            yield Session(store, commander, registry, MissionEngine(commander, registry))
        finally:
            store.close()

    # ---- jobs : chacun ouvre sa session, aucun objet de base ne traverse un fil
    def job_mission_run(self, payload: dict) -> dict:
        mission_id = int(payload["mission_id"])
        with self.session() as s:
            deliverable = s.engine.run_mission(mission_id)
            mission = s.store.get_mission(mission_id)
            return {"mission_id": mission_id, "livrable_id": deliverable.id,
                    "version": deliverable.version, "statut_mission": mission.status.value,
                    "message": "Livrable recu. Il n'est PAS verifie : lance l'evaluation."}

    def job_mission_evaluate(self, payload: dict) -> dict:
        mission_id = int(payload["mission_id"])
        with self.session() as s:
            gateway = CommandGateway(s.commander, Sandbox(self.workspace))
            verifier = VerificationEngine(s.commander, gateway)
            result = verifier.evaluate(mission_id)
            return {"mission_id": mission_id, "evaluation_id": result.id,
                    "statut": result.status.value,
                    "manques": len(serializers.manques(result.report)),
                    "message": "Controles termines. La validation reste ta decision."}


class ApiHandler(BaseHTTPRequestHandler):
    server_version = f"AICommanderAPI/{VERSION}"
    protocol_version = "HTTP/1.1"
    backend: Backend = None      # injecte par make_api_server
    timeout = 30

    # ---- plomberie
    def log_message(self, fmt, *args):
        print(f"[api] {self.command} {urlparse(self.path).path}")

    def _send(self, status: int, body: bytes, content_type: str, headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: dict, headers: dict | None = None):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", headers)

    def _read_body(self) -> dict:
        raw_length = self.headers.get("Content-Length") or 0
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ApiError(400, "En-tete Content-Length invalide.") from None
        if length < 0:
            self.close_connection = True
            raise ApiError(400, "En-tete Content-Length invalide.")
        if length > MAX_BODY_BYTES:
            self.close_connection = True      # corps non lu : on ne reutilise pas la connexion
            raise ApiError(413, f"Corps trop gros : limite {MAX_BODY_BYTES // 1024} Kio.")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ApiError(400, "JSON invalide.") from None
        if not isinstance(data, dict):
            raise ApiError(400, "Le corps doit etre un objet JSON.")
        return data

    def _authenticate(self):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ApiError(401, "Jeton manquant : en-tete « Authorization: Bearer <jeton> ».",
                           code="jeton_absent")
        token = self.backend.tokens.authenticate(header[len("Bearer "):].strip())
        if token is None:
            raise ApiError(401, "Jeton invalide ou revoque.", code="jeton_invalide")
        return token

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method: str):
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        try:
            if method == "GET" and path in STATIC_FILES:
                return self._serve_static(path)
            if not path.startswith(API_PREFIX):
                raise ApiError(404, "Adresse inconnue.")
            # Le corps est lu avant l'authentification : sur HTTP/1.1, un corps
            # non consomme desynchroniserait la connexion suivante.
            body = self._read_body() if method == "POST" else {}
            token = self._authenticate()
            routes = GET_ROUTES if method == "GET" else POST_ROUTES
            for pattern, scope, name in routes:
                match = re.match(pattern, path)
                if match is None:
                    continue
                if not token.allows(scope):
                    raise ApiError(403, f"Jeton sans le scope « {scope} ».", code="scope_refuse")
                query = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
                status, payload = getattr(self, name)(match, body, query)
                return self._json(status, payload)
            raise ApiError(404, "Adresse inconnue.")
        except ApiError as exc:
            headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
            self._json(exc.status, {"erreur": exc.message, "code": exc.code} if exc.code
                       else {"erreur": exc.message}, headers)
        except PermissionDenied as exc:
            self._json(403, {"erreur": str(exc), "code": "permission_refusee"})
        except (StopActive, BudgetExceeded, MissionLimitError, DependencyError) as exc:
            self._json(409, {"erreur": str(exc), "code": "etat_refuse"})
        except (ValueError, PlanError, SandboxError) as exc:
            self._json(400, {"erreur": str(exc)})
        except ProducerError as exc:
            self._json(502, {"erreur": str(exc)})
        except CommanderError as exc:
            self._json(400, {"erreur": str(exc)})
        except Exception:
            self._json(500, {"erreur": "Erreur interne de l'API."})

    def _serve_static(self, path: str):
        filename, content_type = STATIC_FILES[path]
        target = STATIC_DIR / filename
        if not target.is_file():
            raise ApiError(404, "Fichier absent du paquet (coquille de l'application).")
        body = target.read_bytes()
        headers = {"Content-Security-Policy": CSP} if content_type.startswith("text/html") else None
        if filename == "sw.js":
            headers = {"Service-Worker-Allowed": "/"}
        self._send(200, body, content_type, headers)

    # ---- helpers de lecture
    @staticmethod
    def _project(store, project_id: int):
        project = store.get_project(project_id)
        if project is None:
            raise _not_found(f"Projet {project_id} introuvable.")
        return project

    def _idempotency_key(self, body: dict) -> str | None:
        key = self.headers.get("Idempotency-Key") or body.get("cle_idempotence")
        if key is None:
            return None
        key = str(key).strip()
        if not key or len(key) > 120:
            raise ApiError(400, "Cle d'idempotence invalide (1 a 120 caracteres).")
        return key

    def _enqueue(self, kind: str, payload: dict, key: str | None) -> tuple[int, dict]:
        job, created = self.backend.jobs.create(kind, payload, key)
        if not created and (job.kind != kind or job.payload != payload):
            raise ApiError(409, "Cle d'idempotence deja utilisee pour un autre travail.",
                           code="idempotence")
        status = 202 if created else 200
        return status, {"job": serializers.job(job), "deja_vu": not created}

    def _replay(self, kind: str, payload: dict, key: str | None):
        """Une requete rejouee rend le job d'origine, sans repasser par les controles d'etat.

        C'est le point qui evite une seconde mission facturee quand le reseau mobile
        rejoue la requete apres une coupure.
        """
        if not key:
            return None
        existing = self.backend.jobs.by_key(key)
        if existing is None:
            return None
        if existing.kind != kind or existing.payload != payload:
            raise ApiError(409, "Cle d'idempotence deja utilisee pour un autre travail.",
                           code="idempotence")
        return 200, {"job": serializers.job(existing), "deja_vu": True}

    # ---- lecture
    def get_health(self, match, body, query):
        with self.backend.session() as s:
            stopped = s.commander.is_stopped()
        return 200, {"statut": "ok", "service": "ai-commander", "version": VERSION,
                     "arret_urgence": stopped, "jobs_actifs": self.backend.jobs.count_active(),
                     "exposition": "proxy public (TLS terminé devant l'API)"}

    def get_inbox(self, match, body, query):
        with self.backend.session() as s:
            items = []
            for project in s.store.list_projects():
                for task in s.store.list_tasks(project.id):
                    if task.status == TaskStatus.A_VERIFIER:
                        items.append(serializers.inbox_item(s.store, project, task))
        return 200, {"file": items, "total": len(items),
                     "note": "Meme file que la ligne de commande : elle vient de la base, pas d'ici."}

    def get_projects(self, match, body, query):
        with self.backend.session() as s:
            stopped = s.commander.is_stopped()
            projects = []
            for project in s.store.list_projects():
                tasks = s.store.list_tasks(project.id)
                by_status: dict[str, int] = {}
                for task in tasks:
                    by_status[task.status.value] = by_status.get(task.status.value, 0) + 1
                data = serializers.project(project)
                data.update({"taches": len(tasks), "par_statut": by_status,
                             "a_valider": by_status.get(TaskStatus.A_VERIFIER.value, 0),
                             "depense": s.store.total_spent(project.id),
                             "mode": s.commander.get_mode(project.id)})
                projects.append(data)
        return 200, {"projets": projects, "arret_urgence": stopped}

    def get_project(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            project = self._project(s.store, project_id)
            tasks = s.store.list_tasks(project_id)
            try:
                planner.load_pending_plan(s.commander, project_id)
                plan_pending = True
            except PlanError:
                plan_pending = False
            payload = {
                "projet": serializers.project(project),
                "mode": s.commander.get_mode(project_id),
                "arret_urgence": s.commander.is_stopped(),
                "budget": project.budget,
                "depense": s.store.total_spent(project_id),
                "objectifs": s.store.list_objectives(project_id),
                "contraintes": s.store.list_constraints(project_id),
                "taches": [serializers.task_state(s.store, t) for t in tasks],
                "missions": [serializers.mission_state(s.store, m)
                             for m in s.store.list_missions(project_id)],
                "autorisations": [serializers.authorization(a)
                                  for a in s.store.list_authorizations(project_id)],
                "autorisations_permanentes": [serializers.grant(g)
                                              for g in s.store.list_grants(project_id)],
                "plan_en_attente": plan_pending,
                "producteurs": [serializers.producer(p) for p in s.store.list_producers()],
            }
        return 200, payload

    def get_project_tasks(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            tasks = [serializers.task_state(s.store, t) for t in s.store.list_tasks(project_id)]
        return 200, {"taches": tasks}

    def get_project_task(self, match, body, query):
        project_id, task_id = int(match.group(1)), int(match.group(2))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            task = s.store.get_task(task_id)
            if task is None or task.project_id != project_id:
                raise _not_found(f"Tache {task_id} introuvable dans le projet {project_id}.")
            data = serializers.task_state(s.store, task)
            mission = s.store.latest_mission_for_task(task_id)
            if mission is not None:
                data["livrables"] = [serializers.deliverable(d, contenu=False)
                                     for d in s.store.list_deliverables(mission.id)]
                data["evaluations"] = [serializers.evaluation(e)
                                       for e in s.store.list_evaluations_for_mission(mission.id)]
        return 200, {"tache": data}

    def get_project_missions(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            missions = [serializers.mission_state(s.store, m)
                        for m in s.store.list_missions(project_id)]
        return 200, {"missions": missions}

    def get_models(self, match, body, query):
        """Catalogue et modele effectif. `?projet_id=` et `?tache_id=` precisent la cible."""
        projet_id = _entier(query.get("projet_id"), "projet_id")
        tache_id = _entier(query.get("tache_id"), "tache_id")
        with self.backend.session() as s:
            if tache_id is not None:
                tache = s.store.get_task(tache_id)
                if tache is None:
                    raise _not_found(f"Tache {tache_id} introuvable.")
                projet_id = tache.project_id
            if projet_id is not None:
                self._project(s.store, projet_id)
            payload = serializers.catalogue_modeles(s.store, projet_id, tache_id)
        return 200, payload

    def post_project_model(self, match, body, query):
        """Choisit le modele d'un projet. Journalise, et renvoie le prix du modele choisi."""
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            return 200, self._choisir(s, body, project_id, None)

    def post_task_model(self, match, body, query):
        """Choisit le modele d'une tache : il l'emporte sur le projet."""
        task_id = int(match.group(1))
        with self.backend.session() as s:
            tache = s.store.get_task(task_id)
            if tache is None:
                raise _not_found(f"Tache {task_id} introuvable.")
            return 200, self._choisir(s, body, None, task_id)

    @staticmethod
    def _choisir(session, body: dict, project_id: int | None, task_id: int | None) -> dict:
        """Choix commun aux deux routes : corps {"modele": "<id>"} ou {"modele": null} pour retirer.

        Ce n'est pas un contournement d'autorisation : c'est de la configuration. Le modele
        choisi ne change ni le mode, ni les permissions, ni la regle du cout inconnu ; son prix
        est renvoye pour etre visible, et le choix est journalise comme les autres reglages.
        """
        modele = body.get("modele")
        if modele in (None, ""):
            if task_id is not None:
                session.commander.clear_model_for_task(task_id)
            else:
                session.commander.clear_model_for_project(project_id)
            etat = serializers.catalogue_modeles(session.store, project_id, task_id)
            return {"choix": None, "effectif": etat["effectif"]}
        if not isinstance(modele, str):
            raise ApiError(400, "« modele » doit etre un identifiant, ou null pour retirer le choix.")
        if task_id is not None:
            fournisseur, identifiant = session.commander.choose_model_for_task(task_id, modele)
        else:
            fournisseur, identifiant = session.commander.choose_model_for_project(project_id, modele)
        etat = serializers.catalogue_modeles(session.store, project_id, task_id)
        return {"choix": serializers.modele(session.store, identifiant, fournisseur, choisi=True),
                "effectif": etat["effectif"]}

    def get_project_cost(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            project = self._project(s.store, project_id)
            payload = {
                "budget": project.budget,
                "depense": s.store.total_spent(project_id),
                "par_producteur": s.store.usage_by_producer(project_id),
                "producteurs": [dict(serializers.producer(p),
                                     stats=s.store.producer_stats(p.id))
                                for p in s.store.list_producers()],
            }
        return 200, payload

    def get_project_log(self, match, body, query):
        project_id = int(match.group(1))
        try:
            limit = int(query.get("limite", DEFAULT_LOG_LIMIT))
        except ValueError:
            raise ApiError(400, "« limite » doit etre un entier.") from None
        limit = max(1, min(limit, MAX_LOG_LIMIT))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            events = s.store.list_events(project_id)
        return 200, {"evenements": [serializers.event(e) for e in events[-limit:]],
                     "total": len(events)}

    def get_project_bilan(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            bilan = build_bilan(s.commander, project_id)
        return 200, {"bilan": bilan, "texte": render_bilan(bilan)}

    def get_project_plan(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            try:
                plan = planner.load_pending_plan(s.commander, project_id)
            except PlanError:
                return 200, {"plan": None, "texte": None, "note": "Aucun plan en attente."}
        return 200, {"plan": {"strategie": plan.strategy, "risques": plan.risks,
                              "taches": [{"titre": t.title, "criteres": t.criteria,
                                          "depend_de": t.depends_on} for t in plan.tasks]},
                     "texte": planner.render_plan(plan),
                     "note": "Lecture seule : accepter ou refuser un plan reste sur le serveur."}

    def get_project_authorizations(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            items = [serializers.authorization(a) for a in s.store.list_authorizations(project_id)]
        return 200, {"autorisations": items,
                     "note": "Decider une autorisation reste sur le serveur (commander auth-decide)."}

    def get_project_grants(self, match, body, query):
        project_id = int(match.group(1))
        with self.backend.session() as s:
            self._project(s.store, project_id)
            items = [serializers.grant(g) for g in s.store.list_grants(project_id, active_only=False)]
        return 200, {"autorisations_permanentes": items}

    def get_producers(self, match, body, query):
        with self.backend.session() as s:
            items = [serializers.producer(p) for p in s.store.list_producers()]
        return 200, {"producteurs": items}

    def get_mission(self, match, body, query):
        mission_id = int(match.group(1))
        with self.backend.session() as s:
            mission = s.store.get_mission(mission_id)
            if mission is None:
                raise _not_found(f"Mission {mission_id} introuvable.")
            task = s.store.get_task(mission.task_id)
            deliverable = s.store.latest_deliverable(mission_id)
            payload = {
                "mission": dict(serializers.mission(mission), brief=mission.brief),
                "tache": serializers.task(task) if task else None,
                "livrable": serializers.deliverable(deliverable) if deliverable else None,
                "livrables": [serializers.deliverable(d, contenu=False)
                              for d in s.store.list_deliverables(mission_id)],
                "evaluations": [serializers.evaluation(e)
                                for e in s.store.list_evaluations_for_mission(mission_id)],
            }
        return 200, payload

    def get_jobs(self, match, body, query):
        try:
            limit = int(query.get("limite", 20))
        except ValueError:
            raise ApiError(400, "« limite » doit etre un entier.") from None
        limit = max(1, min(limit, 100))
        return 200, {"jobs": [serializers.job(j) for j in self.backend.jobs.list(limit)]}

    def get_job(self, match, body, query):
        job = self.backend.jobs.get(int(match.group(1)))
        if job is None:
            raise _not_found("Job introuvable.")
        return 200, {"job": serializers.job(job)}

    # ---- ecriture (scope « run »)
    def post_project(self, match, body, query):
        name = _text(body.get("nom") or body.get("name"), "nom", 120)
        description = _text(body.get("description"), "description", MAX_TEXT, required=False)
        with self.backend.session() as s:
            project = s.commander.create_project(name, description)
        return 201, {"projet": serializers.project(project)}

    def post_objective(self, match, body, query):
        project_id = int(match.group(1))
        text = _text(body.get("texte") or body.get("text"), "texte")
        with self.backend.session() as s:
            self._project(s.store, project_id)
            s.commander.add_objective(project_id, text)
        return 201, {"objectif": text}

    def post_constraint(self, match, body, query):
        project_id = int(match.group(1))
        text = _text(body.get("texte") or body.get("text"), "texte")
        with self.backend.session() as s:
            self._project(s.store, project_id)
            s.commander.add_constraint(project_id, text)
        return 201, {"contrainte": text}

    def post_task(self, match, body, query):
        project_id = int(match.group(1))
        title = _text(body.get("titre") or body.get("title"), "titre", 120)
        criteria = _text(body.get("criteres"), "criteres", MAX_TEXT, required=False)
        depends_on = _int_list(body.get("prerequis"), "prerequis")
        with self.backend.session() as s:
            self._project(s.store, project_id)
            task = s.commander.add_task(project_id, title, criteria, depends_on)
            data = serializers.task_state(s.store, task)
        return 201, {"tache": data}

    def post_task_status(self, match, body, query):
        task_id = int(match.group(1))
        raw = _text(body.get("statut"), "statut", 40)
        try:
            status = TaskStatus(raw)
        except ValueError:
            raise ApiError(400, f"Statut inconnu : {raw}.") from None
        if status not in CLIENT_TASK_STATUSES:
            raise ApiError(403, f"Statut « {raw} » refuse depuis l'API : il est pose par le moteur "
                                f"ou par la validation. Statuts acceptes : "
                                f"{', '.join(sorted(s.value for s in CLIENT_TASK_STATUSES))}.",
                           code="statut_refuse")
        with self.backend.session() as s:
            task = s.commander.set_task_status(task_id, status)
            data = serializers.task_state(s.store, task)
        return 200, {"tache": data}

    def post_task_validate(self, match, body, query):
        task_id = int(match.group(1))
        if body.get("confirme") is not True:
            raise ApiError(400, "Validation refusee : envoie « confirme: true » apres avoir lu "
                                "le livrable et ses manques.", code="confirmation_absente")
        deliverable_id = _positive_int(body.get("livrable_id"), "livrable_id")
        evaluation_id = _positive_int(body.get("evaluation_id"), "evaluation_id")
        with self.backend.session() as s:
            task = s.store.get_task(task_id)
            if task is None:
                raise _not_found(f"Tache {task_id} introuvable.")
            mission = s.store.latest_mission_for_task(task_id)
            deliverable = s.store.latest_deliverable(mission.id) if mission else None
            evaluation = s.store.latest_evaluation_for_mission(mission.id) if mission else None
            if deliverable is None:
                raise ApiError(409, "Aucun livrable a valider pour cette tache.", code="sans_livrable")
            if deliverable.id != deliverable_id:
                raise ApiError(409, f"Le livrable a change depuis l'affichage "
                                    f"(affiche {deliverable_id}, actuel {deliverable.id}). "
                                    "Recharge la file.", code="livrable_change")
            if evaluation is None:
                raise ApiError(409, "Aucune evaluation pour ce livrable : lance l'evaluation d'abord.",
                               code="sans_evaluation")
            if evaluation.id != evaluation_id:
                raise ApiError(409, f"L'evaluation a change depuis l'affichage "
                                    f"(affichee {evaluation_id}, actuelle {evaluation.id}). "
                                    "Recharge la file.", code="evaluation_changee")
            if evaluation.status == ValidationStatus.ECHEC:
                raise ApiError(409, "Evaluation en echec : prepare une correction avant de valider. "
                                    "Une validation forcee reste possible depuis le serveur (--force).",
                               code="evaluation_en_echec")
            updated = s.commander.validate_task(task_id)
        return 200, {"tache": serializers.task(updated),
                     "livrable_id": deliverable.id, "evaluation_id": evaluation.id,
                     "message": "Tache validee par l'utilisateur."}

    def post_mission(self, match, body, query):
        task_id = _positive_int(body.get("tache_id") or body.get("task_id"), "tache_id")
        producer_name = _text(body.get("producteur"), "producteur", 80)
        with self.backend.session() as s:
            mission = s.engine.create_mission(task_id, producer_name)
        return 201, {"mission": serializers.mission(mission)}

    def post_mission_run(self, match, body, query):
        mission_id = int(match.group(1))
        key = self._idempotency_key(body)
        payload = {"mission_id": mission_id}
        rejoue = self._replay("mission_run", payload, key)
        if rejoue is not None:
            return rejoue[0], dict(rejoue[1], message="Requete rejouee : meme job, aucun second envoi.")
        with self.backend.session() as s:
            mission = s.store.get_mission(mission_id)
            if mission is None:
                raise _not_found(f"Mission {mission_id} introuvable.")
            if mission.status not in (MissionStatus.PRETE, MissionStatus.ERREUR):
                raise ApiError(409, f"La mission #{mission_id} ne peut pas etre envoyee "
                                    f"(etat : {mission.status.value}).", code="etat_refuse")
        status, payload_out = self._enqueue("mission_run", payload, key)
        return status, dict(payload_out, message="Envoi mis en file : l'API ne bloque pas 600 s.")

    def post_mission_evaluate(self, match, body, query):
        mission_id = int(match.group(1))
        key = self._idempotency_key(body)
        payload = {"mission_id": mission_id}
        rejoue = self._replay("mission_evaluate", payload, key)
        if rejoue is not None:
            return rejoue[0], dict(rejoue[1], message="Requete rejouee : meme job.")
        with self.backend.session() as s:
            mission = s.store.get_mission(mission_id)
            if mission is None:
                raise _not_found(f"Mission {mission_id} introuvable.")
            if s.store.latest_deliverable(mission_id) is None:
                raise ApiError(409, f"La mission #{mission_id} n'a pas encore de livrable.",
                               code="sans_livrable")
        status, payload_out = self._enqueue("mission_evaluate", payload, key)
        return status, dict(payload_out, message="Evaluation mise en file.")

    def post_mission_correct(self, match, body, query):
        mission_id = int(match.group(1))
        with self.backend.session() as s:
            mission = s.engine.prepare_correction(mission_id)
        return 200, {"mission": serializers.mission(mission),
                     "message": "Correction preparee a partir des ecarts observes."}

    def post_stop(self, match, body, query):
        with self.backend.session() as s:
            s.commander.set_stopped(True)
        return 200, {"arret_urgence": True,
                     "message": "Arret d'urgence actif. La reprise reste sur le serveur (commander resume)."}

    def post_grant_revoke(self, match, body, query):
        grant_id = int(match.group(1))
        with self.backend.session() as s:
            grant = s.store.get_grant(grant_id)
            if grant is None:
                raise _not_found(f"Autorisation permanente {grant_id} introuvable.")
            s.commander.revoke_grant(grant_id)
        return 200, {"id": grant_id, "revoque": True,
                     "message": "Autorisation permanente revoquee (l'API peut restreindre)."}


def make_api_server(port: int = DEFAULT_PORT, host: str = HOST, db_path: str | Path | None = None,
                    workspace: str | Path | None = None, llm_factory=None,
                    start_worker: bool = True) -> ThreadingHTTPServer:
    backend = Backend(db_path or settings.db_path(), workspace=workspace, llm_factory=llm_factory)
    if start_worker:
        backend.start()
    handler = type("BoundApiHandler", (ApiHandler,), {"backend": backend})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    server.backend = backend
    return server


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=None, help="base SQLite (defaut : AI_COMMANDER_DB)")

    parser = argparse.ArgumentParser(prog="ai-commander-api",
                                     description="AI COMMANDER - API HTTP (proxy public devant)")
    sub = parser.add_subparsers(dest="cmd")

    serve = sub.add_parser("serve", parents=[common], help="demarrer l'API")
    serve.add_argument("--port", type=int,
                       default=int(os.environ.get("AI_COMMANDER_API_PORT", DEFAULT_PORT)))
    serve.add_argument("--host", default=HOST,
                       help="127.0.0.1 par defaut : le proxy public relaie vers cette adresse")
    serve.add_argument("--workspace", default=None, help="dossier d'execution du bac a sable")

    create = sub.add_parser("token-create", parents=[common], help="creer un jeton (affiche une seule fois)")
    create.add_argument("--name", required=True, help="nom du jeton (ex. « telephone »)")
    create.add_argument("--scope", default="read,run", help="scopes separes par virgule : read, run")

    sub.add_parser("token-list", parents=[common], help="lister les jetons (sans secret)")

    revoke = sub.add_parser("token-revoke", parents=[common], help="revoquer un jeton")
    revoke.add_argument("--id", type=int, required=True)

    return parser


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["serve"]
    elif argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = ["serve"] + argv
    args = _build_parser().parse_args(argv)
    db_path = args.db or settings.db_path()

    if args.cmd == "token-create":
        store = TokenStore(db_path)
        store.ensure_schema()
        entry, token = store.create(args.name, args.scope)
        print(f"Jeton #{entry.id} « {entry.name} » cree, scopes : {', '.join(entry.scopes)}.")
        print(f"JETON (affiche une seule fois, garde-le) : {token}")
        print("Le serveur ne garde que son empreinte : il ne peut pas te le redonner.")
        return 0
    if args.cmd == "token-list":
        store = TokenStore(db_path)
        store.ensure_schema()
        for entry in store.list():
            etat = "revoque" if entry.revoked_at else "actif"
            print(f"#{entry.id}  {entry.name}  {entry.prefix}…  [{', '.join(entry.scopes)}]  {etat}  "
                  f"cree {entry.created_at}  derniere utilisation {entry.last_used_at or 'jamais'}")
        return 0
    if args.cmd == "token-revoke":
        store = TokenStore(db_path)
        store.ensure_schema()
        if not store.revoke(args.id):
            print(f"Aucun jeton actif #{args.id}.", file=sys.stderr)
            return 1
        print(f"Jeton #{args.id} revoque.")
        return 0

    server = make_api_server(port=args.port, host=args.host, db_path=db_path,
                             workspace=args.workspace)
    host, port = server.server_address[0], server.server_address[1]
    print(f"AI COMMANDER API v{VERSION} sur http://{host}:{port}/ (jeton obligatoire sur /api/v1/*)")
    if host not in ("127.0.0.1", "::1", "localhost"):
        print("ATTENTION : l'API ecoute hors boucle locale. Elle parle HTTP en clair : "
              "le TLS doit etre termine par un proxy devant elle.")
    print("Ctrl+C pour arreter.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArret propre.")
    finally:
        server.backend.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
