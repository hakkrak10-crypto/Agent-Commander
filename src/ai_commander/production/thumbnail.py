"""Mission thumbnail : Commander briefe, choisit le producteur, verifie.

Lecon v0.11 (2026-12-24) : "aider AI COMMANDER a generer un thumbnail".
Commander ne genere PAS l'image lui-meme : sa force est la gestion.
Il ecrit un brief structure, choisit le producteur selon sa capacite
REELLE (pas supposee), depose la mission, puis verifie le livrable
(dimensions, titre lu par OCR, logos) et accepte ou refuse avec raisons.
Un refus produit une demande de correction journalisee, jamais une
acceptation aveugle.

Capacites reelles connues :
- muse   : generation d'image via Muse, echange de fichiers (ici seulement).
- gemini : texte/vision gratuits, mais generation d'image quota 0 sur le
           tier gratuit -> marque indisponible proprement, pas d'insistance.
- kiro   : code seulement, credits etudiant -> jamais pour une image.
Sur un serveur reel sans Muse, il faudrait un producteur image API
payant ou un quota : le registre le dira au lieu d'inventer.
"""
import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ai_commander.knowledge.images import ocr_image

FORMATS = {"vertical": (1080, 1920), "horizontal": (1280, 720)}
INTERDITS_DEFAUT = ["flou", "visage couvert par le titre ou un logo",
                    "logo dans un rectangle noir", "plan noir dominant",
                    "texte autre que le titre exact et les logos"]

# Registre des producteurs pour l'image : capacite reelle, pas supposee.
PRODUCTEURS_IMAGE = {
    "muse": {"image": True, "mode": "echange de fichiers (Muse, ici seulement)",
             "note": "peut generer des images via l'outil image de Muse"},
    "gemini": {"image": False, "mode": "API",
               "note": "generation d'image quota 0 sur le tier gratuit"},
    "kiro": {"image": False, "mode": "CLI code",
             "note": "code seulement, credits etudiant a ne pas consommer"},
}

TAILLE_MIN = 10_000          # octets : en dessous, image suspecte/vide
TAILLE_MAX = 10_000_000      # octets : au-dessus, trop lourd pour un thumbnail


@dataclass
class ThumbnailBrief:
    sujet: str
    titre: str                                # titre EXACT a afficher
    format: str = "vertical"                  # vertical (Short) | horizontal
    logos: list[str] = field(default_factory=lambda: ["PlaceGame"])
    interdits: list[str] = field(default_factory=lambda: list(INTERDITS_DEFAUT))
    style: str = "couleurs fraiches et lumineuses, titre gros et lisible en haut"

    @property
    def dimensions(self) -> tuple[int, int]:
        if self.format not in FORMATS:
            raise ValueError(f"format inconnu : {self.format} (attendu {list(FORMATS)})")
        return FORMATS[self.format]

    def texte_mission(self) -> str:
        w, h = self.dimensions
        return (
            f"# Mission thumbnail\n\n"
            f"- Sujet : {self.sujet}\n"
            f"- Titre EXACT a afficher, gros et lisible en haut : \"{self.titre}\"\n"
            f"- Format : {self.format} {w}x{h}\n"
            f"- Logos requis, integres sans rectangle noir : {', '.join(self.logos)}\n"
            f"- Style : {self.style}\n"
            f"- Interdits : {'; '.join(self.interdits)}\n\n"
            f"Depose le livrable dans ce dossier sous le nom thumbnail.png "
            f"(ou .jpg), aux dimensions exactes {w}x{h}, puis cree le fichier DONE.\n"
        )


def choisir_producteur(disponibles: list[str] | None = None) -> dict:
    """Choisit le producteur image selon la capacite reelle. Refuse proprement."""
    candidats = disponibles or list(PRODUCTEURS_IMAGE)
    for nom in candidats:
        infos = PRODUCTEURS_IMAGE.get(nom)
        if infos and infos["image"]:
            return {"producteur": nom, "mode": infos["mode"], "raison": infos["note"]}
    raisons = {n: PRODUCTEURS_IMAGE[n]["note"] for n in candidats if n in PRODUCTEURS_IMAGE}
    raise ValueError(f"Aucun producteur image disponible : {raisons}. "
                     "Il faudrait un producteur image API payant ou un quota.")


def deposer_mission(brief: ThumbnailBrief, work_root: str | Path,
                    mission_id: str | int, choix: dict | None = None) -> Path:
    """Ecrit le brief structure + MISSION.md, attend thumbnail.* + DONE.

    Le dossier est vide avant le depot : un thumbnail laisse par une mission
    precedente ne peut pas etre pris pour le livrable de celle-ci.
    """
    work = Path(work_root) / f"mission-{mission_id}"
    work.mkdir(parents=True, exist_ok=True)
    for ancien in work.iterdir():
        if ancien.is_file():
            ancien.unlink()
    (work / "brief.json").write_text(
        json.dumps(asdict(brief), ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "MISSION.md").write_text(brief.texte_mission(), encoding="utf-8")
    _journal(work, {"evenement": "mission_deposee", "titre": brief.titre,
                    "format": brief.format, "dimensions": brief.dimensions,
                    "producteur": (choix or {}).get("producteur")})
    return work


def _norm(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9 ]", " ", texte.upper()).split()


def verifier_thumbnail(path: str | Path, brief: ThumbnailBrief, ocr_fn=ocr_image) -> dict:
    """Verifie le livrable : image valide, dimensions, taille, titre OCR, logos.

    Verdict accepte/refuse avec raisons. Sans moteur OCR : titre et logos
    marques non verifies (jamais inventes), le reste decide.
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
    try:
        from PIL import Image
        with Image.open(p) as img:
            img.verify()
        with Image.open(p) as img:
            details["dimensions"] = list(img.size)
            details["format_image"] = img.format
    except Exception as exc:
        return {"accepte": False, "raisons": [f"image invalide : {exc}"],
                "details": details}
    attendu = list(brief.dimensions)
    if details["dimensions"] != attendu:
        raisons.append(f"dimensions {details['dimensions']} != brief {attendu}")

    labels = ocr_fn(p) or []
    texte_ocr = " ".join(lab["texte"] for lab in labels)
    details["ocr_texte"] = texte_ocr
    details["ocr_disponible"] = bool(labels)
    mots_ocr = set(_norm(texte_ocr))
    if labels:
        manquants = [m for m in _norm(brief.titre) if m not in mots_ocr]
        details["titre_mots_manquants"] = manquants
        if manquants:
            raisons.append(f"titre non lu par OCR, mots manquants : {manquants}")
        # Logos : OCR tolerant mais pas aveugle. "Place Game" lu en deux
        # mots vaut PlaceGame (concatene) ; "arand" vaut "grand" (ratio
        # >= 0.8) ; un mot tres court (VI stylise) peut manquer si le
        # reste du logo est lu. Le titre, lui, reste strict.
        from difflib import SequenceMatcher
        concat = "".join(sorted(mots_ocr)) + "".join(_norm(texte_ocr))

        def logo_lu(logo: str) -> bool:
            mots = _norm(logo)
            if "".join(mots) in concat:
                return True
            longs = [m for m in mots if len(m) > 2]
            return bool(longs) and all(
                any(SequenceMatcher(None, m, o).ratio() >= 0.8 for o in mots_ocr)
                for m in longs)

        logos_manquants = [logo for logo in brief.logos if not logo_lu(logo)]
        details["logos_manquants_ocr"] = logos_manquants
        if logos_manquants:
            raisons.append(f"logos non lus par OCR : {logos_manquants}")
    else:
        details["titre_mots_manquants"] = None  # non verifie, pas invente
    return {"accepte": not raisons, "raisons": raisons, "details": details}


def demander_correction(work: str | Path, verdict: dict) -> Path:
    """Refus -> demande de correction ecrite et journalisee, pas d'acceptation aveugle."""
    work = Path(work)
    chemin = work / "CORRECTION.md"
    chemin.write_text(
        "# Correction demandee\n\nLe thumbnail livre est refuse pour :\n"
        + "\n".join(f"- {r}" for r in verdict["raisons"])
        + "\n\nCorrige et redepose thumbnail.png aux dimensions du brief, puis DONE.\n",
        encoding="utf-8")
    _journal(work, {"evenement": "correction_demandee", "raisons": verdict["raisons"]})
    return chemin


def _journal(work: Path, entree: dict) -> None:
    entree = {"ts": round(time.time(), 3), **entree}
    with (work / "journal.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entree, ensure_ascii=False) + "\n")


def conclure(work: str | Path, brief: ThumbnailBrief, ocr_fn=ocr_image) -> dict:
    """Trouve le livrable depose, le verifie, journalise le verdict."""
    work = Path(work)
    livrables = [work / n for n in ("thumbnail.png", "thumbnail.jpg", "thumbnail.jpeg")
                 if (work / n).is_file()]
    if not livrables:
        verdict = {"accepte": False, "raisons": ["aucun livrable thumbnail.* depose"],
                   "details": {}}
    else:
        verdict = verifier_thumbnail(livrables[0], brief, ocr_fn=ocr_fn)
    _journal(work, {"evenement": "verdict", "accepte": verdict["accepte"],
                    "raisons": verdict["raisons"],
                    "details": {k: v for k, v in verdict["details"].items()
                                if k != "ocr_texte"}})
    if not verdict["accepte"]:
        demander_correction(work, verdict)
    return verdict
