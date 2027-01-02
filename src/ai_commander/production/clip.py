"""Mission clip IA 10 s : Commander briefe, choisit, tente, gere le refus.

Lecon v0.12 (2026-12-24) : "apprendre a gerer une production Muse
generation AI clip de 10 secondes". Peu a peu, route A.

Verite de depart, a ne jamais maquiller : la generation video IA de
Muse est BLOQUEE pour le compte/region de Redouane, verifie le
2026-12-12, reteste les 2026-12-19 et 2026-12-23 :
"Video generation isn't available in your country or region."
Les images marchent. Routes video IA prouvees : Google Flow (manuel,
pas d'API ici) et Wan sur Kaggle GPU (file d'attente, relance
seulement sur oui explicite de Redouane).

Donc la lecon n'est pas "produire un clip Muse a tout prix" : c'est
gerer la production correctement -- brief structure, choix du
producteur selon capacite reelle declaree, UNE tentative propre,
refus journalise sans crash ni mensonge, routage vers les
alternatives avec leurs conditions. Un refus producteur n'est pas un
echec de Commander. Pas de reessai en boucle. Jamais inventer un clip.

Si un clip arrive (surprise, ou autre producteur) : verification
mecanique ffprobe -- fichier valide, duree mesuree ~ cible,
dimensions, piste audio inattendue signalee -- verdict accepte ou
refuse avec raisons.
"""
import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

FORMATS = {"vertical": (1080, 1920), "horizontal": (1920, 1080),
           "carre": (1080, 1080)}
INTERDITS_DEFAUT = ["flou", "visage couvert", "texte illisible ou invente",
                    "plan noir dominant", "logo dans un rectangle noir"]

# Registre des producteurs video : capacite reelle, pas supposee.
PRODUCTEURS_VIDEO = {
    "muse": {
        "video": "a_reverifier",
        "mode": "echange de fichiers (Muse, ici seulement)",
        "note": "generation video BLOQUEE compte/region, verifie 2026-12-12, "
                "reteste 2026-12-19 et 2026-12-23 : \"Video generation "
                "isn't available in your country or region.\" Images OK.",
        "condition": "une seule tentative propre pour re-verifier, "
                     "pas de reessai en boucle",
    },
    "google_flow": {
        "video": True,
        "mode": "manuel/externe (navigateur de Redouane)",
        "note": "route prouvee, la plus rapide pour un plan immediat",
        "condition": "pas d'API ici : brief pret a coller, clip depose ensuite",
    },
    "wan_kaggle": {
        "video": True,
        "mode": "GPU Kaggle (compte placegame)",
        "note": "route prouvee sur GPU, file d'attente gratuite",
        "condition": "relance SEULEMENT sur oui explicite de Redouane",
    },
    "gemini": {
        "video": False,
        "mode": "API",
        "note": "texte/vision gratuits, generation video non disponible "
                "sur le tier gratuit",
        "condition": "jamais pour un clip",
    },
    "kiro": {
        "video": False,
        "mode": "CLI code",
        "note": "code seulement, credits etudiant a ne pas consommer",
        "condition": "jamais pour un clip",
    },
}

# Ordre de routage apres un refus : alternatives reelles, avec conditions.
ALTERNATIVES = ["google_flow", "wan_kaggle"]

DUREE_TOLERANCE_S = 2.0      # 10 s visees : 8-12 s acceptees
TAILLE_MIN = 50_000          # octets : en dessous, clip suspect/vide
TAILLE_MAX = 128 * 1024 * 1024  # plafond d'envoi navigateur connu


@dataclass
class ClipBrief:
    sujet: str
    duree_cible_s: float = 10.0
    format: str = "vertical"          # vertical (Short) | horizontal | carre
    style: str = "lumineux et frais, fond clair, mouvement simple et lisible"
    audio_attendu: bool = False       # par defaut : clip muet attendu
    interdits: list[str] = field(default_factory=lambda: list(INTERDITS_DEFAUT))

    @property
    def dimensions(self) -> tuple[int, int]:
        if self.format not in FORMATS:
            raise ValueError(f"format inconnu : {self.format} (attendu {list(FORMATS)})")
        return FORMATS[self.format]

    def texte_mission(self) -> str:
        w, h = self.dimensions
        return (
            f"# Mission clip IA {self.duree_cible_s:.0f} secondes\n\n"
            f"- Sujet : {self.sujet}\n"
            f"- Duree cible : {self.duree_cible_s:.0f} secondes\n"
            f"- Format : {self.format} {w}x{h}\n"
            f"- Style : {self.style}\n"
            f"- Audio : {'attendu' if self.audio_attendu else 'aucun (clip muet)'}\n"
            f"- Interdits : {'; '.join(self.interdits)}\n\n"
            f"Depose le livrable dans ce dossier sous le nom clip.mp4, "
            f"puis cree le fichier DONE.\n"
            f"Si le producteur refuse (blocage, quota, region) : depose "
            f"Echec producteur dans ECHEC.md avec le message EXACT, puis DONE. "
            f"Ne jamais inventer un clip, ne pas reessayer en boucle.\n"
        )


def choisir_producteur(disponibles: list[str] | None = None,
                       tenter_muse: bool = True) -> dict:
    """Choisit le producteur clip selon la capacite reelle declaree.

    Muse d'abord seulement pour la tentative unique de re-verification
    (etat connu : bloque region). Sinon, routage direct vers les
    alternatives prouvees, avec leurs conditions.
    """
    candidats = disponibles or list(PRODUCTEURS_VIDEO)
    if tenter_muse and "muse" in candidats:
        infos = PRODUCTEURS_VIDEO["muse"]
        return {"producteur": "muse", "mode": infos["mode"],
                "raison": infos["note"], "condition": infos["condition"],
                "tentative_unique": True}
    for nom in ALTERNATIVES:
        if nom in candidats:
            infos = PRODUCTEURS_VIDEO[nom]
            return {"producteur": nom, "mode": infos["mode"],
                    "raison": infos["note"], "condition": infos["condition"],
                    "tentative_unique": False}
    raisons = {n: PRODUCTEURS_VIDEO[n]["note"] for n in candidats
               if n in PRODUCTEURS_VIDEO}
    raise ValueError(f"Aucun producteur video disponible : {raisons}")


def alternatives_apres_refus(producteur_refuse: str) -> list[dict]:
    """Routage honnete apres un refus : alternatives + conditions, rien d'invente."""
    return [{"producteur": nom, "mode": PRODUCTEURS_VIDEO[nom]["mode"],
             "note": PRODUCTEURS_VIDEO[nom]["note"],
             "condition": PRODUCTEURS_VIDEO[nom]["condition"]}
            for nom in ALTERNATIVES if nom != producteur_refuse]


def deposer_mission(brief: ClipBrief, work_root: str | Path,
                    mission_id: str | int, choix: dict | None = None) -> Path:
    """Ecrit brief.json + MISSION.md, attend clip.mp4 OU ECHEC.md, puis DONE.

    Le dossier est vide avant le depot : un clip ou un ECHEC.md laisse par une
    mission precedente ne peut pas etre pris pour le resultat de celle-ci.
    """
    work = Path(work_root) / f"mission-{mission_id}"
    work.mkdir(parents=True, exist_ok=True)
    for ancien in work.iterdir():
        if ancien.is_file():
            ancien.unlink()
    (work / "brief.json").write_text(
        json.dumps(asdict(brief), ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "MISSION.md").write_text(brief.texte_mission(), encoding="utf-8")
    _journal(work, {"evenement": "mission_deposee", "sujet": brief.sujet,
                    "duree_cible_s": brief.duree_cible_s, "format": brief.format,
                    "dimensions": brief.dimensions,
                    "producteur": (choix or {}).get("producteur")})
    return work


def sonder_video(path: str | Path) -> dict:
    """ffprobe : duree, dimensions, pistes. Erreur propre si invalide."""
    p = Path(path)
    try:
        sortie = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height,codec_name",
             "-of", "json", str(p)],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"valide": False, "erreur": f"ffprobe indisponible : {exc}"}
    if sortie.returncode != 0:
        return {"valide": False,
                "erreur": (sortie.stderr or "ffprobe a refuse le fichier").strip()[:300]}
    try:
        data = json.loads(sortie.stdout)
        streams = data.get("streams", [])
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        if video is None:
            return {"valide": False, "erreur": "aucune piste video"}
        return {
            "valide": True,
            "duree_s": round(float(data["format"]["duration"]), 2),
            "dimensions": [int(video["width"]), int(video["height"])],
            "codec_video": video.get("codec_name"),
            "pistes_audio": sum(1 for s in streams
                                if s.get("codec_type") == "audio"),
        }
    except (KeyError, ValueError, TypeError) as exc:
        return {"valide": False, "erreur": f"sortie ffprobe illisible : {exc}"}


def verifier_clip(path: str | Path, brief: ClipBrief, sonde_fn=sonder_video) -> dict:
    """Verifie un livrable video : valide, duree ~ cible, dimensions, audio.

    Verdict accepte/refuse avec raisons mesurees, jamais supposees.
    """
    p = Path(path)
    raisons: list[str] = []
    details: dict = {"fichier": str(p)}
    if not p.is_file():
        return {"accepte": False, "raisons": ["livrable absent"], "details": details}
    details["taille_octets"] = p.stat().st_size
    if not TAILLE_MIN <= details["taille_octets"] <= TAILLE_MAX:
        raisons.append(f"taille hors limites : {details['taille_octets']} octets "
                       f"(attendu {TAILLE_MIN}-{TAILLE_MAX})")
    sonde = sonde_fn(p)
    details.update({k: v for k, v in sonde.items() if k != "valide"})
    if not sonde.get("valide"):
        raisons.append(f"video invalide : {sonde.get('erreur', 'inconnue')}")
        return {"accepte": False, "raisons": raisons, "details": details}
    ecart = abs(sonde["duree_s"] - brief.duree_cible_s)
    details["ecart_duree_s"] = round(ecart, 2)
    if ecart > DUREE_TOLERANCE_S:
        raisons.append(f"duree mesuree {sonde['duree_s']} s != cible "
                       f"{brief.duree_cible_s:.0f} s (tolerance {DUREE_TOLERANCE_S} s)")
    if sonde["dimensions"] != list(brief.dimensions):
        raisons.append(f"dimensions {sonde['dimensions']} != brief "
                       f"{list(brief.dimensions)}")
    if sonde["pistes_audio"] and not brief.audio_attendu:
        raisons.append(f"piste audio inattendue ({sonde['pistes_audio']}) : "
                       "le brief attendait un clip muet")
    return {"accepte": not raisons, "raisons": raisons, "details": details}


def _journal(work: Path, entree: dict) -> None:
    entree = {"ts": round(time.time(), 3), **entree}
    with (work / "journal.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entree, ensure_ascii=False) + "\n")


def conclure(work: str | Path, brief: ClipBrief, producteur: str = "muse",
             sonde_fn=sonder_video) -> dict:
    """Conclut la mission : clip verifie, OU refus producteur gere proprement.

    Un refus producteur (ECHEC.md) n'est pas un echec de Commander :
    il est journalise avec le message exact, le producteur est marque
    indisponible avec la raison, et le routage alternatif est propose
    avec ses conditions. Aucun clip invente, aucun reessai en boucle.
    """
    work = Path(work)
    clip = work / "clip.mp4"
    echec = work / "ECHEC.md"
    if clip.is_file():
        verdict = verifier_clip(clip, brief, sonde_fn=sonde_fn)
        resultat = {"statut": "accepte" if verdict["accepte"] else "refuse",
                    "producteur": producteur, **verdict}
        _journal(work, {"evenement": "verdict", "statut": resultat["statut"],
                        "raisons": verdict["raisons"],
                        "details": verdict["details"]})
        if not verdict["accepte"]:
            (work / "CORRECTION.md").write_text(
                "# Correction demandee\n\nLe clip livre est refuse pour :\n"
                + "\n".join(f"- {r}" for r in verdict["raisons"])
                + "\n\nCorrige et redepose clip.mp4 selon le brief, puis DONE.\n",
                encoding="utf-8")
            _journal(work, {"evenement": "correction_demandee",
                            "raisons": verdict["raisons"]})
        return resultat
    if echec.is_file():
        message = echec.read_text(encoding="utf-8").strip()
        alternatives = alternatives_apres_refus(producteur)
        resultat = {
            "statut": "refus_producteur",
            "producteur": producteur,
            "producteur_disponible": False,
            "message_exact": message,
            "alternatives": alternatives,
            "note": "Un refus producteur n'est pas un echec de Commander : "
                    "pas de reessai en boucle, aucun clip invente.",
        }
        _journal(work, {"evenement": "refus_producteur",
                        "producteur": producteur, "message_exact": message,
                        "alternatives": [a["producteur"] for a in alternatives]})
        return resultat
    resultat = {"statut": "en_attente", "producteur": producteur,
                "note": "ni clip.mp4 ni ECHEC.md deposes pour l'instant"}
    _journal(work, {"evenement": "en_attente", "producteur": producteur})
    return resultat
