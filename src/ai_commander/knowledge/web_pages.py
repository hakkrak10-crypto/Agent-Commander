"""Lecture d'une page recuperee par la passerelle web : texte VISIBLE seulement.

Le lecteur HTML vient de la v0.6.1 (intelligence/readers.py), garde pour ce qu'il
protege : le texte masque d'une page (display:none, hidden, aria-hidden, police a 0,
decalage hors ecran) n'est JAMAIS lu comme du contenu. Il est ramasse a part, parce
qu'une citation qui ne vit que la est une citation piegee.

Le PDF passe par le lecteur interne (knowledge/pdf_reader.py), le texte et le
Markdown sont pris tels quels. Un document est une suite de blocs visibles ; le
verificateur de citations y cherche la citation mot pour mot.
"""
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ai_commander.core.errors import KnowledgeError
from ai_commander.knowledge.pdf_reader import PdfReadError, read_pdf


@dataclass
class Page:
    name: str
    kind: str                        # html | pdf | markdown | texte
    units: list[str]                 # blocs de texte VISIBLE, dans l'ordre de lecture
    hidden: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sha256: str = ""

    @property
    def visible_text(self) -> str:
        return "\n\n".join(self.units)


def _clean(text: str) -> str:
    lines = [re.sub(r"[ \t\u00a0]+", " ", l).strip() for l in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# ------------------------------------------------------------------ HTML
VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}
BLOCK = {"p", "div", "li", "tr", "section", "article", "header", "footer", "table", "ul", "ol", "blockquote",
         "pre", "h1", "h2", "h3", "h4", "h5", "h6", "br", "dd", "dt"}
HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?!\.?\d)|opacity\s*:\s*0(?![.\d])|"
    r"(?:left|top|text-indent)\s*:\s*-\d{3,}", re.I)


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.units: list[str] = []
        self.hidden: list[str] = []
        self.buf: list[str] = []
        self.stack: list[tuple[str, str | None]] = []   # (balise, « skip » | « hidden » | None)

    def _flush(self):
        text = _clean("".join(self.buf))
        if text:
            self.units.append(text)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in VOID:
            if tag == "br" and not self._inside("skip") and not self._inside("hidden"):
                self.buf.append("\n")
            return
        mode = None
        if tag in SKIP:
            mode = "skip"
        elif "hidden" in attrs or attrs.get("aria-hidden", "").lower() == "true" \
                or HIDDEN_STYLE.search(attrs.get("style") or ""):
            mode = "hidden"
        self.stack.append((tag, mode))
        if mode is None and not self._inside("skip") and not self._inside("hidden") and tag in BLOCK:
            self.buf.append("\n\n")

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                popped = self.stack[i:]
                del self.stack[i:]
                if tag in BLOCK and not any(m for _, m in popped) and not self._inside("skip") \
                        and not self._inside("hidden"):
                    self.buf.append("\n\n")
                return

    def _inside(self, mode: str) -> bool:
        return any(m == mode for _, m in self.stack)

    def handle_data(self, data):
        if self._inside("skip"):
            return
        if self._inside("hidden"):
            if data.strip():
                self.hidden.append(data.strip()[:200])
            return
        self.buf.append(data)

    def close(self):
        super().close()
        self._flush()


def read_html(name: str, data: bytes) -> Page:
    parser = _VisibleText()
    parser.feed(data.decode("utf-8", errors="replace"))
    parser.close()
    page = Page(name, "html", parser.units, hidden=parser.hidden[:10],
                sha256=hashlib.sha256(data).hexdigest())
    if parser.hidden:
        page.warnings.append(f"{len(parser.hidden)} fragment(s) de texte MASQUE ignore(s) "
                             "(jamais traites comme contenu)")
    if not page.units:
        page.warnings.append("aucun texte visible")
    return page


# ------------------------------------------------------------------ texte, Markdown, PDF
def read_text(name: str, data: bytes) -> Page:
    text = _clean(data.decode("utf-8", errors="replace"))
    return Page(name, "texte", [text] if text else [], sha256=hashlib.sha256(data).hexdigest())


def read_markdown(name: str, data: bytes) -> Page:
    text = _clean(data.decode("utf-8", errors="replace"))
    return Page(name, "markdown", [text] if text else [], sha256=hashlib.sha256(data).hexdigest())


def read_pdf_bytes(name: str, data: bytes) -> Page:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(data)
        path = handle.name
    try:
        doc = read_pdf(path)
    except PdfReadError as exc:
        raise KnowledgeError(f"PDF illisible ({name}) : {exc}") from exc
    finally:
        os.unlink(path)
    return Page(name, "pdf", [doc.marked_text()], warnings=list(doc.warnings),
                sha256=hashlib.sha256(data).hexdigest())


# ------------------------------------------------------------------ point d'entree
KIND_BY_MIME = {"application/pdf": "pdf", "text/html": "html", "application/xhtml+xml": "html",
                "text/markdown": "markdown", "text/plain": "texte", "application/json": "texte"}
KIND_BY_EXT = {".pdf": "pdf", ".html": "html", ".htm": "html", ".xhtml": "html", ".md": "markdown",
               ".markdown": "markdown", ".txt": "texte", ".json": "texte"}


def read_page(name: str, data: bytes, content_type: str | None = None) -> Page:
    """Page recuperee -> blocs visibles + fragments masques. Jamais d'acces reseau ici."""
    kind = KIND_BY_MIME.get((content_type or "").split(";")[0].strip()) \
        or KIND_BY_EXT.get(os.path.splitext(name.split("?")[0])[1].lower())
    if kind is None:
        raise KnowledgeError(f"Format non pris en charge : {name} (lus : PDF, HTML, Markdown, texte)")
    if kind == "pdf":
        return read_pdf_bytes(name, data)
    if kind == "html":
        return read_html(name, data)
    if kind == "markdown":
        return read_markdown(name, data)
    return read_text(name, data)
