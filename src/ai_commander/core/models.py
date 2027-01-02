"""Objets de base d'AI COMMANDER (spec sections 11, 12, 14 et 18)."""
from dataclasses import dataclass
from enum import Enum


class TaskStatus(str, Enum):
    """Etats d'une tache. Sous-ensemble des etats de la spec (11.3)."""
    A_PREPARER = "a_preparer"
    PRETE = "prete"
    RESULTAT_RECU = "resultat_recu"
    A_VERIFIER = "a_verifier"
    A_CORRIGER = "a_corriger"
    VALIDEE = "validee"
    BLOQUEE = "bloquee"
    ANNULEE = "annulee"


class MissionStatus(str, Enum):
    """Etats d'une mission : uniquement ce qui est reellement observable."""
    PRETE = "prete"
    ENVOYEE = "envoyee"
    RESULTAT_RECU = "resultat_recu"
    A_VERIFIER = "a_verifier"
    A_CORRIGER = "a_corriger"
    VALIDEE = "validee"
    BLOQUEE = "bloquee"
    ANNULEE = "annulee"
    ERREUR = "erreur"


class ValidationStatus(str, Enum):
    """Statuts de validation (spec 12.4)."""
    NON_EXAMINE = "non_examine"
    EXAMEN_PARTIEL = "examen_partiel"
    ECHEC = "echec"
    CONTROLES_REUSSIS = "controles_reussis"
    VALIDE_UTILISATEUR = "valide_utilisateur"
    NON_VERIFIABLE = "non_verifiable"


class AuthDecision(str, Enum):
    EN_ATTENTE = "en_attente"
    APPROUVEE = "approuvee"
    REFUSEE = "refusee"


@dataclass
class Project:
    id: int
    name: str
    description: str
    created_at: str
    budget: float | None = None


@dataclass
class Task:
    id: int
    project_id: int
    title: str
    acceptance_criteria: str
    status: TaskStatus
    depends_on: list[int]


@dataclass
class Authorization:
    id: int
    project_id: int
    action: str
    decision: AuthDecision
    created_at: str
    decided_at: str | None
    revoked_at: str | None = None


@dataclass
class Producer:
    id: int
    name: str
    kind: str
    capabilities: list[str]
    est_cost_per_call: float


@dataclass
class Mission:
    id: int
    project_id: int
    task_id: int
    producer_id: int
    status: MissionStatus
    attempt: int
    brief: str
    created_at: str


@dataclass
class Deliverable:
    id: int
    mission_id: int
    version: int
    content: str
    claimed_success: bool
    created_at: str


@dataclass
class Evaluation:
    id: int
    deliverable_id: int
    status: ValidationStatus
    report: dict
    created_at: str


@dataclass
class MemoryItem:
    id: int
    scope: str            # session | projet | preferences | strategique | documentaire | contexte
    project_id: int | None
    kind: str
    topic: str | None
    content: str
    source: str           # provenance
    reliability: str      # verifie | hypothese | obsolete
    created_at: str
    updated_at: str
    expires_at: str | None
    archived: bool
    supersedes: int | None


@dataclass
class StandingGrant:
    """Autorisation permanente par categorie (mode autorise).

    `expires_at` vide : duree illimitee, mais toujours limitee par `max_uses`,
    listable et revocable.
    """
    id: int
    project_id: int
    category: str
    max_uses: int | None
    uses: int
    created_at: str
    revoked_at: str | None
    expires_at: str | None = None


@dataclass
class ChatSession:
    """Une conversation avec l'outil (mode chat)."""
    id: int
    project_id: int
    language: str
    created_at: str
    updated_at: str


@dataclass
class ChatMessage:
    """Un tour de conversation. role : utilisateur | assistant | systeme."""
    id: int
    session_id: int
    role: str
    content: str
    created_at: str
    meta: dict
