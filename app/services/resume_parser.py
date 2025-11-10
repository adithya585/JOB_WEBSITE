from typing import Optional
from io import BytesIO

from PyPDF2 import PdfReader
from docx import Document


def extract_text(file_bytes: bytes, filename: Optional[str] = None, content_type: Optional[str] = None) -> str:
    name = (filename or "").lower()
    ctype = (content_type or "").lower()

    if name.endswith(".pdf") or "pdf" in ctype:
        return _extract_pdf(file_bytes)
    if name.endswith(".docx") or "word" in ctype or "officedocument" in ctype:
        return _extract_docx(file_bytes)

    # Fallback: try to decode as text
    try:
        return file_bytes.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _extract_pdf(file_bytes: bytes) -> str:
    text_parts = []
    reader = PdfReader(BytesIO(file_bytes))
    for page in reader.pages:
        try:
            text_parts.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(text_parts)


def _extract_docx(file_bytes: bytes) -> str:
    text_parts = []
    with BytesIO(file_bytes) as buf:
        doc = Document(buf)
        for para in doc.paragraphs:
            text_parts.append(para.text or "")
    return "\n".join(text_parts)
