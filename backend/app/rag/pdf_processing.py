from dataclasses import dataclass
import re
import uuid

import pymupdf


@dataclass(frozen=True, slots=True)
class PdfChunk:
    id: str
    text: str
    page_number: int


def extract_pdf_pages(data: bytes) -> list[tuple[int, str]]:
    """Extract normalized, non-empty text page by page; never log document contents."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            pages = [(i + 1, clean_pdf_text(page.get_text("text"))) for i, page in enumerate(pdf)]
    except Exception as exc:
        raise ValueError("The uploaded file is not a readable PDF.") from exc
    if not pages or not any(text for _, text in pages):
        raise ValueError("This PDF does not contain extractable text.")
    return pages


def clean_pdf_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("\u00ad", "")
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def chunk_pdf_pages(
    pages: list[tuple[int, str]],
    *,
    document_id: uuid.UUID | str,
    chunk_size: int = 1200,
    overlap: int = 180,
) -> list[PdfChunk]:
    """Split each page into deterministic overlapping chunks with page-level citations."""
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than the chunk size.")
    result: list[PdfChunk] = []
    seen: set[str] = set()
    step = chunk_size - overlap
    for page_number, raw_text in pages:
        text = clean_pdf_text(raw_text)
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start, end)
                if boundary > start + chunk_size // 2:
                    end = boundary
            chunk = text[start:end].strip()
            normalized = re.sub(r"\s+", " ", chunk).casefold()
            if chunk and normalized not in seen:
                seen.add(normalized)
                result.append(PdfChunk(f"{document_id}:{len(result)}", chunk, page_number))
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
    return result
