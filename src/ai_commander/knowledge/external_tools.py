"""Outils externes de lecture (v0.10) : AI COMMANDER apprend a GERER un outil.

Jusqu'ici les outils de lecture etaient des bibliotheques internes appelees
directement. Ici, premier outil EXTERNE (pdftotext / Poppler) utilise comme
un gestionnaire le ferait :
- Registre : l'outil est declare (nom, commande, capacites, limites),
  sa presence et sa version sont verifiees ; absent = marque indisponible.
- Appel gere : sous-processus, arguments en liste (jamais de shell),
  timeout, sortie capturee, erreurs traduites en message propre.
- Decision : regle ecrite de quand l'appeler (deuxieme avis sur pages
  difficiles / tableaux) plutot que systematiquement.
- Verification croisee : sa sortie est comparee a l'extraction interne
  (mots, chiffres) ; un desaccord important est signale, jamais cru
  aveuglement. Chaque appel est journalise.
- Echec gere : outil absent, timeout, fichier corrompu -> repli sur le
  lecteur interne avec avertissement clair, jamais de crash.

Limite assumee : UN seul outil externe appris, pour la lecture PDF.
Le contenu des documents reste une donnee, jamais une instruction.
"""
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ExternalTool:
    name: str
    command: str
    capabilities: str
    limits: str
    available: bool = False
    version: str = ""
    path: str = ""


@dataclass
class ToolResult:
    tool: str
    ok: bool
    pages: list[str] = field(default_factory=list)   # texte par page
    error: str = ""
    duration_s: float = 0.0
    fallback: bool = False                            # repli interne utilise


class ToolRegistry:
    """Registre des outils externes declares, decouverts au demarrage."""

    def __init__(self):
        self.tools: dict[str, ExternalTool] = {}
        self.journal: list[dict] = []

    def register(self, tool: ExternalTool) -> ExternalTool:
        self.tools[tool.name] = tool
        return tool

    def discover(self, runner=subprocess.run) -> dict[str, ExternalTool]:
        for tool in self.tools.values():
            found = shutil.which(tool.command)
            tool.available = found is not None
            tool.path = found or ""
            tool.version = ""
            if found:
                try:
                    proc = runner([found, "-v"], capture_output=True,
                                  text=True, timeout=5)
                    out = (proc.stderr or proc.stdout or "").strip().splitlines()
                    tool.version = out[0] if out else ""
                except Exception:
                    tool.version = "(version illisible)"
            self.journal.append({
                "action": "decouverte", "outil": tool.name,
                "disponible": tool.available, "version": tool.version,
            })
        return self.tools


def default_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(ExternalTool(
        name="pdftotext",
        command="pdftotext",
        capabilities="Extraction texte PDF, mode -layout (colonnes/tableaux), pages separees",
        limits="Texte natif seulement, pas d'OCR, pas d'images, ordre des colonnes parfois different",
    ))
    return reg


def decide_external(internal_doc) -> tuple[bool, str]:
    """Regle de choix ecrite : outil externe en deuxieme avis quand le
    lecteur interne signale une difficulte, pas par defaut."""
    difficult = [p.number for p in internal_doc.pages
                 if p.warnings or p.needs_ocr or len(p.text.strip()) < 40]
    tables = [p.number for p in internal_doc.pages
              if any("|" in par for par in p.paragraphs)]
    if difficult:
        return True, f"pages difficiles signalees par l'interne : {difficult[:5]}"
    if tables:
        return True, f"tableaux detectes, controle -layout utile : {tables[:5]}"
    return False, "lecture interne propre, pas de deuxieme avis necessaire"


def run_pdftotext(pdf_path, registry: ToolRegistry, timeout_s: float = 30.0,
                  runner=subprocess.run) -> ToolResult:
    """Appel gere de pdftotext. Ne leve jamais : erreur = ToolResult propre."""
    tool = registry.tools.get("pdftotext")
    start = time.monotonic()
    if tool is None or not tool.available:
        result = ToolResult("pdftotext", ok=False, fallback=True,
                            error="outil pdftotext indisponible, repli sur le lecteur interne")
        registry.journal.append({"action": "appel", "outil": "pdftotext",
                                 "resultat": "indisponible", "repli": True})
        return result
    path = Path(pdf_path)
    if not path.is_file():
        result = ToolResult("pdftotext", ok=False, fallback=True,
                            error=f"fichier introuvable : {path.name}, repli interne")
        registry.journal.append({"action": "appel", "outil": "pdftotext",
                                 "resultat": "fichier absent", "repli": True})
        return result
    # Arguments en liste, jamais de shell, aucun secret.
    args = [tool.path or tool.command, "-layout", "-enc", "UTF-8",
            str(path), "-"]
    try:
        proc = runner(args, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result = ToolResult("pdftotext", ok=False, fallback=True,
                            duration_s=time.monotonic() - start,
                            error=f"pdftotext timeout apres {timeout_s}s, repli interne")
        registry.journal.append({"action": "appel", "outil": "pdftotext",
                                 "resultat": "timeout", "repli": True})
        return result
    except Exception as exc:  # outil casse, permission, etc.
        result = ToolResult("pdftotext", ok=False, fallback=True,
                            duration_s=time.monotonic() - start,
                            error=f"pdftotext illisible ({type(exc).__name__}), repli interne")
        registry.journal.append({"action": "appel", "outil": "pdftotext",
                                 "resultat": "erreur lancement", "repli": True})
        return result
    duration = time.monotonic() - start
    if proc.returncode != 0:
        msg = (proc.stderr or "").strip().splitlines()
        result = ToolResult("pdftotext", ok=False, fallback=True,
                            duration_s=duration,
                            error=f"pdftotext a refuse le fichier ({msg[0] if msg else 'code ' + str(proc.returncode)}), repli interne")
        registry.journal.append({"action": "appel", "outil": "pdftotext",
                                 "resultat": "refus fichier", "repli": True,
                                 "duree_s": round(duration, 3)})
        return result
    pages = proc.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    result = ToolResult("pdftotext", ok=True, pages=pages, duration_s=duration)
    registry.journal.append({"action": "appel", "outil": "pdftotext",
                             "resultat": "ok", "pages": len(pages),
                             "duree_s": round(duration, 3)})
    return result


_WORD = re.compile(r"[a-zà-ÿ0-9]+", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text) if len(w) > 2}


def cross_check(internal_doc, external: ToolResult) -> dict:
    """Compare interne vs externe : mots communs, chiffres, verdict."""
    if not external.ok:
        return {"verdict": "pas de controle externe", "raison": external.error}
    internal_text = "\n".join(p.text for p in internal_doc.pages)
    external_text = "\n".join(external.pages)
    iw, ew = _words(internal_text), _words(external_text)
    union = iw | ew
    jaccard = len(iw & ew) / len(union) if union else 1.0
    inum = set(_NUMBER.findall(internal_text))
    enum = set(_NUMBER.findall(external_text))
    missing_numbers = sorted(inum - enum)[:10]
    extra_numbers = sorted(enum - inum)[:10]
    if jaccard >= 0.85 and not missing_numbers:
        verdict = "confiance haute : les deux lectures concordent"
    elif jaccard >= 0.65:
        verdict = "confiance moyenne : ecarts a regarder avant de citer"
    else:
        verdict = "DESACCORD important : ne pas citer sans verification humaine"
    return {
        "verdict": verdict,
        "mots_internes": len(iw), "mots_externes": len(ew),
        "recouvrement_mots": round(jaccard, 3),
        "pages_internes": internal_doc.page_count,
        "pages_externes": len(external.pages),
        "chiffres_manquants_externe": missing_numbers,
        "chiffres_en_plus_externe": extra_numbers,
    }
