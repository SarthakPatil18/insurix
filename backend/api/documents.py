"""Document Ingestion and Management API Endpoints."""

import asyncio
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from backend.api.deps import enforce_rate_limit, get_session_id
from backend.api.policy import get_policy_dict
from backend.core.config import settings
from backend.core.errors import (
    ForbiddenError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedMediaError,
    ValidationError,
)
from backend.models.schemas import DocumentDetailResponse, DocumentUploadResponse
from backend.services.pipeline import ingest_policy_pdf
from backend.services.vector_service import get_in_memory_chunks, register_in_memory_chunks

router = APIRouter(prefix="/api/documents", tags=["documents"])

# In-memory document registry for session documents
_documents_db: Dict[str, Dict[str, Any]] = {}
_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str) -> str:
    """Keeps a short PDF display name and drops path or control characters."""
    base = (name or "policy.pdf").replace("\\", "/").split("/")[-1]
    cleaned = _FILENAME_RE.sub("_", base).strip("._")[:100]
    if not cleaned:
        cleaned = "policy"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned


def _expired(created_at: datetime) -> bool:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created_at > timedelta(seconds=settings.SESSION_TTL)


def _drop_document(doc_id: str) -> None:
    _documents_db.pop(doc_id, None)
    register_in_memory_chunks(doc_id, [])


def _owned_document(doc_id: str, session_id: str) -> Dict[str, Any]:
    doc = _documents_db.get(doc_id)
    if not doc or doc.get("session_id") != session_id:
        raise NotFoundError(f"Document with ID '{doc_id}' not found.")
    created_at = doc.get("created_at")
    if isinstance(created_at, datetime) and _expired(created_at):
        _drop_document(doc_id)
        raise NotFoundError(f"Document with ID '{doc_id}' not found.")
    return doc


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and index policy PDF",
)
async def upload_document(
    file: UploadFile = File(...),
    session_id: str = Depends(get_session_id),
):
    enforce_rate_limit("upload", session_id)

    filename = safe_filename(file.filename or "policy.pdf")
    if not filename.lower().endswith(".pdf"):
        raise UnsupportedMediaError(f"File '{filename}' must be a PDF document.")

    contents = await file.read()
    if len(contents) > settings.MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError(f"File size ({len(contents)} bytes) exceeds maximum limit of 10 MB.")

    if len(contents) < 5:
        raise ValidationError("Uploaded file is empty or corrupted.")

    if not contents.startswith(b"%PDF-"):
        raise UnsupportedMediaError("Invalid document: missing %PDF- header magic bytes.")

    doc_id = str(uuid.uuid4())
    result = await asyncio.to_thread(ingest_policy_pdf, contents, filename, doc_id)

    _documents_db[doc_id] = {
        "document_id": doc_id,
        "session_id": session_id,
        "file_name": filename,
        "pages": result.pages,
        "chunks": result.chunks_count,
        "status": result.status,
        "created_at": datetime.now(timezone.utc),
    }

    return DocumentUploadResponse(
        document_id=result.document_id,
        file_name=result.file_name,
        pages=result.pages,
        chunks=result.chunks_count,
        status=result.status,
        degraded=result.degraded,
    )


@router.get(
    "/{id}",
    response_model=DocumentDetailResponse,
    summary="Get document details",
)
async def get_document(id: str, session_id: str = Depends(get_session_id)):
    sample = get_policy_dict(id)
    if sample:
        chunks = get_in_memory_chunks(id)
        return DocumentDetailResponse(
            document_id=id,
            status="indexed",
            pages=max((c.get("page", 1) for c in chunks), default=1),
            chunks=len(chunks),
            summary={"source": "preloaded_sample"},
        )

    doc = _owned_document(id, session_id)
    return DocumentDetailResponse(
        document_id=doc["document_id"],
        status=doc["status"],
        pages=doc["pages"],
        chunks=doc["chunks"],
        summary={"file_name": doc["file_name"]},
    )


@router.delete(
    "/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete uploaded document",
)
async def delete_document(id: str, session_id: str = Depends(get_session_id)):
    if get_policy_dict(id):
        raise ForbiddenError("Sample policies cannot be deleted.")

    _owned_document(id, session_id)
    _drop_document(id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
