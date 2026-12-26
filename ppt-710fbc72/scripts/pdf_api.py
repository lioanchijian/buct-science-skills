"""Use the current PyMuPDF namespace, retaining existing Linux installations with the legacy name."""
try:
    import pymupdf as fitz
except ModuleNotFoundError as exc:
    if exc.name!='pymupdf':raise
    import fitz
