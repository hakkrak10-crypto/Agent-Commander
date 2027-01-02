"""Lecture PDF (v0.7) : AI COMMANDER lit le fichier lui-meme, proprement.

v0.6 lisait le texte brut page par page. v0.7 apprend les outils de lecture :
- Colonnes : fragments positionnes (x/y via visitor_text pypdf), ordre de
  lecture reconstruit par decoupage XY (gouttieres verticales/horizontales).
  Les citations des pages en colonnes redeviennent mot pour mot.
- Tableaux : lignes a cellules alignees reconstruites en « a | b | c ».
- En-tetes/pieds de page : detectes (repetes ou numero de page isole),
  marques et retires du contenu. Sommaire : titres apparies aux numeros.
- Images : comptees par page ; une page image sans texte est signalee
  (« contenu image non lu page X ») au lieu d'un silence.
- OCR optionnel (rapidocr-onnxruntime si installe) pour les pages scannees ;
  sans moteur, crochet propre : page marquee needs_ocr, avertissement clair.
- Gros guides : split_document() decoupe en morceaux par pages entieres,
  couverture verifiable (chaque page dans exactement un morceau).

Limites assumees : pas de comprehension des schemas, OCR seulement si le
moteur optionnel est present, tableaux sans bordures detectes par alignement
seulement, PDF protege refuse proprement.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path


class PdfReadError(Exception):
    """PDF absent, corrompu, protege, ou bibliotheque manquante."""


@dataclass
class PdfPage:
    number: int                      # 1-based, comme un humain compte les pages
    text: str
    paragraphs: list[str] = field(default_factory=list)
    header: str = ""
    footer: str = ""
    image_count: int = 0
    needs_ocr: bool = False
    ocr_applied: bool = False
    warnings: list[str] = field(default_factory=list)
    lines: list[tuple[float, str]] = field(default_factory=list)  # (y, texte) ordre de lecture


@dataclass
class PdfDocument:
    path: str
    pages: list[PdfPage]
    toc: list[tuple[str, int]] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def warnings(self) -> list[str]:
        return [w for p in self.pages for w in p.warnings]

    def paragraphs(self) -> list[tuple[int, str]]:
        """[(numero de page, paragraphe)] dans l'ordre de lecture."""
        return [(p.number, par) for p in self.pages for par in p.paragraphs]

    def marked_text(self) -> str:
        """Texte avec marqueurs « # Page N » : le format que le verificateur consomme."""
        parts = []
        for p in self.pages:
            body = p.text
            if p.warnings:
                body += "\n" + "\n".join(f"[{w}]" for w in p.warnings)
            parts.append(f"# Page {p.number}\n{body}")
        return "\n\n".join(parts)

    def contains(self, term: str) -> bool:
        return term.lower() in "\n".join(p.text for p in self.pages).lower()


@dataclass
class Chunk:
    index: int
    pages: list[int]
    text: str                        # marked_text du morceau


def split_document(doc: PdfDocument, max_chars: int = 12000) -> list[Chunk]:
    """Decoupe en morceaux de pages entieres, sans trou ni doublon."""
    chunks, cur_pages, cur_len = [], [], 0
    for p in doc.pages:
        piece = f"# Page {p.number}\n{p.text}"
        if cur_pages and cur_len + len(piece) > max_chars:
            chunks.append(cur_pages)
            cur_pages, cur_len = [], 0
        cur_pages.append(p.number)
        cur_len += len(piece)
    if cur_pages:
        chunks.append(cur_pages)
    by_num = {p.number: p for p in doc.pages}
    return [Chunk(i + 1, pages,
                  "\n\n".join(f"# Page {n}\n{by_num[n].text}" for n in pages))
            for i, pages in enumerate(chunks)]


def verify_coverage(doc: PdfDocument, chunks: list[Chunk]) -> bool:
    """Chaque page dans exactement un morceau, dans l'ordre."""
    seen = [n for c in chunks for n in c.pages]
    return seen == [p.number for p in doc.pages]


# ---------------------------------------------------------------- fragments

@dataclass
class _Frag:
    x: float
    y: float                         # baseline, origine bas-gauche (PDF)
    size: float
    text: str

    @property
    def x1(self) -> float:
        return self.x + max(len(self.text), 1) * self.size * 0.48


@dataclass
class _Line:
    x0: float
    x1: float
    y: float
    size: float
    text: str
    cells: int = 1


def _fragments(page) -> list[_Frag]:
    frags = []

    def visitor(text, cm, tm, font, size):
        if not text or not text.strip():
            return
        x = cm[4] + cm[0] * tm[4]
        y = cm[5] + cm[3] * tm[5]
        eff = abs(size * cm[0]) or size or 10.0
        frags.append(_Frag(x, y, eff, text))

    try:
        page.extract_text(visitor_text=visitor)
    except Exception:
        frags = []
    return frags


def _segments(frags: list[_Frag]) -> list[_Line]:
    """Fragments de meme ligne ; un grand trou horizontal = segment separe."""
    lines: list[_Line] = []
    for f in sorted(frags, key=lambda f: (-f.y, f.x)):
        placed = False
        for ln in lines:
            if abs(ln.y - f.y) <= max(2.0, 0.35 * f.size) and f.x >= ln.x0 - 2:
                if f.x - ln.x1 > 24:      # autre colonne / autre cellule
                    continue
                gap = f.x - ln.x1
                sep = "" if (ln.text.endswith((" ", "-")) or f.text.startswith((" ", ",", ".", ";", ":", ")", "’", "'"))) else (" " if gap > 1.2 else "")
                ln.text += sep + f.text
                ln.x1 = max(ln.x1, f.x1)
                ln.size = max(ln.size, f.size)
                placed = True
                break
        if not placed:
            lines.append(_Line(f.x, f.x1, f.y, f.size, f.text))
    for ln in lines:
        ln.text = re.sub(r"\s+", " ", ln.text).strip()
    return [ln for ln in lines if ln.text]


def _merge_tables(lines: list[_Line]) -> list[_Line]:
    """ >=3 lignes, >=3 cellules alignees, cellules courtes -> ligne de tableau."""
    by_y: dict[int, list[_Line]] = {}
    for ln in lines:
        by_y.setdefault(round(ln.y / 3), []).append(ln)
    rows = {k: sorted(v, key=lambda l: l.x0) for k, v in by_y.items() if len(v) >= 3}
    if len(rows) < 3:
        return lines
    short = sum(1 for v in rows.values() for l in v if len(l.text) <= 42)
    total = sum(len(v) for v in rows.values())
    if short < 0.7 * total:
        return lines
    used = {id(l) for v in rows.values() for l in v}
    out = [l for l in lines if id(l) not in used]
    for v in rows.values():
        out.append(_Line(v[0].x0, v[-1].x1, v[0].y, max(l.size for l in v),
                         " | ".join(l.text for l in v), cells=len(v)))
    return out


def _projection_gaps(intervals, min_gap):
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)
            if merged[i + 1][0] - merged[i][1] >= min_gap]


def _order(lines: list[_Line]) -> list[_Line]:
    """Decoupage XY recursif : gouttiere verticale (colonnes) ou horizontale."""
    if len(lines) <= 1:
        return lines
    # Gouttiere horizontale large d'abord : separe titre / blocs / pied.
    hgaps = _projection_gaps([(l.y - l.size, l.y) for l in lines], 26)
    vgaps = _projection_gaps([(l.x0, l.x1) for l in lines], 22)
    if vgaps:
        a, b = max(vgaps, key=lambda g: g[1] - g[0])
        left = [l for l in lines if l.x1 <= a + 1]
        right = [l for l in lines if l.x0 >= b - 1]
        if len(left) >= 2 and len(right) >= 2 and len(left) + len(right) == len(lines):
            ly = (min(l.y for l in left), max(l.y for l in left))
            ry = (min(l.y for l in right), max(l.y for l in right))
            overlap = min(ly[1], ry[1]) - max(ly[0], ry[0])
            span = max(ly[1], ry[1]) - min(ly[0], ry[0]) or 1
            if overlap / span > 0.25 and not hgaps:
                return _order(left) + _order(right)
    if hgaps:
        a, b = max(hgaps, key=lambda g: g[1] - g[0])
        top = [l for l in lines if l.y >= b - 1]
        bottom = [l for l in lines if l.y - l.size <= a + 1]
        if top and bottom and len(top) + len(bottom) == len(lines):
            return _order(top) + _order(bottom)
    if vgaps:
        a, b = max(vgaps, key=lambda g: g[1] - g[0])
        left = [l for l in lines if l.x1 <= a + 1]
        right = [l for l in lines if l.x0 >= b - 1]
        if left and right and len(left) + len(right) == len(lines):
            return _order(left) + _order(right)
    return sorted(lines, key=lambda l: (-l.y, l.x0))


def _blocks_from_lines(lines: list[_Line]) -> list[list[_Line]]:
    paras, cur, prev = [], [], None
    for ln in lines:
        if prev is not None:
            dy = prev.y - ln.y
            new_block = (
                ln.cells > 1 or prev.cells > 1
                or dy < 0                                   # remonte : nouvelle colonne
                or (abs(dy) < 2 and ln.x0 > prev.x0 + 80)   # cote a cote : autre colonne
                or dy > 1.75 * max(ln.size, prev.size)      # grand interligne
                or abs(ln.size - prev.size) > 3.5           # titre vs corps
            )
            if new_block and cur:
                paras.append(cur)
                cur = []
        cur.append(ln)
        prev = ln
    if cur:
        paras.append(cur)
    return paras


def _paragraphs_from_lines(lines: list[_Line]) -> list[str]:
    return [re.sub(r"\s+", " ", " ".join(l.text for l in b)).strip()
            for b in _blocks_from_lines(lines)]


def _paragraphs(text: str) -> list[str]:
    """Repli texte brut (v0.6) si les positions sont inexploitables."""
    blocks, cur = [], []
    for line in text.splitlines():
        if line.strip():
            cur.append(line.strip())
        elif cur:
            blocks.append(" ".join(cur))
            cur = []
    if cur:
        blocks.append(" ".join(cur))
    if len(blocks) == 1 and text.count("\n") >= 4:
        return [l.strip() for l in text.splitlines() if l.strip()]
    return blocks


# ------------------------------------------------------------------- en-tetes

def _norm_line(t: str) -> str:
    return re.sub(r"\d+", "#", t.strip().lower())


def _strip_headers_footers(pages_lines, heights):
    """Retire numeros de page isoles et lignes repetees en haut/bas."""
    counts: dict[str, int] = {}
    for lines, h in zip(pages_lines, heights, strict=False):
        for ln in lines:
            if ln.y > h - 64 or ln.y < 64:
                counts[_norm_line(ln.text)] = counts.get(_norm_line(ln.text), 0) + 1
    out = []
    for lines, h in zip(pages_lines, heights, strict=False):
        kept, header, footer = [], "", ""
        for ln in lines:
            edge = ln.y > h - 64 or ln.y < 64
            is_pagenum = bool(re.fullmatch(r"\d{1,4}", ln.text.strip()))
            repeated = counts.get(_norm_line(ln.text), 0) >= 3
            if edge and (is_pagenum or repeated):
                if ln.y > h / 2:
                    header = (header + " " + ln.text).strip()
                else:
                    footer = (footer + " " + ln.text).strip()
            else:
                kept.append(ln)
        out.append((kept, header, footer))
    return out


def _extract_toc(pages: list[PdfPage]) -> list[tuple[str, int]]:
    for p in pages:
        if not any(k in p.text.lower() for k in ("contents", "table of contents", "sommaire")):
            continue
        toc, titles, nums = [], [], []
        for y, line in p.lines:
            t = line.strip()
            if t.lower() in ("contents", "table of contents", "sommaire"):
                continue
            m = re.match(r"^(.*?)(?:[.\s]{2,}|\s)(\d{1,4})$", t)
            if re.fullmatch(r"\d{1,4}", t):
                nums.append((y, int(t)))
            elif m and len(m.group(1)) > 2 and not re.search(r"\d", m.group(1)):
                toc.append((m.group(1).strip(" ."), int(m.group(2))))
            elif t:
                titles.append((y, t))
        if titles and nums:
            paired = []
            for y, t in titles:
                near = [n for ny, n in nums if abs(ny - y) <= 3]
                paired.append((t, near[0] if near else None))
            if all(n is not None for _, n in paired):
                toc = paired
            elif len(titles) == len(nums):
                toc = [(t, n) for (_, t), (_, n) in zip(titles, nums, strict=False)]
        if toc:
            head = [p.paragraphs[0]] if p.paragraphs else []
            p.paragraphs = head + [f"{t} .... Page {n}" for t, n in toc]
            p.text = "\n".join(p.paragraphs)
            return toc
    return []


# ------------------------------------------------------------------------ OCR

def ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _ocr_page(page) -> str:
    """OCR de la plus grande image de la page (page scannee)."""
    from rapidocr_onnxruntime import RapidOCR
    import tempfile
    images = list(page.images)
    if not images:
        return ""
    img = max(images, key=lambda i: len(i.data))
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
        fh.write(img.data)
        path = fh.name
    result, _ = RapidOCR()(path)
    if not result:
        return ""
    # Tri lecture : haut -> bas, puis gauche -> droite.
    items = sorted(result, key=lambda r: (r[0][0][1], r[0][0][0]))
    return "\n".join(r[1] for r in items)


# -------------------------------------------------------------------- lecture

def read_pdf(path: str | Path, ocr: bool = False) -> PdfDocument:
    """Lit un PDF. ocr=True : tente l'OCR des pages image sans texte."""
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
        raw_pages = list(reader.pages)
    except PdfReadError:
        raise
    except Exception as exc:
        raise PdfReadError(f"PDF illisible ou corrompu ({p}) : {exc}") from exc
    if not raw_pages:
        raise PdfReadError(f"PDF sans page : {p}")

    pages_lines, heights, metas = [], [], []
    for page in raw_pages:
        height = float(page.mediabox.height)
        lines = _merge_tables(_segments(_fragments(page)))
        if not lines:                       # repli texte brut
            text = (page.extract_text() or "").strip()
            lines = [_Line(0, 500, height - 50 - 14 * i, 11, t)
                     for i, t in enumerate(text.splitlines()) if t.strip()]
        try:
            n_img = len(page.images)
        except Exception:
            n_img = 0
        pages_lines.append(lines)
        heights.append(height)
        metas.append(n_img)

    pages = []
    stripped = _strip_headers_footers(pages_lines, heights)
    for i, ((lines, header, footer), n_img) in enumerate(zip(stripped, metas, strict=False), start=1):
        ordered = _order(lines)
        blocks = _blocks_from_lines(ordered)
        paras = [re.sub(r"\s+", " ", " ".join(l.text for l in b)).strip() for b in blocks]
        # Lignes preservees dans le texte : la quarantaine injection juge ligne
        # par ligne, pas tout le paragraphe.
        text = "\n\n".join("\n".join(l.text for l in b) for b in blocks)
        page = PdfPage(number=i, text=text, paragraphs=paras, header=header,
                       footer=footer, image_count=n_img,
                       lines=[(l.y, l.text) for l in ordered])
        if n_img and len(text) < 20:
            page.needs_ocr = True
            if ocr and ocr_available():
                try:
                    ocr_text = _ocr_page(raw_pages[i - 1])
                except Exception:
                    ocr_text = ""
                if ocr_text.strip():
                    page.text = ocr_text.strip()
                    page.paragraphs = _paragraphs(page.text)
                    page.ocr_applied = True
                    page.needs_ocr = False
                    page.warnings.append(f"page {i} lue par OCR (scan)")
                else:
                    page.warnings.append(f"contenu image non lu page {i} (OCR sans resultat)")
            elif ocr:
                page.warnings.append(
                    f"contenu image non lu page {i} : OCR demande mais moteur absent "
                    "(pip install rapidocr-onnxruntime)")
            else:
                page.warnings.append(f"contenu image non lu page {i} (page scannee, OCR non demande)")
        elif n_img and len(text) < 300:
            page.warnings.append(
                f"contenu image possiblement non lu page {i} ({n_img} image(s), texte court)")
        pages.append(page)

    doc = PdfDocument(path=str(p), pages=pages)
    doc.toc = _extract_toc(pages)
    return doc
