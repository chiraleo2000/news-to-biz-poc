from __future__ import annotations

import io
import json
import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import magic
import pytesseract
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from PIL import Image
from pypdf import PdfReader

logger = logging.getLogger(__name__)

SUPPORTED_MIMES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/html",
    "text/plain",
    "text/markdown",
    "text/csv",
    "application/csv",
    "application/json",
    "image/png",
    "image/jpeg",
    "application/zip",
    "application/x-zip-compressed",
}

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".html", ".htm"}


class UnsupportedFileError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ParsedDocument:
    text: str
    pages: list[dict[str, Any]]
    page_breaks: list[int]
    detected_mime: str
    ocr_used: bool = False


def detect_mime(data: bytes, filename: str = "") -> str:
    detected = magic.from_buffer(data[:4096], mime=True) or "application/octet-stream"
    ext = Path(filename).suffix.lower()
    ext_map = {
        ".html": "text/html",
        ".htm": "text/html",
        ".md": "text/markdown",
        ".csv": "text/csv",
        ".json": "application/json",
    }
    if detected == "text/plain" and ext in ext_map:
        return ext_map[ext]
    if detected in ("application/octet-stream", "application/zip") and ext == ".zip":
        return "application/zip"
    if detected == "application/octet-stream" and ext in TEXT_EXTENSIONS:
        return "text/plain"
    return detected


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp874", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def unpack_zip_entries(data: bytes, max_entries: int = 50) -> list[tuple[str, bytes, str]]:
    entries: list[tuple[str, bytes, str]] = []
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > max_entries:
            raise UnsupportedFileError("ZIP_TOO_MANY_FILES", f"ZIP contains {len(infos)} files (max {max_entries})")
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise UnsupportedFileError("ZIP_UNSAFE_PATH", f"Unsafe path in ZIP: {info.filename}")
            base = Path(name).name
            if not base or base.startswith("."):
                continue
            raw = zf.read(info)
            mime = detect_mime(raw, base)
            if mime not in SUPPORTED_MIMES or mime in ("application/zip", "application/x-zip-compressed"):
                raise UnsupportedFileError("UNSUPPORTED_MIME", f"Unsupported file '{base}' ({mime}) in ZIP")
            entries.append((base, raw, mime))
    return entries


def _parse_pdf(data: bytes, detected: str) -> ParsedDocument:
    reader = PdfReader(io.BytesIO(data))
    pages: list[dict[str, Any]] = []
    chunks_txt: list[str] = []
    page_breaks: list[int] = []
    cursor = 0
    ocr_used = False
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if len(txt) < 10:
            for img_file in getattr(page, "images", []):
                try:
                    img = Image.open(io.BytesIO(img_file.data))
                    ocr_txt = cast(str, pytesseract.image_to_string(img, lang="tha+eng")).strip()
                    if ocr_txt:
                        txt = (txt + "\n" + ocr_txt).strip()
                        ocr_used = True
                except Exception as exc:
                    logger.debug("PDF inline image OCR skipped on page %s: %s", idx, exc)
        pages.append({"page": idx, "text": txt})
        page_breaks.append(cursor)
        chunks_txt.append(txt)
        cursor += len(txt) + 2
    return ParsedDocument(
        text="\n\n".join(chunks_txt).strip(),
        pages=pages,
        page_breaks=page_breaks,
        detected_mime=detected,
        ocr_used=ocr_used,
    )


def _parse_docx(data: bytes, detected: str) -> ParsedDocument:
    doc = DocxDocument(io.BytesIO(data))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            row_txt = " | ".join(cell.text.strip() for cell in row.cells)
            if row_txt.strip(" |"):
                parts.append(row_txt)
    full = "\n".join(parts)
    return ParsedDocument(text=full, pages=[{"page": 1, "text": full}], page_breaks=[0], detected_mime=detected)


def parse_document_bytes(data: bytes, filename: str) -> ParsedDocument:
    detected = detect_mime(data, filename)
    if detected not in SUPPORTED_MIMES:
        raise UnsupportedFileError("UNSUPPORTED_MIME", f"Unsupported MIME type '{detected}' for '{filename}'")

    ext = Path(filename).suffix.lower()
    if detected == "application/pdf" or ext == ".pdf":
        return _parse_pdf(data, detected)
    if detected == "application/vnd.openxmlformats-officedocument.wordprocessingml.document" or ext == ".docx":
        return _parse_docx(data, detected)
    if detected in ("image/png", "image/jpeg") or ext in (".png", ".jpg", ".jpeg"):
        img = Image.open(io.BytesIO(data))
        txt = cast(str, pytesseract.image_to_string(img, lang="tha+eng")).strip()
        return ParsedDocument(text=txt, pages=[{"page": 1, "text": txt}], page_breaks=[0], detected_mime=detected, ocr_used=True)
    if detected == "text/html" or ext in (".html", ".htm"):
        soup = BeautifulSoup(_decode_text(data), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        txt = soup.get_text(separator="\n").strip()
        return ParsedDocument(text=txt, pages=[{"page": 1, "text": txt}], page_breaks=[0], detected_mime=detected)
    if detected == "application/json" or ext == ".json":
        raw_txt = _decode_text(data)
        try:
            txt = json.dumps(json.loads(raw_txt), ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.debug("JSON pretty-format fallback: %s", exc)
            txt = raw_txt
        return ParsedDocument(text=txt, pages=[{"page": 1, "text": txt}], page_breaks=[0], detected_mime=detected)

    txt = _decode_text(data)
    return ParsedDocument(text=txt, pages=[{"page": 1, "text": txt}], page_breaks=[0], detected_mime=detected)
