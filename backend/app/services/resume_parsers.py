from dataclasses import dataclass
from io import BytesIO
from typing import Any

import pymupdf as fitz
from docx import Document


PARSER_VERSION = "local-parser-1.0"
MAX_EXTRACTED_TEXT_CHARS = 1_000_000


class DocumentParsingError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    page_count: int | None
    metadata: dict[str, Any]


def parse_pdf(data: bytes) -> ParsedDocument:
    try:
        with fitz.open(stream=data, filetype="pdf") as document:
            if document.needs_pass and not document.authenticate(""):
                raise DocumentParsingError("encrypted_pdf", "Password-protected PDFs are not supported.")
            if document.page_count == 0:
                raise DocumentParsingError("empty_document", "The PDF does not contain any pages.")
            text = "\n\n".join(page.get_text("text") for page in document).strip()
            metadata = _metadata(document.metadata)
            if len(text) > MAX_EXTRACTED_TEXT_CHARS:
                text = text[:MAX_EXTRACTED_TEXT_CHARS]
                metadata["text_truncated"] = True
            if not text and any(page.get_images() for page in document):
                raise DocumentParsingError(
                    "ocr_required",
                    "No embedded text was found. This may be a scanned PDF; OCR is required to read it.",
                )
            if not text:
                raise DocumentParsingError("empty_document", "No readable text was found in the PDF.")
            return ParsedDocument(text=text, page_count=document.page_count, metadata=metadata)
    except DocumentParsingError:
        raise
    except (fitz.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentParsingError("corrupt_document", "The PDF could not be read because it is invalid or corrupt.") from exc


def parse_docx(data: bytes) -> ParsedDocument:
    try:
        document = Document(BytesIO(data))
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        text = "\n".join(parts).strip()
        metadata = _metadata(
            {
                "title": document.core_properties.title,
                "author": document.core_properties.author,
                "subject": document.core_properties.subject,
            }
        )
        if len(text) > MAX_EXTRACTED_TEXT_CHARS:
            text = text[:MAX_EXTRACTED_TEXT_CHARS]
            metadata["text_truncated"] = True
        if not text:
            raise DocumentParsingError("empty_document", "No readable text was found in the DOCX document.")
        return ParsedDocument(text=text, page_count=None, metadata=metadata)
    except DocumentParsingError:
        raise
    except Exception as exc:
        raise DocumentParsingError("corrupt_document", "The DOCX document could not be read because it is invalid or corrupt.") from exc


def parse_document(data: bytes, file_format: str) -> ParsedDocument:
    if file_format == "pdf":
        return parse_pdf(data)
    if file_format == "docx":
        return parse_docx(data)
    raise DocumentParsingError("unsupported_format", "Only PDF and DOCX resumes can be parsed.")


def _metadata(values: dict[str, Any] | None) -> dict[str, Any]:
    if not values:
        return {}
    result: dict[str, Any] = {}
    for key in ("title", "author", "subject", "creator", "producer", "creationDate", "modDate"):
        value = values.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()[:500]
    return result
