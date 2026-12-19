import io

from app.services.attachments import MAX_ATTACHMENT_BYTES, AttachmentError, extract_text


def test_extract_text_file() -> None:
    result = extract_text("meeting.md", b"# Meeting\nAction: send report tomorrow.\n\n\nFollow up next week.")

    assert result.kind == "text"
    assert result.filename == "meeting.md"
    assert "send report tomorrow" in result.text
    assert "\n\n\n" not in result.text
    assert result.truncated is False


def test_extract_docx_file() -> None:
    from docx import Document

    document = Document()
    document.add_paragraph("Customer reported a login bug.")
    document.add_paragraph("Action: patch the auth service.")

    raw = io.BytesIO()
    document.save(raw)

    result = extract_text("support.docx", raw.getvalue())

    assert result.kind == "docx"
    assert "login bug" in result.text
    assert "patch the auth service" in result.text


def test_reject_unsupported_file() -> None:
    try:
        extract_text("virus.exe", b"binary")
    except AttachmentError as exc:
        assert "Unsupported file type" in str(exc)
    else:
        raise AssertionError("unsupported file should be rejected")


def test_reject_oversized_file() -> None:
    try:
        extract_text("huge.txt", b"a" * (MAX_ATTACHMENT_BYTES + 1))
    except AttachmentError as exc:
        assert "too large" in str(exc)
    else:
        raise AssertionError("oversized file should be rejected")


def test_upload_endpoint_extracts_text(auth_client) -> None:
    response = auth_client.post(
        "/api/attachments/extract",
        files={"file": ("notes.txt", b"Action: review the roadmap.\nFollow up Friday.", "text/plain")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "text"
    assert "review the roadmap" in body["text"]


def test_upload_endpoint_rejects_bad_extension(auth_client) -> None:
    response = auth_client.post(
        "/api/attachments/extract",
        files={"file": ("script.exe", b"binary", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]
