import json
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.persistence.models import ClientProductState, DataSnapshot, DataSource, EvidenceItem, SourceObservation
from app.services import document_import, document_payloads
from app.services.document_fragments import read_fragments
from app.services.document_pdf import _image_coverage
from app.settings import settings


def _pdf(*page_contents: str, crop: str = "") -> bytes:
    page_numbers = [4 + i * 2 for i in range(len(page_contents))]
    kids = " ".join(f"{number} 0 R" for number in page_numbers)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_contents)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, content in zip(page_numbers, page_contents, strict=True):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] {crop}"
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {number + 1} 0 R >>".encode()
        )
        stream = content.encode()
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    result = BytesIO()
    result.write(b"%PDF-1.4\n")
    offsets = [0]
    for i, data in enumerate(objects, start=1):
        offsets.append(result.tell())
        result.write(f"{i} 0 obj\n".encode() + data + b"\nendobj\n")
    xref = result.tell()
    result.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.write(f"{offset:010} 00000 n \n".encode())
    result.write(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return result.getvalue()


def _line(text: str, x: int, y: int, size: int = 11) -> str:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({escaped}) Tj ET\n"


def _approve(monkeypatch, content):
    monkeypatch.setattr(settings, "document_llm_enabled", True)
    monkeypatch.setattr(settings, "document_llm_approved_sha256", sha256(content).hexdigest())
    monkeypatch.setattr(document_payloads, "fragment_tokens", lambda text: 500)


def _preview(api_client, content, **fields):
    origin = settings.allowed_origin
    return api_client.post(f"{origin}/api/v1/imports/preview", headers={"Origin": origin},
                           files={"file": ("register.pdf", content, "application/pdf")}, data=fields)


def test_pdf_text_path_confirms_and_keeps_page_coordinates_in_database(api_client, db_session, monkeypatch):
    data = _pdf(_line("Client ID: DEMO-PDF. Client name: Sample Lab.", 56, 760),
                _line("Employee count: 28. Snapshot date: 2026-11-30.", 56, 760))
    _approve(monkeypatch, data)
    call_count = 0

    def remote(payload):
        nonlocal call_count
        call_count += 1
        fragments = json.loads(payload)["fragments"]
        values = [("source_client_id", "DEMO-PDF"), ("client_name", "Sample Lab"),
                  ("employee_count", "28"), ("snapshot_date", "2026-11-30")]
        facts = [{"field": field, "value": value, "quote": value,
                  "locator": next(fragment["locator"] for fragment in fragments if value in fragment["text"])}
                 for field, value in values]
        return {"rows": [{"fields": facts[:3]}], "snapshot_dates": facts[3:]}, {"model": "test"}

    monkeypatch.setattr(document_import, "request_document_fields", remote)
    response = _preview(api_client, data)
    assert response.status_code == 201
    preview = response.json()
    assert preview["can_confirm"]
    assert preview["rows"][0]["employee_count"] == "28"
    source = preview["field_sources"][0]["employee_count"]
    assert source["page"] == 2
    assert len(source["bbox"]) == 4 and source["bbox"][2] > source["bbox"][0]
    assert preview["suggested_snapshot_date"] == "2026-11-30"

    origin = settings.allowed_origin
    confirmed = api_client.post(f"{origin}/api/v1/snapshots", headers={"Origin": origin, "Idempotency-Key": str(uuid4())}, json={
        "preview_id": preview["preview_id"], "column_mapping": {}, "snapshot_date": "2026-11-30",
        "accepted_warnings": preview["warnings"], "demo_role": "administrator",
    })
    assert confirmed.status_code == 201
    assert db_session.get(DataSnapshot, UUID(confirmed.json()["snapshot_id"])) is not None
    observation = db_session.scalar(select(SourceObservation))
    assert observation.metadata_json["field_sources"]["employee_count"] == source
    evidence = db_session.scalar(select(EvidenceItem).where(EvidenceItem.evidence_kind == "employee_count"))
    assert evidence.data_mode == observation.data_mode == db_session.get(DataSource, observation.source_id).data_mode == "upload"
    assert evidence.source_observation_id == observation.observation_id
    assert evidence.exact_excerpt == source["quote"] and evidence.excerpt_sha256 == source["excerpt_sha256"]
    assert evidence.metadata_json == {**source, "value": "28"}
    assert {state.data_mode for state in db_session.scalars(select(ClientProductState))} == {"upload"}
    assert call_count == 1


@pytest.mark.parametrize(("data", "code"), [
    (b"this is not a PDF", "PDF_SIGNATURE_INVALID"),
    (b"%PDF-1.4\ninvalid file", "PDF_INVALID"),
    (_pdf("30 20 520 780 re S"), "PDF_TEXT_LAYER_REQUIRED"),
])
def test_pdf_failure_happens_before_network(api_client, monkeypatch, data, code):
    _approve(monkeypatch, data)
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: pytest.fail("unexpected LLM call"))
    response = _preview(api_client, data)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_pdf_page_limit_happens_before_network(api_client, monkeypatch):
    data = _pdf(*(_line("Text page", 40, 750),) * 81)
    _approve(monkeypatch, data)
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: pytest.fail("unexpected LLM call"))
    response = _preview(api_client, data, extraction_mode="document")
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PDF_PAGE_LIMIT"


def test_pdf_staggered_columns_do_not_share_a_client_scope():
    blocks = []
    left = ["First client", "DEMO-LEFT", "Alpha Company", "Employee count: 38", "DMS: present"]
    right = ["Second client", "DEMO-RIGHT", "Beta Company", "Employee count: 11", "DMS: absent"]
    for x, y, column in [(55, 730, left), (325, 720, right)]:
        blocks.extend(_line(text, x, y - n * 23, size=16 if n == 0 else 11) for n, text in enumerate(column))
    fragments, _ = read_fragments("pdf", _pdf("".join(blocks)), max_rows=100, max_chars=10_000)
    scopes = {item.text: item.scope for item in fragments}
    assert scopes["Alpha Company"] == scopes["DEMO-LEFT"]
    assert scopes["Beta Company"] == scopes["DEMO-RIGHT"]
    assert scopes["DEMO-LEFT"] != scopes["DEMO-RIGHT"]


def _ruled(rows):
    edges = [50, 150, 350, 460, 540]
    upper, step = 755, 23
    lower = upper - step * len(rows)
    strokes = [f"{x} {lower} m {x} {upper} l S" for x in edges]
    strokes.extend(f"{edges[0]} {y} m {edges[-1]} {y} l S" for y in range(lower, upper + 1, step))
    text = [_line(value, edges[col] + 6, upper - row * step - 14)
            for row, values in enumerate(rows) for col, value in enumerate(values) if value]
    return "\n".join(strokes + text)


def test_pdf_continuation_retains_physical_location_and_uses_original_labels():
    first = _ruled([("Client ID", "Company", "Employee count", "DMS"), ("DEMO-ONE", "Alpha Lab", "18", "present")])
    next_page = _ruled([("DEMO-TWO", "Beta Lab", "11", "absent"), ("", "Other Lab", "22", "present")])
    third = _ruled([("Client ID", "Company", "Employee count", "NS"), ("DEMO-THREE", "Gamma Lab", "91", "present")])
    fragments, _ = read_fragments("pdf", _pdf(first, next_page, third), max_rows=100, max_chars=15_000)
    by_value = {item.text: item for item in fragments}
    assert by_value["DEMO-TWO"].table == by_value["DEMO-ONE"].table
    assert by_value["DEMO-TWO"].row == 3
    assert by_value["DEMO-TWO"].page == 2
    assert by_value["DEMO-THREE"].table != by_value["DEMO-ONE"].table


def test_pdf_crop_excludes_invisible_text():
    data = _pdf(_line("Visible fact", 60, 720) + _line("Hidden printer note", 57, 30),
                crop="/CropBox [45 60 550 800] ")
    fragments, _ = read_fragments("pdf", data, max_rows=100, max_chars=5_000)
    assert [item.text for item in fragments] == ["Visible fact"]


def test_pdf_tiled_image_coverage_does_not_double_count_overlapping_tiles():
    assert _image_coverage([(0, 0, 10, 10), (5, 0, 15, 10), (0, 10, 15, 20)]) == 300
