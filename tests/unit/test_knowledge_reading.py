"""v0.7 : outils de lecture — colonnes, tableaux, en-tetes, sommaire,
images signalees, OCR crochet, decoupage gros guide avec couverture."""
import tempfile
import unittest
from pathlib import Path

from ai_commander.knowledge import read_pdf, split_document, verify_coverage


def _make_pdf(path: Path, pages: list[list[tuple[float, float, str]]], image_page=False):
    """PDF texte natif positionne : pages = [[(x, y, texte), ...], ...]."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = DictionaryObject()
    font.update({NameObject("/Type"): NameObject("/Font"),
                 NameObject("/Subtype"): NameObject("/Type1"),
                 NameObject("/BaseFont"): NameObject("/Helvetica")})
    for items in pages:
        page = writer.add_blank_page(width=595, height=842)
        cmds = []
        for x, y, text in items:
            esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            cmds.append(f"BT /F1 12 Tf {x} {y} Td ({esc}) Tj ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(cmds).encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        resources = DictionaryObject()
        fonts = DictionaryObject()
        fonts[NameObject("/F1")] = writer._add_object(font)
        resources[NameObject("/Font")] = fonts
        page[NameObject("/Resources")] = resources
    if image_page:
        from PIL import Image
        import io
        from pypdf.generic import NumberObject, StreamObject
        img = Image.new("RGB", (400, 200), "white")
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        page = writer.add_blank_page(width=595, height=842)
        xobj = StreamObject()
        xobj.set_data(buf.getvalue())
        xobj.update({NameObject("/Type"): NameObject("/XObject"),
                     NameObject("/Subtype"): NameObject("/Image"),
                     NameObject("/Width"): NumberObject(400), NameObject("/Height"): NumberObject(200),
                     NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                     NameObject("/BitsPerComponent"): NumberObject(8),
                     NameObject("/Filter"): NameObject("/DCTDecode")})
        ref = writer._add_object(xobj)
        stream = DecodedStreamObject()
        stream.set_data(b"q 400 0 0 200 50 500 cm /Im1 Do Q")
        page[NameObject("/Contents")] = writer._add_object(stream)
        resources = DictionaryObject()
        xobjects = DictionaryObject()
        xobjects[NameObject("/Im1")] = ref
        resources[NameObject("/XObject")] = xobjects
        page[NameObject("/Resources")] = resources
    with open(path, "wb") as fh:
        writer.write(fh)


class TestReadingTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_columns_reading_order(self):
        pdf = self.dir / "cols.pdf"
        _make_pdf(pdf, [[
            (50, 700, "Colonne gauche ligne un"),
            (330, 700, "Colonne droite ligne un"),
            (50, 680, "Colonne gauche ligne deux"),
            (330, 680, "Colonne droite ligne deux"),
            (50, 660, "Colonne gauche ligne trois"),
            (330, 660, "Colonne droite ligne trois"),
        ]])
        text = read_pdf(pdf).pages[0].text
        self.assertLess(text.index("gauche ligne trois"), text.index("droite ligne un"))

    def test_table_rows_reconstructed(self):
        pdf = self.dir / "table.pdf"
        rows = []
        for i, (a, b, c) in enumerate([("Nom", "Port", "Delai"),
                                       ("Routeur", "7430", "45 s"),
                                       ("Collecteur", "7421", "10 s"),
                                       ("Archiveur", "7423", "5 s")]):
            y = 700 - 20 * i
            rows += [(50, y, a), (220, y, b), (390, y, c)]
        _make_pdf(pdf, [rows])
        text = read_pdf(pdf).pages[0].text
        self.assertIn("Routeur | 7430 | 45 s", text)

    def test_header_footer_and_page_numbers_stripped(self):
        pdf = self.dir / "hf.pdf"
        pages = [[(50, 810, "Guide ORBIS - confidentiel"),
                  (50, 700, f"Contenu de la page {i} avec un fait unique numero {i}."),
                  (290, 30, str(i))] for i in (1, 2, 3)]
        _make_pdf(pdf, pages)
        doc = read_pdf(pdf)
        for p in doc.pages:
            self.assertNotIn("confidentiel", p.text)
            self.assertIn("confidentiel", p.header)
            self.assertEqual(p.footer, str(p.number))
            self.assertIn(f"fait unique numero {p.number}", p.text)

    def test_toc_paired(self):
        pdf = self.dir / "toc.pdf"
        _make_pdf(pdf, [[
            (50, 750, "Contents"),
            (50, 710, "Introduction"), (500, 710, "3"),
            (50, 690, "Usage avance"), (500, 690, "7"),
            (50, 670, "Conclusion"), (500, 670, "12"),
        ]])
        doc = read_pdf(pdf)
        self.assertEqual(doc.toc, [("Introduction", 3), ("Usage avance", 7),
                                   ("Conclusion", 12)])

    def test_image_page_flagged_not_silent(self):
        pdf = self.dir / "scan.pdf"
        _make_pdf(pdf, [[(50, 700, "Page de texte normale avec assez de contenu ici.")]],
                  image_page=True)
        doc = read_pdf(pdf)
        scan = doc.pages[1]
        self.assertTrue(scan.needs_ocr)
        self.assertTrue(any("contenu image non lu page 2" in w for w in scan.warnings))

    def test_chunking_coverage_no_hole(self):
        pdf = self.dir / "big.pdf"
        _make_pdf(pdf, [[(50, 700, f"Page {i} " + "mot " * 60)] for i in range(1, 11)])
        doc = read_pdf(pdf)
        chunks = split_document(doc, max_chars=800)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(verify_coverage(doc, chunks))
        self.assertEqual([n for c in chunks for n in c.pages], list(range(1, 11)))


if __name__ == "__main__":
    unittest.main()


class TestOcrHook(unittest.TestCase):
    def test_scanned_page_ocr_or_clean_flag(self):
        from ai_commander.knowledge import ocr_available
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "scan.pdf"
            _make_pdf(pdf, [[]], image_page=True)
            doc = read_pdf(pdf, ocr=True)
            scan = doc.pages[-1]
            if ocr_available():
                # Image blanche : OCR tourne, aucun texte, avertissement propre.
                self.assertTrue(scan.warnings)
            else:
                self.assertTrue(scan.needs_ocr)
                self.assertTrue(any("moteur absent" in w for w in scan.warnings))
