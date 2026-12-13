#!/usr/bin/env python3
"""
Extraction de texte des documents bureautiques (Word / PDF / Excel / PowerPoint)
pour introspection et anonymisation par le LLM local AVANT tout envoi cloud.

Chaque format a sa lib, importée PARESSEUSEMENT : si elle manque, on dégrade
proprement (message clair, pas de crash) — principe « manquant → on désactive ».

    python-docx (docx) · pymupdf ou pdfplumber (pdf) · openpyxl (xlsx) · python-pptx (pptx)
"""

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("documents")

BUREAUTIQUE = {".docx", ".pdf", ".xlsx", ".pptx"}
# Fichiers lisibles tels quels. Ils comptent comme des documents : sans eux, un
# .txt ou un .csv cité à l'oral n'aurait pas de contenu à transmettre, et les
# régimes de confidentialité (résumé, anonymisation) ne pourraient pas s'y
# appliquer — donc le fichier serait bloqué faute de pouvoir être filtré.
TEXTE = {".txt", ".md", ".csv", ".log", ".json", ".yaml", ".yml", ".xml",
         ".html", ".htm", ".py", ".sql", ".ini", ".cfg", ".rst"}
SUPPORTED = BUREAUTIQUE | TEXTE


def is_document(path: str) -> bool:
    return Path(path).suffix.lower() in SUPPORTED


def extract_text(path: str) -> Optional[str]:
    """Texte brut d'un document (ou None si format non géré / lib absente)."""
    ext = Path(path).suffix.lower()
    if ext in TEXTE:
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.error(f"Lecture {ext} échouée ({e}).")
            return None
    try:
        if ext == ".docx":
            return _docx(path)
        if ext == ".pdf":
            return _pdf(path)
        if ext == ".xlsx":
            return _xlsx(path)
        if ext == ".pptx":
            return _pptx(path)
    except ImportError as e:
        logger.warning(f"Extraction {ext} indisponible (lib manquante : {e}).")
        return None
    except Exception as e:
        logger.error(f"Extraction {ext} échouée ({e}).")
        return None
    logger.info(f"Format non géré : {ext}")
    return None


def _docx(path: str) -> str:
    from docx import Document
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append("\t".join(cells))
    return "\n".join(parts)


def _pdf(path: str) -> str:
    try:
        import fitz  # pymupdf
        with fitz.open(path) as d:
            return "\n".join(page.get_text() for page in d)
    except ImportError:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n".join((pg.extract_text() or "") for pg in pdf.pages)


def _xlsx(path: str) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"# Feuille : {ws.title}")
        for row in ws.iter_rows(values_only=True):
            vals = [str(c) for c in row if c is not None]
            if vals:
                out.append("\t".join(vals))
    return "\n".join(out)


def _pptx(path: str) -> str:
    from pptx import Presentation
    prs = Presentation(path)
    out = []
    for i, slide in enumerate(prs.slides, 1):
        out.append(f"# Diapositive {i}")
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    t = "".join(run.text for run in para.runs).strip()
                    if t:
                        out.append(t)
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        txt = extract_text(sys.argv[1])
        print(txt[:2000] if txt else "(rien extrait)")
