"""Memoire intelligente (prompt « Consolidation », section 5).

Categories (scope) : session, projet, preferences, strategique, documentaire, contexte.
Chaque element garde sa provenance, sa fiabilite (verifie / hypothese / obsolete), sa date,
une expiration eventuelle. Le service evite les doublons, remplace les informations
depassees (avec trace), applique des plafonds par categorie, refuse les secrets, et
laisse l'utilisateur consulter, corriger et supprimer.

Limites assumees : le rappel combine mots communs, projet, recence et fiabilite (pas
d'embeddings : aucune dependance) ; l'archivage ne produit pas de resume automatique.
"""
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Callable

from ai_commander.core.errors import MemoryRefused
from ai_commander.core.models import MemoryItem, MissionStatus
from ai_commander.memory.project_store import ProjectStore

SCOPES = ("session", "projet", "preferences", "strategique", "documentaire", "contexte")
RELIABILITY = ("verifie", "hypothese", "obsolete")

# Plafonds par categorie (et par projet pour « projet »).
LIMITS = {"session": 50, "contexte": 20, "preferences": 50, "strategique": 300, "projet": 500, "documentaire": 300}
DEFAULT_TTL_HOURS = {"session": 24, "contexte": 4, "preferences": 24 * 30}
MAX_CONTEXT_TTL_HOURS = 24
MAX_CONTENT = 2000

SECRET_PATTERNS = [
    r"sk-[A-Za-z0-9_-]{16,}",
    r"AIza[0-9A-Za-z_-]{20,}",
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b[A-Fa-f0-9]{40,}\b",
    r"(?i)\b(api[_ -]?key|apikey|secret|token|password|passwd|mot de passe)\b\s*[:=]\s*\S+",
]
_STOP = {
    "les", "des", "une", "dans", "pour", "avec", "sans", "que", "qui", "est", "sont", "pas", "plus", "sur",
    "par", "aux", "ces", "ses", "mes", "tes", "nos", "vos", "leur", "leurs", "elle", "ils", "elles", "nous",
    "vous", "mais", "donc", "car", "ont", "etre", "avoir", "fait", "cette", "cela", "ceci", "the", "and",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", _norm(text)) if t not in _STOP}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class MemoryService:
    def __init__(self, store: ProjectStore, clock: Callable[[], datetime] = _utcnow):
        self.store = store
        self.clock = clock

    # ---------------------------------------------------------------- validation
    def _check_content(self, content: str) -> str:
        content = (content or "").strip()
        if not content:
            raise MemoryRefused("Contenu vide")
        if len(content) > MAX_CONTENT:
            raise MemoryRefused(
                f"Contenu trop long ({len(content)} > {MAX_CONTENT}) : conserve une reference et un resume utile, "
                "pas le document entier"
            )
        for pattern in SECRET_PATTERNS:
            if re.search(pattern, content):
                raise MemoryRefused(
                    "Ce contenu ressemble a un secret (cle, mot de passe, jeton) : la memoire n'en stocke jamais"
                )
        return content

    def _is_expired(self, item: MemoryItem) -> bool:
        return item.expires_at is not None and _parse(item.expires_at) <= self.clock()

    def _is_active(self, item: MemoryItem) -> bool:
        return not item.archived and item.reliability != "obsolete" and not self._is_expired(item)

    # ---------------------------------------------------------------- ecriture
    def remember(self, scope: str, content: str, project_id: int | None = None, kind: str = "note",
                 topic: str | None = None, source: str = "utilisateur", reliability: str = "hypothese",
                 ttl_hours: float | None = None, durable: bool = False) -> tuple[MemoryItem, bool]:
        """Memorise un element. Retourne (element, cree) ; cree=False si un doublon existait."""
        if scope not in SCOPES:
            raise ValueError(f"Categorie inconnue : {scope} (disponibles : {', '.join(SCOPES)})")
        if reliability not in ("verifie", "hypothese"):
            raise ValueError("La fiabilite initiale est « verifie » ou « hypothese »")
        if ttl_hours is not None and ttl_hours <= 0:
            raise ValueError("La duree de conservation doit etre positive")
        content = self._check_content(content)
        if project_id is not None and self.store.get_project(project_id) is None:
            raise ValueError(f"Projet {project_id} introuvable")
        self.purge_expired()

        if scope == "contexte":
            if durable:
                raise MemoryRefused("Le contexte emotionnel ne peut jamais etre conserve durablement")
            ttl = min(ttl_hours or DEFAULT_TTL_HOURS["contexte"], MAX_CONTEXT_TTL_HOURS)
        elif scope == "session":
            ttl = ttl_hours or DEFAULT_TTL_HOURS["session"]
        elif scope == "preferences":
            ttl = None if durable else (ttl_hours or DEFAULT_TTL_HOURS["preferences"])
        else:
            ttl = ttl_hours
        now = self.clock()
        expires = (now + timedelta(hours=ttl)).isoformat(timespec="seconds") if ttl else None

        normalized = " ".join(_norm(content).split())
        active = [i for i in self.store.list_memory_items(scope, project_id, only_project=True) if self._is_active(i)]
        for existing in active:
            if " ".join(_norm(existing.content).split()) == normalized:
                fields = {"updated_at": now.isoformat(timespec="seconds")}
                if reliability == "verifie" and existing.reliability != "verifie":
                    fields["reliability"] = "verifie"
                self.store.update_memory_item(existing.id, **fields)
                return self.store.get_memory_item(existing.id), False

        supersedes = None
        if topic:
            for old in active:
                if old.topic == topic and old.content != content:
                    if old.reliability == "verifie" and reliability != "verifie":
                        continue  # on ne remplace pas une information verifiee par une hypothese : conflit signale
                    self.store.update_memory_item(old.id, reliability="obsolete",
                                                  updated_at=now.isoformat(timespec="seconds"))
                    supersedes = old.id
        item_id = self.store.add_memory_item(
            scope, project_id, kind, topic, content, source, reliability, expires, supersedes,
            now=now.isoformat(timespec="seconds"),
        )
        self.store.log_event(project_id, "memoire_ajoutee", f"{scope} #{item_id} ({kind})")
        self.enforce_limits(scope, project_id)
        return self.store.get_memory_item(item_id) or self.store.get_memory_item(item_id), True

    def correct(self, item_id: int, new_content: str, reliability: str | None = None) -> MemoryItem:
        item = self._get(item_id)
        content = self._check_content(new_content)
        if reliability is not None and reliability not in RELIABILITY:
            raise ValueError(f"Fiabilite inconnue : {reliability}")
        fields = {"content": content, "updated_at": self.clock().isoformat(timespec="seconds")}
        if reliability is not None:
            fields["reliability"] = reliability
        self.store.update_memory_item(item_id, **fields)
        self.store.log_event(item.project_id, "memoire_corrigee", f"{item.scope} #{item_id}")
        return self._get(item_id)

    def mark_obsolete(self, item_id: int, superseded_by: int | None = None) -> MemoryItem:
        item = self._get(item_id)
        fields = {"reliability": "obsolete", "updated_at": self.clock().isoformat(timespec="seconds")}
        self.store.update_memory_item(item_id, **fields)
        if superseded_by is not None:
            self._get(superseded_by)
            self.store.update_memory_item(superseded_by, supersedes=item_id)
        self.store.log_event(item.project_id, "memoire_obsolete", f"{item.scope} #{item_id}")
        return self._get(item_id)

    def delete(self, item_id: int) -> None:
        item = self._get(item_id)
        self.store.delete_memory_item(item_id)
        self.store.log_event(item.project_id, "memoire_supprimee", f"{item.scope} #{item_id}")  # sans le contenu

    def _get(self, item_id: int) -> MemoryItem:
        item = self.store.get_memory_item(item_id)
        if item is None:
            raise ValueError(f"Element de memoire {item_id} introuvable")
        return item

    def get(self, item_id: int) -> MemoryItem:
        return self._get(item_id)

    # ---------------------------------------------------------------- consultation
    def list_items(self, scope: str | None = None, project_id: int | None = None,
                   include_inactive: bool = False) -> list[MemoryItem]:
        items = self.store.list_memory_items(scope, project_id)
        return items if include_inactive else [i for i in items if self._is_active(i)]

    def recall(self, query: str = "", project_id: int | None = None, scopes: tuple[str, ...] | None = None,
               limit: int = 5, require_match: bool = False) -> list[tuple[MemoryItem, float]]:
        """Elements utiles au contexte : mots communs + projet + recence + fiabilite.

        require_match=True (recherche explicite par mots) : seuls les elements qui partagent au moins
        la moitie des mots significatifs de la requete sont retournes (v0.6 : un seul mot commun,
        ex. « defaut », ramenait des hors-sujet). Par defaut, le contexte du projet suffit
        (usage du planificateur).
        """
        wanted = scopes or tuple(s for s in SCOPES if s != "contexte")
        q = _tokens(query)
        now = self.clock()
        scored = []
        for item in self.store.list_memory_items(None, project_id):
            if item.scope not in wanted or not self._is_active(item):
                continue
            lex = len(q & _tokens(item.content + " " + (item.topic or ""))) / len(q) if q else 0.0
            if require_match and q and lex < 0.5:
                continue
            same_project = 1.0 if (project_id is not None and item.project_id == project_id) else 0.0
            age_days = max(0.0, (now - _parse(item.updated_at)).total_seconds() / 86400)
            recency = 0.5 ** (age_days / 30)
            score = 0.5 * lex + 0.25 * same_project + 0.15 * recency + 0.10 * (1.0 if item.reliability == "verifie" else 0.0)
            if score >= 0.2:
                scored.append((item, round(score, 3)))
        scored.sort(key=lambda x: (x[1], x[0].updated_at), reverse=True)
        return scored[:limit]

    def conflicts(self, project_id: int | None = None) -> list[list[MemoryItem]]:
        """Elements actifs de meme sujet mais de contenu different (a arbitrer par l'utilisateur)."""
        groups: dict[tuple, list[MemoryItem]] = {}
        for item in self.list_items(project_id=project_id):
            if item.topic:
                groups.setdefault((item.scope, item.project_id, item.topic), []).append(item)
        return [g for g in groups.values() if len(g) > 1]

    # ---------------------------------------------------------------- entretien
    def purge_expired(self) -> dict:
        """Supprime les elements temporaires expires (session, contexte) ; archive les autres."""
        deleted = archived = 0
        for item in self.store.list_memory_items():
            if item.archived or not self._is_expired(item):
                continue
            if item.scope in ("session", "contexte"):
                self.store.delete_memory_item(item.id)
                deleted += 1
            else:
                self.store.update_memory_item(item.id, archived=1)
                archived += 1
        return {"supprimes": deleted, "archives": archived}

    def enforce_limits(self, scope: str, project_id: int | None) -> int:
        """Plafond par categorie : surplus supprime (session, contexte) ou archive (autres), non verifie d'abord."""
        cap = LIMITS[scope]
        items = [i for i in self.store.list_memory_items(scope, project_id, only_project=(scope == "projet"))
                 if not i.archived and self._is_active(i)]
        excess = len(items) - cap
        if excess <= 0:
            return 0
        items.sort(key=lambda i: (i.reliability == "verifie", i.updated_at))
        for item in items[:excess]:
            if scope in ("session", "contexte"):
                self.store.delete_memory_item(item.id)
            else:
                self.store.update_memory_item(item.id, archived=1)
        return excess

    # ---------------------------------------------------------------- apprentissage selectif
    def learn_from_mission(self, mission_id: int) -> MemoryItem | None:
        """Lecon strategique, seulement si elle apporte quelque chose : validation apres echec(s) ou blocage."""
        mission = self.store.get_mission(mission_id)
        if mission is None:
            return None
        task = self.store.get_task(mission.task_id)
        producer = self.store.get_producer(mission.producer_id)
        failed: list[str] = []
        for ev in self.store.list_evaluations_for_mission(mission_id):
            if ev.status.value == "echec":
                for check in ev.report.get("controles", []):
                    if check.get("resultat") == "echec" and check["critere"][:80] not in failed:
                        failed.append(check["critere"][:80])
        gaps = f" Ecarts observes : {' | '.join(failed[:5])}." if failed else ""
        if mission.status == MissionStatus.VALIDEE and mission.attempt > 1:
            text = f"« {task.title} » validee avec {producer.name} apres {mission.attempt} tentatives.{gaps}"
        elif mission.status == MissionStatus.BLOQUEE:
            text = f"« {task.title} » bloquee avec {producer.name} apres {mission.attempt} tentatives (limite atteinte).{gaps}"
        else:
            return None
        item, _ = self.remember(
            "strategique", text, mission.project_id, kind="lecon", topic=f"lecon:{producer.name}:{task.id}",
            source=f"evaluation:mission#{mission_id}", reliability="verifie",
        )
        return item
