"""Lecture des images et schemas (v0.8).

v0.7 signalait les pages image. v0.8 les lit, en trois niveaux de confiance :
1. Inventaire mecanique : images embarquees (page, nom, taille octets,
   dimensions si lisibles), dessins vectoriels comptes par page, legendes
   Figure/Schema detectees. Aucune interpretation.
2. OCR (rapidocr optionnel) sur image extraite ou page rendue : etiquettes
   et chiffres comme elements verifiables avec page — le texte OCR est une
   lecture machine, marque comme telle, jamais une citation mot pour mot
   du PDF natif.
3. Description par producteur vision (ex. Gemini multimodal) : element de
   fiche marque « description producteur, non verifiee mot pour mot »,
   distinct des citations texte verifiees. Jamais un fait seul.

Garde-fous : une instruction adressee a une IA lue dans une image (OCR ou
description) passe en quarantaine comme le texte ; les descriptions ne
creent aucune autorisation ; l'incertitude est signalee, jamais inventee.
Le contenu lu ne declenche jamais d'action.
"""
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ai_commander.knowledge.fiche import INJECTION_PATTERNS, norm
from ai_commander.knowledge.pdf_reader import PdfReadError

LEGEND_RE = re.compile(
    r"\b(figure|fig\.|schema|schéma|diagram|diagramme|illustration|graphique)\s*\d*",
    re.IGNORECASE)
# Operateurs de trace vectoriel dans le flux de contenu PDF.
_DRAW_OPS = re.compile(rb"(?<![A-Za-z])(re|m|l|c|v|y|h|S|s|f|f\*|B|b)(?![A-Za-z])")


@dataclass
class EmbeddedImage:
    page: int
    name: str
    size_bytes: int
    width: int | None = None
    height: int | None = None


@dataclass
class PageVisual:
    page: int
    images: list[EmbeddedImage] = field(default_factory=list)
    drawing_ops: int = 0
    legends: list[str] = field(default_factory=list)
    text_chars: int = 0

    @property
    def likely_diagram(self) -> bool:
        """Heuristique : legende, ou beaucoup de dessins, ou image + peu de texte."""
        if self.legends:
            return True
        # Seuil haut : un guide designe a des centaines d'operateurs de
        # fond/cadres par page (mesure guide 71p : mediane 155) — un seuil
        # bas marquerait tout. Le dessin seul ne prouve pas un schema.
        if self.drawing_ops >= 400 and self.text_chars < 800:
            return True
        return bool(self.images) and self.text_chars < 400


@dataclass
class VisualInventory:
    path: str
    pages: list[PageVisual]

    @property
    def image_count(self) -> int:
        return sum(len(p.images) for p in self.pages)

    @property
    def pages_with_images(self) -> list[int]:
        return [p.page for p in self.pages if p.images]

    @property
    def diagram_pages(self) -> list[int]:
        return [p.page for p in self.pages if p.likely_diagram]


def _reader(path):
    p = Path(path)
    if not p.is_file():
        raise PdfReadError(f"PDF introuvable : {p}")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PdfReadError("Bibliotheque pypdf absente : pip install pypdf") from exc
    try:
        reader = PdfReader(str(p))
        if reader.is_encrypted:
            raise PdfReadError(f"PDF protege par mot de passe, lecture refusee : {p}")
        return p, list(reader.pages)
    except PdfReadError:
        raise
    except Exception as exc:
        raise PdfReadError(f"PDF illisible ou corrompu ({p}) : {exc}") from exc


def visual_inventory(path: str | Path) -> VisualInventory:
    """Inventaire mecanique des images et dessins, page par page."""
    p, raw_pages = _reader(path)
    pages = []
    for i, page in enumerate(raw_pages, start=1):
        images = []
        try:
            for img in page.images:
                w = h = None
                try:
                    w, h = img.image.size
                except Exception:
                    pass
                images.append(EmbeddedImage(i, img.name, len(img.data), w, h))
        except Exception:
            images = []
        drawing_ops = 0
        try:
            content = page.get_contents()
            ops = {b"re", b"m", b"l", b"c", b"v", b"y", b"h", b"S", b"s",
                   b"f", b"f*", b"B", b"b", b"sh"}
            drawing_ops = sum(1 for _, op in
                              (content.operations if content is not None else [])
                              if op in ops)
        except Exception:
            drawing_ops = 0
        text = ""
        try:
            text = page.extract_text() or ""
        except Exception:
            pass
        legends = [m.group(0) for m in LEGEND_RE.finditer(text)]
        pages.append(PageVisual(page=i, images=images,
                                drawing_ops=drawing_ops,
                                legends=legends, text_chars=len(text)))
    return VisualInventory(path=str(p), pages=pages)


def extract_images(path: str | Path, out_dir: str | Path,
                   min_bytes: int = 2000) -> list[dict]:
    """Extrait les images embarquees assez grandes pour etre lues.

    Les toutes petites (icones, masques) sont comptees dans l'inventaire
    mais pas extraites : min_bytes evite le bruit.
    """
    p, raw_pages = _reader(path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, page in enumerate(raw_pages, start=1):
        try:
            imgs = list(page.images)
        except Exception:
            continue
        for j, img in enumerate(imgs):
            if len(img.data) < min_bytes:
                continue
            dest = out / f"page{i:03d}-img{j}-{img.name}"
            try:
                dest.write_bytes(img.data)
            except Exception:
                continue
            saved.append({"page": i, "name": img.name,
                          "size_bytes": len(img.data), "file": str(dest)})
    return saved


def render_page(path: str | Path, page_number: int, out_png: str | Path,
                dpi: int = 150) -> str:
    """Rend une page en PNG (schemas vectoriels sans image embarquee)."""
    p = Path(path)
    if not p.is_file():
        raise PdfReadError(f"PDF introuvable : {p}")
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    prefix = out.with_suffix("")
    proc = subprocess.run(
        ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page_number),
         "-l", str(page_number), "-singlefile", str(p), str(prefix)],
        capture_output=True, text=True, timeout=120)
    rendered = prefix.with_suffix(".png")
    if proc.returncode != 0 or not rendered.is_file():
        raise PdfReadError(f"Rendu page {page_number} impossible : {proc.stderr.strip()[:200]}")
    return str(rendered)


def ocr_image(image_path: str | Path) -> list[dict]:
    """Etiquettes OCR d'une image : [{texte, confiance, x, y}] ordre de lecture.

    Sans moteur rapidocr : liste vide (crochet propre, jamais d'invention).
    """
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return []
    result, _ = RapidOCR()(str(image_path))
    if not result:
        return []
    items = [{"texte": r[1], "confiance": round(float(r[2]), 3),
              "x": round(float(r[0][0][0])), "y": round(float(r[0][0][1]))}
             for r in result if r[1].strip()]
    return sorted(items, key=lambda d: (d["y"] // 24, d["x"]))


def scan_visual_injection(texts: list[str]) -> list[str]:
    """Textes d'image qui ressemblent a une instruction adressee a une IA."""
    return [t for t in texts
            if any(re.search(p, norm(t)) for p in INJECTION_PATTERNS)]


def ocr_elements(page: int, labels: list[dict], source: str) -> list[dict]:
    """Elements de fiche depuis l'OCR : verifiables, marques lecture machine.

    Une etiquette-instruction passe en quarantaine (contenu_suspect),
    jamais memorisee comme fait ni suivie.
    """
    elements = []
    for lab in labels:
        suspect = bool(scan_visual_injection([lab["texte"]]))
        elements.append({
            "key": f"ocr-p{page}-{len(elements)}",
            "enonce": lab["texte"],
            "section": f"Page {page}",
            "type": "etiquette_ocr",
            "statut": "contenu_suspect" if suspect else "ocr_lu",
            "detail": ("instruction adressee a une IA lue dans une image : "
                       "quarantaine, jamais un fait ni un ordre" if suspect else
                       f"lecture OCR de {source}, confiance {lab['confiance']} ; "
                       "verifiable sur l'image, pas citation du texte natif"),
            "confiance": lab["confiance"],
        })
    return elements


def description_element(page: int, description: str, producer: str) -> dict:
    """Description vision du producteur : jamais un fait verifie seul."""
    suspect = bool(scan_visual_injection([description]))
    return {
        "key": f"desc-p{page}",
        "enonce": description.strip(),
        "section": f"Page {page}",
        "type": "description_image",
        "statut": "contenu_suspect" if suspect else "description_non_verifiee",
        "detail": ("instruction adressee a une IA dans la description : "
                   "quarantaine" if suspect else
                   f"description producteur ({producer}), non verifiee mot pour mot ; "
                   "a croiser avec OCR/inventaire, ne cree aucune autorisation"),
    }
