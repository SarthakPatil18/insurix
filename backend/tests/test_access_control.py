"""Session isolation, sample-policy protection, and bill bounds."""

import io

import pymupdf as fitz
import pytest

from backend.core.config import settings
from backend.services.vector_service import get_in_memory_chunks


SESSION_A = {"x-session-id": "a" * 32}
SESSION_B = {"x-session-id": "b" * 32}

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"


def test_uploaded_document_is_hidden_from_other_sessions(client):
    files = {"file": ("test_policy.pdf", io.BytesIO(PDF_BYTES), "application/pdf")}
    uploaded = client.post("/api/documents/upload", files=files, headers=SESSION_A)
    assert uploaded.status_code == 201
    doc_id = uploaded.json()["document_id"]

    hidden = client.get(f"/api/documents/{doc_id}", headers=SESSION_B)
    assert hidden.status_code == 404

    visible = client.get(f"/api/documents/{doc_id}", headers=SESSION_A)
    assert visible.status_code == 200

    denied = client.delete(f"/api/documents/{doc_id}", headers=SESSION_B)
    assert denied.status_code == 404

    removed = client.delete(f"/api/documents/{doc_id}", headers=SESSION_A)
    assert removed.status_code == 204


def test_sample_policy_cannot_be_deleted(client):
    before = len(get_in_memory_chunks("star"))
    denied = client.delete("/api/documents/star", headers=SESSION_A)
    assert denied.status_code == 403
    assert len(get_in_memory_chunks("star")) == before
    summary = client.get("/api/policy/star/summary")
    assert summary.status_code == 200


def test_query_history_stays_inside_the_session(client):
    question = "Is a private knee question covered?"
    created = client.post("/api/query", json={"question": question, "policy_id": "star"}, headers=SESSION_A)
    assert created.status_code == 200

    other = client.get("/api/query/history", headers=SESSION_B)
    assert other.status_code == 200
    assert all(item["question"] != question for item in other.json())

    own = client.get("/api/query/history", headers=SESSION_A)
    assert any(item["question"] == question for item in own.json())


def test_negative_bill_is_rejected(client):
    res = client.post(
        "/api/estimate",
        json={
            "policy_id": "star",
            "treatment_id": "cataract",
            "cost": -1,
        },
        headers=SESSION_A,
    )
    assert res.status_code == 422


def test_pdf_over_page_cap_is_rejected(client, monkeypatch):
    monkeypatch.setattr(settings, "MAX_PDF_PAGES", 1)
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    payload = doc.tobytes()
    doc.close()
    files = {"file": ("long_policy.pdf", io.BytesIO(payload), "application/pdf")}
    res = client.post("/api/documents/upload", files=files, headers=SESSION_A)
    assert res.status_code == 422
    assert "page" in res.json()["error"]["message"].lower()
