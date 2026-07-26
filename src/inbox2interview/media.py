from __future__ import annotations

import base64
import binascii
import ipaddress
import socket
from html.parser import HTMLParser
from io import BytesIO
from typing import Any
from urllib.parse import urlparse

import httpx
from pypdf import PdfReader

MAX_PDF_BYTES = 8 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_EXTRACTED_CHARS = 50_000


class MediaError(RuntimeError):
    pass


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if value := data.strip():
            self.parts.append(value)

    def text(self) -> str:
        return "\n".join(self.parts)


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(html)
    return parser.text()


class SafePdfReader:
    def __init__(self, *, http: httpx.Client | None = None) -> None:
        self.http = http or httpx.Client(timeout=15, follow_redirects=False)

    def extract_media(self, media: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for item in media:
            mime = str(item.get("mime_type") or "").casefold()
            name = str(item.get("name") or "")
            if mime != "application/pdf" and not name.casefold().endswith(".pdf"):
                raise MediaError(f"Unsupported attachment: {name or mime or 'unknown file'}")
            parts.append(self.extract_pdf(self._load(item)))
        return "\n\n".join(part for part in parts if part)

    def _load(self, item: dict[str, Any]) -> bytes:
        if data := item.get("data"):
            try:
                payload = base64.b64decode(str(data), validate=True)
            except (binascii.Error, ValueError) as exc:
                raise MediaError("The attached PDF data is invalid") from exc
            _check_size(payload)
            return payload
        if url := item.get("url"):
            return self._download(str(url))
        raise MediaError("Attachment has neither data nor a download URL")

    def _download(self, url: str) -> bytes:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise MediaError("Only HTTPS attachment URLs are accepted")
        _reject_private_host(parsed.hostname)
        with self.http.stream("GET", url) as response:
            if response.status_code >= 400:
                raise MediaError(f"Attachment download failed with HTTP {response.status_code}")
            declared = int(response.headers.get("content-length", "0") or 0)
            if declared > MAX_PDF_BYTES:
                raise MediaError("PDF exceeds the 8 MB limit")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_PDF_BYTES:
                    raise MediaError("PDF exceeds the 8 MB limit")
                chunks.append(chunk)
        return b"".join(chunks)

    def extract_pdf(self, payload: bytes) -> str:
        _check_size(payload)
        try:
            reader = PdfReader(BytesIO(payload))
            if reader.is_encrypted:
                raise MediaError("Encrypted PDFs are not supported")
            if len(reader.pages) > MAX_PDF_PAGES:
                raise MediaError(f"PDF exceeds the {MAX_PDF_PAGES}-page limit")
            parts: list[str] = []
            total = 0
            for page in reader.pages:
                text = page.extract_text() or ""
                remaining = MAX_EXTRACTED_CHARS - total
                if remaining <= 0:
                    break
                parts.append(text[:remaining])
                total += len(parts[-1])
        except MediaError:
            raise
        except Exception as exc:
            raise MediaError("The attached PDF could not be read") from exc
        result = "\n".join(parts).strip()
        if not result:
            raise MediaError("The PDF contains no extractable text; scanned images are not v1")
        return result


def compose_notice_content(
    *,
    subject: str | None,
    text: str | None,
    html: str | None,
    media: list[dict[str, Any]],
    pdf_reader: SafePdfReader,
) -> str:
    body = text.strip() if text and text.strip() else html_to_text(html).strip()
    parts = [
        f"Subject: {subject.strip()}" if subject and subject.strip() else "",
        body,
    ]
    if media:
        pdf_media = [
            item
            for item in media
            if str(item.get("mime_type") or "").casefold() == "application/pdf"
            or str(item.get("name") or "").casefold().endswith(".pdf")
        ]
        # Email forwards commonly include logos, spreadsheets, and other unrelated
        # files. V1 extracts readable body/HTML and PDFs, and safely ignores the rest.
        if pdf_media:
            parts.append("PDF attachment:\n" + pdf_reader.extract_media(pdf_media))
    content = "\n\n".join(part for part in parts if part).strip()
    if len(content) < 40:
        raise MediaError("The notice does not contain enough readable text")
    return content[:60_000]


def _check_size(payload: bytes) -> None:
    if len(payload) > MAX_PDF_BYTES:
        raise MediaError("PDF exceeds the 8 MB limit")


def _reject_private_host(hostname: str) -> None:
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, 443)}
    except socket.gaierror as exc:
        raise MediaError("Attachment hostname could not be resolved") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise MediaError("Private or local attachment URLs are not accepted")
