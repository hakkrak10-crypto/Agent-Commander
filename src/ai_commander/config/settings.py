"""Configuration par variables d'environnement (+ fichier .env optionnel)."""
import os
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


def db_path() -> str:
    return os.environ.get("AI_COMMANDER_DB", "data/commander.db")


def workspace_path() -> str:
    return os.environ.get("AI_COMMANDER_WORKSPACE", "data/workspace")


def muse_work_path() -> str:
    """Dossier d'echange avec Muse : une mission par sous-dossier mission-<n>."""
    return os.environ.get("AI_COMMANDER_MUSE_WORK", "data/muse-work")


def llm_model() -> str:
    return os.environ.get("AI_COMMANDER_MODEL", "claude-sonnet-5-5")


def _float_env(name: str) -> float:
    try:
        return float(os.environ.get(name, "0") or 0)
    except ValueError:
        return 0.0


def price_in() -> float:
    """Prix par million de tokens d'entree (a renseigner par l'utilisateur)."""
    return _float_env("AI_COMMANDER_PRICE_IN")


def price_out() -> float:
    return _float_env("AI_COMMANDER_PRICE_OUT")

DEFAULT_COST_APPROVAL_HOURS = 24.0
DEFAULT_AUTHORIZATION_HOURS = 24.0


def _positive_hours(name: str, default: float) -> float:
    """Duree en heures lue dans l'environnement.

    Une valeur absente, nulle, negative ou illisible retombe sur le defaut : une
    variable mal remplie ne peut pas desactiver une borne par accident.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def cost_approval_hours() -> float:
    """Validite d'une approbation « cout inconnu », en heures (defaut 24)."""
    return _positive_hours("AI_COMMANDER_COST_APPROVAL_HOURS", DEFAULT_COST_APPROVAL_HOURS)


def authorization_hours() -> float:
    """Validite d'une approbation d'action, en heures (defaut 24).

    Une approbation n'est plus une autorisation permanente : elle couvre les
    actions de cette duree, puis il faut la redonner. Un refus, lui, ne se perime pas.
    """
    return _positive_hours("AI_COMMANDER_AUTH_APPROVAL_HOURS", DEFAULT_AUTHORIZATION_HOURS)


DEFAULT_SANDBOX_MAX_PROCESSES = 64
DEFAULT_SANDBOX_MAX_DISK_MB = 256
DEFAULT_SANDBOX_MAX_FILES = 2000
DEFAULT_SANDBOX_MIN_FREE_MB = 1024


def _positive_int(name: str, default: int) -> int:
    """Entier lu dans l'environnement, jamais nul ni negatif.

    Meme regle que les durees : une variable absente, nulle, negative ou
    illisible retombe sur le defaut, pour qu'une valeur mal remplie ne puisse
    pas lever un plafond par accident.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def sandbox_max_processes() -> int:
    """Processus (et fils) qu'une execution peut creer au plus (defaut 64)."""
    return _positive_int("AI_COMMANDER_SANDBOX_MAX_PROCESSES", DEFAULT_SANDBOX_MAX_PROCESSES)


def sandbox_max_disk_mb() -> int:
    """Espace disque total ecrit par une execution, en Mo (defaut 256)."""
    return _positive_int("AI_COMMANDER_SANDBOX_MAX_DISK_MB", DEFAULT_SANDBOX_MAX_DISK_MB)


def sandbox_max_files() -> int:
    """Nombre de fichiers qu'une execution peut creer au plus (defaut 2000)."""
    return _positive_int("AI_COMMANDER_SANDBOX_MAX_FILES", DEFAULT_SANDBOX_MAX_FILES)


def sandbox_min_free_mb() -> int:
    """Espace libre a garder sur la machine, en Mo (defaut 1024).

    En dessous, aucune execution ne demarre, et une execution en cours est
    arretee : le disque de la machine ne se remplit pas par le bac a sable.
    """
    return _positive_int("AI_COMMANDER_SANDBOX_MIN_FREE_MB", DEFAULT_SANDBOX_MIN_FREE_MB)


def prices_configured() -> bool:
    """Vrai seulement si les deux prix sont renseignes.

    Un seul prix renseigne donne un cout partiel : c'est encore un cout inconnu.
    AI COMMANDER n'invente aucun tarif, donc 0 veut dire « pas configure », pas « gratuit ».
    """
    return price_in() > 0 and price_out() > 0
