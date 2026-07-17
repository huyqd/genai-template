"""Attachment parsing — layout-preserving, deterministic, NO LLM.

The dividing line: XLSX is *structured* — parse it, don't "read" it. PDFs go through
PyMuPDF4LLM (PDF->Markdown, preserves tables & reading order); PPTX/XLSX through their
native libraries. In a production LangGraph deployment these would be the ``Send``
fan-out workers of the attachment-extraction node — one per attachment.
"""

from __future__ import annotations

from pathlib import Path


def parse_pdf(path: str | Path) -> str:
    """PDF -> Markdown, preserving tables and reading order (PyMuPDF4LLM)."""
    import pymupdf4llm

    return pymupdf4llm.to_markdown(str(path))


def parse_pptx(path: str | Path) -> str:
    """PPTX -> text: title + body text + any tables, slide by slide (python-pptx)."""
    from pptx import Presentation

    prs = Presentation(str(path))
    out: list[str] = []
    for i, slide in enumerate(prs.slides, start=1):
        out.append(f"### Slide {i}")
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text)
                if text.strip():
                    out.append(text)
            if shape.has_table:
                tbl = shape.table
                rows = [
                    " | ".join(cell.text for cell in row.cells) for row in tbl.rows
                ]
                out.append("\n".join(rows))
    return "\n\n".join(out)


def parse_xlsx(path: str | Path) -> str:
    """XLSX -> Markdown tables per sheet (openpyxl + pandas). Structured, not 'read'."""
    import pandas as pd

    sheets = pd.read_excel(str(path), sheet_name=None, engine="openpyxl")
    out: list[str] = []
    for name, df in sheets.items():
        out.append(f"### Sheet: {name}")
        out.append(df.to_markdown(index=False))
    return "\n\n".join(out)


_DISPATCH = {".pdf": parse_pdf, ".pptx": parse_pptx, ".xlsx": parse_xlsx}


def parse_attachment(path: str | Path) -> dict:
    """Dispatch on extension. Returns an attachment dict for the ``attachments`` reducer."""
    path = Path(path)
    ext = path.suffix.lower()
    parser = _DISPATCH.get(ext)
    if parser is None:
        return {"filename": path.name, "type": ext, "text": "", "error": f"unsupported type {ext}"}
    try:
        return {"filename": path.name, "type": ext, "text": parser(path), "error": None}
    except Exception as e:  # noqa: BLE001 — surface parse errors as data, don't crash the graph
        return {"filename": path.name, "type": ext, "text": "", "error": str(e)}
