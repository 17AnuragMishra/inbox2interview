from __future__ import annotations

import base64
from io import BytesIO

import pytest
from pypdf import PdfWriter

from inbox2interview.media import (
    MAX_PDF_BYTES,
    MediaError,
    SafePdfReader,
    compose_notice_content,
    html_to_text,
)


def test_html_to_text_removes_markup() -> None:
    assert html_to_text("<p>Hello <strong>student</strong></p>") == "Hello\nstudent"


def test_oversized_inline_pdf_is_rejected_before_parsing() -> None:
    reader = SafePdfReader()
    payload = base64.b64encode(b"x" * (MAX_PDF_BYTES + 1)).decode()
    with pytest.raises(MediaError, match="8 MB"):
        reader.extract_media(
            [{"data": payload, "mime_type": "application/pdf", "name": "notice.pdf"}]
        )


def test_pdf_without_extractable_text_has_clear_error() -> None:
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    with pytest.raises(MediaError, match="no extractable text"):
        SafePdfReader().extract_media(
            [
                {
                    "data": base64.b64encode(output.getvalue()).decode(),
                    "mime_type": "application/pdf",
                    "name": "scan.pdf",
                }
            ]
        )


def test_non_pdf_attachment_is_rejected() -> None:
    with pytest.raises(MediaError, match="Unsupported"):
        SafePdfReader().extract_media(
            [{"data": "aGVsbG8=", "mime_type": "image/png", "name": "notice.png"}]
        )


def test_readable_email_ignores_inline_image() -> None:
    content = compose_notice_content(
        subject="Placement notice",
        text="This readable placement notice has enough text for grounded extraction.",
        html=None,
        media=[{"data": "aGVsbG8=", "mime_type": "image/png", "name": "image001.png"}],
        pdf_reader=SafePdfReader(),
    )
    assert "readable placement notice" in content


def test_readable_email_ignores_unsupported_spreadsheet() -> None:
    content = compose_notice_content(
        subject="Placement notice",
        text="This readable placement notice has enough text without its student spreadsheet.",
        html=None,
        media=[
            {
                "data": "aGVsbG8=",
                "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "name": "students.xlsx",
            }
        ],
        pdf_reader=SafePdfReader(),
    )
    assert "readable placement notice" in content
    assert "students.xlsx" not in content
