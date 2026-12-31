"""Module connaissance (v0.8) : lecture PDF texte + images/schemas + fiche."""
from ai_commander.knowledge.fiche import norm, scan_injection, store_in_memory, verify_fiche
from ai_commander.knowledge.images import (
    EmbeddedImage, PageVisual, VisualInventory, description_element,
    extract_images, ocr_elements, ocr_image, render_page,
    scan_visual_injection, visual_inventory,
)
from ai_commander.knowledge.pdf_reader import (
    Chunk, PdfDocument, PdfPage, PdfReadError, ocr_available, read_pdf,
    split_document, verify_coverage,
)

__all__ = ["Chunk", "PdfDocument", "PdfPage", "PdfReadError", "ocr_available",
           "read_pdf", "split_document", "verify_coverage",
           "norm", "scan_injection", "store_in_memory", "verify_fiche",
           "EmbeddedImage", "PageVisual", "VisualInventory", "description_element",
           "extract_images", "ocr_elements", "ocr_image", "render_page",
           "scan_visual_injection", "visual_inventory"]
