"""Livrables multi-fichiers : plusieurs fichiers dans un seul texte stocke.

Format :
    === FICHIER: chemin/relatif.py ===
    <contenu>
    === FIN FICHIER ===

Un livrable sans marqueur reste un livrable simple (retrocompatible).
"""
import re

_HEADER = re.compile(r"^=== FICHIER: (.+?) ===\s*$", re.M)
_FOOTER = "=== FIN FICHIER ==="


def is_multifile(content: str) -> bool:
    return bool(_HEADER.search(content or ""))


def pack(files: dict[str, str]) -> str:
    parts = []
    for path in sorted(files):
        body = files[path].rstrip("\n")
        parts.append(f"=== FICHIER: {path} ===\n{body}\n{_FOOTER}")
    return "\n\n".join(parts) + "\n"


def unpack(content: str) -> dict[str, str]:
    """Retourne {chemin: contenu}. Sans marqueur : {} (livrable simple)."""
    files: dict[str, str] = {}
    matches = list(_HEADER.finditer(content or ""))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        body = content[start:end]
        if _FOOTER in body:
            body = body.split(_FOOTER)[0]
        files[m.group(1).strip()] = body.strip("\n") + "\n"
    return files
