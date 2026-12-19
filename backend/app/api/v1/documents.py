import hashlib
import logging
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_owned_chat_session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.document import Document
from app.models.session import ChatSession
from app.models.user import User
from app.rag.embeddings import GeminiEmbeddingService
from app.rag.pdf_processing import chunk_pdf_pages, extract_pdf_pages
from app.rag.vector_store import ChromaVectorStore, get_vector_store
from app.schemas.documents import DocumentResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions/{session_id}/documents", tags=["documents"])


def get_embedding_service(settings: Settings = Depends(get_settings)) -> GeminiEmbeddingService:
    return GeminiEmbeddingService(settings)


@router.get("", response_model=list[DocumentResponse])
async def list_documents(
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
) -> list[Document]:
    result = await db.scalars(
        select(Document).where(Document.session_id == session.id).order_by(Document.created_at.desc())
    )
    return list(result.all())


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    session: ChatSession = Depends(get_owned_chat_session),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embeddings: GeminiEmbeddingService = Depends(get_embedding_service),
    vectors: ChromaVectorStore = Depends(get_vector_store),
) -> Document:
    filename = Path(file.filename or "document.pdf").name.strip()[:255]
    if not filename.lower().endswith(".pdf") or file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(status_code=415, detail="Upload a PDF file.")

    max_bytes = settings.MAX_PDF_SIZE_MB * 1024 * 1024
    data = await file.read(max_bytes + 1)
    await file.close()
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"PDF must be no larger than {settings.MAX_PDF_SIZE_MB} MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF.")
    digest = hashlib.sha256(data).hexdigest()
    existing = await db.scalar(
        select(Document).where(
            Document.user_id == current_user.id,
            Document.session_id == session.id,
            Document.sha256 == digest,
            Document.status == "ready",
        )
    )
    if existing:
        return existing

    doc_id = uuid.uuid4()
    key = f"{doc_id.hex}.pdf"
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    stored_path = upload_root / key
    document = Document(
        id=doc_id,
        user_id=current_user.id,
        session_id=session.id,
        filename=filename,
        storage_key=key,
        sha256=digest,
        file_size=len(data),
        status="processing",
    )
    db.add(document)
    await db.commit()
    try:
        stored_path.write_bytes(data)
        pages = extract_pdf_pages(data)
        chunks = chunk_pdf_pages(
            pages,
            document_id=doc_id,
            chunk_size=settings.PDF_CHUNK_SIZE,
            overlap=settings.PDF_CHUNK_OVERLAP,
        )
        if not chunks:
            raise ValueError("This PDF does not contain enough text to index.")
        vectors_data = await embeddings.embed_documents([chunk.text for chunk in chunks])
        await vectors.add_chunks(
            ids=[chunk.id for chunk in chunks],
            texts=[chunk.text for chunk in chunks],
            embeddings=vectors_data,
            metadatas=[
                {
                    "user_id": str(current_user.id),
                    "session_id": str(session.id),
                    "document_id": str(doc_id),
                    "filename": filename,
                    "page_number": chunk.page_number,
                }
                for chunk in chunks
            ],
        )
        document.page_count = len(pages)
        document.chunk_count = len(chunks)
        document.status = "ready"
        await db.commit()
        await db.refresh(document)
        return document
    except ValueError as exc:
        await db.delete(document)
        await db.commit()
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        try:
            await vectors.delete_document(user_id=str(current_user.id), document_id=str(doc_id))
        except Exception:
            logger.exception("Unable to clean up vector records for failed document %s", doc_id)
        await db.delete(document)
        await db.commit()
        stored_path.unlink(missing_ok=True)
        if hasattr(exc, "status_code") and hasattr(exc, "message"):
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        logger.exception("Document indexing failed for document %s (%s)", doc_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="PDF indexing failed. Check AI and vector service configuration.") from exc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    vectors: ChromaVectorStore = Depends(get_vector_store),
) -> None:
    document = await db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.user_id == current_user.id,
            Document.session_id == session.id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        await vectors.delete_document(user_id=str(current_user.id), document_id=str(document.id))
    except Exception as exc:
        logger.exception("Vector deletion failed for document %s", document.id)
        raise HTTPException(status_code=503, detail="Document vectors could not be removed; try again shortly.") from exc
    storage_path = Path(settings.UPLOAD_DIR).resolve() / document.storage_key
    storage_path.unlink(missing_ok=True)
    await db.delete(document)
    await db.commit()
