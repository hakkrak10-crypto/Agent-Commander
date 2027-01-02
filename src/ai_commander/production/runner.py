"""Deroulement d'une mission de production depuis la CLI.

`thumbnail` et `clip` savent deja briefr, choisir le producteur selon sa
capacite REELLE et verifier un livrable. Il manquait le chainon qui les
appelle : ce module enchaine, dans cet ordre,

1. choisir le producteur (registre du module, jamais une capacite supposee) ;
2. deposer la mission dans le dossier de travail du producteur ;
3. attendre le livrable (marqueur DONE ecrit par le producteur) ;
4. verifier le livrable et rendre un verdict.

Trois issues honnetes, jamais maquillees : un verdict (accepte ou refuse avec
raisons), une attente (rien livre dans le delai, la mission reste sur place et
se reprend avec --mission), ou un brief pret pour un producteur externe sans
API (Google Flow, Kaggle) : le clip est depose a la main, Commander ne fait pas
semblant de l'avoir produit.
"""
import json
import time
from pathlib import Path

from ai_commander.config import settings
from ai_commander.core.errors import StopActive
from ai_commander.production import clip, thumbnail

# Producteurs video sans API ici : la mission est un brief a traiter a la main.
PRODUCTEURS_EXTERNES = ("google_flow", "wan_kaggle")

MARQUEUR = "DONE"


def prochain_numero(work_root: str | Path) -> int:
    """Numero de mission libre : mission-1, mission-2... sans reutiliser un dossier."""
    root = Path(work_root)
    plus_grand = 0
    if root.is_dir():
        for enfant in root.iterdir():
            if not enfant.is_dir() or not enfant.name.startswith("mission-"):
                continue
            try:
                plus_grand = max(plus_grand, int(enfant.name.split("-", 1)[1]))
            except ValueError:
                continue
    return plus_grand + 1


def attendre_marqueur(work: str | Path, timeout_s: float, interval: float = 1.0,
                      should_stop=None, marqueur: str = MARQUEUR) -> bool:
    """Attend le marqueur du producteur. True s'il arrive, False au dela du delai.

    Delai 0 : on ne fait qu'un constat immediat (mission deposee, pas d'attente).
    L'arret d'urgence interrompt l'attente au lieu de la laisser tourner.
    """
    work = Path(work)
    if (work / marqueur).is_file():
        return True
    if timeout_s <= 0:
        return False
    fin = time.monotonic() + timeout_s
    while True:
        if should_stop is not None and should_stop():
            raise StopActive("Arret d'urgence : attente du livrable interrompue")
        restant = fin - time.monotonic()
        if restant <= 0:
            return False
        time.sleep(max(0.01, min(interval, restant)))
        if (work / marqueur).is_file():
            return True


def _attendre_par_defaut(attendre_s: float, interval: float, should_stop):
    return lambda work: attendre_marqueur(work, attendre_s, interval, should_stop)


def _dossier_existant(racine: Path, mission_id: int) -> Path:
    work = racine / f"mission-{mission_id}"
    if not work.is_dir():
        raise ValueError(f"Mission {mission_id} introuvable dans {racine}")
    return work


def _brief_depose(work: Path, classe, defaut):
    """Brief de reference : celui depose avec la mission, sinon celui de la commande.

    Une mission reprise (--mission) se verifie contre SON brief, pas contre les
    options tapees aujourd'hui : c'est le contrat que le producteur a recu.
    """
    chemin = work / "brief.json"
    if not chemin.is_file():
        return defaut
    try:
        return classe(**json.loads(chemin.read_text(encoding="utf-8")))
    except (OSError, TypeError, ValueError):
        return defaut


def executer_thumbnail(brief, work_root: str | Path | None = None,
                       producteur: str | None = None, attendre_s: float = 600.0,
                       interval: float = 1.0, should_stop=None, ocr_fn=None,
                       attendre_fn=None, mission_id: int | None = None) -> dict:
    """Mission thumbnail complete : choix, depot, attente, verification, verdict."""
    racine = Path(work_root or settings.muse_work_path())
    choix = thumbnail.choisir_producteur([producteur] if producteur else None)
    if mission_id is None:
        mission_id = prochain_numero(racine)
        work = thumbnail.deposer_mission(brief, racine, mission_id, choix)
        reference = brief
    else:
        work = _dossier_existant(racine, mission_id)
        reference = _brief_depose(work, thumbnail.ThumbnailBrief, brief)
    base = {"type": "thumbnail", "mission_id": mission_id, "dossier": str(work),
            "producteur": choix}
    attendre = attendre_fn or _attendre_par_defaut(attendre_s, interval, should_stop)
    if not attendre(work):
        return {**base, "statut": "en_attente"}
    verdict = thumbnail.conclure(work, reference, **({"ocr_fn": ocr_fn} if ocr_fn else {}))
    return {**base, "statut": "accepte" if verdict["accepte"] else "refuse",
            "verdict": verdict}


def executer_clip(brief, work_root: str | Path | None = None,
                  producteur: str | None = None, attendre_s: float = 600.0,
                  interval: float = 1.0, should_stop=None, sonde_fn=None,
                  attendre_fn=None, tenter_muse: bool = True,
                  mission_id: int | None = None) -> dict:
    """Mission clip complete : choix, depot, attente, verification, verdict.

    Un producteur sans API (Google Flow, Kaggle) recoit un brief pret a coller :
    la commande s'arrete la, avec le chemin du brief, au lieu d'attendre un
    fichier que personne ne deposera.
    """
    racine = Path(work_root or settings.muse_work_path())
    choix = clip.choisir_producteur([producteur] if producteur else None,
                                    tenter_muse=tenter_muse)
    if mission_id is None:
        mission_id = prochain_numero(racine)
        work = clip.deposer_mission(brief, racine, mission_id, choix)
        reference = brief
    else:
        work = _dossier_existant(racine, mission_id)
        reference = _brief_depose(work, clip.ClipBrief, brief)
    base = {"type": "clip", "mission_id": mission_id, "dossier": str(work),
            "producteur": choix}
    if choix["producteur"] in PRODUCTEURS_EXTERNES:
        return {**base, "statut": "brief_pret"}
    attendre = attendre_fn or _attendre_par_defaut(attendre_s, interval, should_stop)
    if not attendre(work):
        return {**base, "statut": "en_attente"}
    resultat = clip.conclure(work, reference, producteur=choix["producteur"],
                             **({"sonde_fn": sonde_fn} if sonde_fn else {}))
    return {**base, "statut": resultat["statut"], "resultat": resultat}
