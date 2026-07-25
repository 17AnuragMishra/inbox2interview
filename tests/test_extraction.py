from __future__ import annotations

import json
from datetime import timedelta

import httpx

from inbox2interview.extraction import OpenAICompatibleExtractor


def test_openai_compatible_extraction_normalizes_deadline_to_utc() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        content = {
            "company": "Acme",
            "role": "Graduate Engineer",
            "locations": [],
            "eligible_branches": ["CSE"],
            "minimum_cgpa": 7.0,
            "backlogs_allowed": 0,
            "graduation_years": [2027],
            "deadline": "2026-08-15T18:00:00+05:30",
            "deadline_text": "15 August, 6 PM",
            "deadline_ambiguous": False,
            "application_url": "https://example.com/apply",
            "required_documents": ["Resume"],
            "confidence": 0.96,
            "source_quotes": {"deadline": "Applications close 15 August at 6 PM"},
            "missing_fields": [],
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(content)}}]},
        )

    extractor = OpenAICompatibleExtractor(
        base_url="https://llm.example/v1",
        api_key="test",
        model="test-model",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = extractor.extract(
        "A sufficiently long placement notice body.",
        timezone="Asia/Kolkata",
    )

    assert result.deadline is not None
    assert result.deadline.utcoffset() == timedelta(0)
    assert calls[0]["response_format"]["type"] == "json_schema"
    assert calls[0]["temperature"] == 0


def test_unsupported_json_schema_falls_back_to_json_object() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            return httpx.Response(400, json={"error": "json_schema unsupported"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "company": "Acme",
                                    "role": "Engineer",
                                    "confidence": 0.8,
                                }
                            )
                        }
                    }
                ]
            },
        )

    extractor = OpenAICompatibleExtractor(
        base_url="https://llm.example/v1",
        api_key="test",
        model="compatible-model",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = extractor.extract("A sufficiently long placement notice body.", timezone="UTC")
    assert result.company == "Acme"
    assert calls[1]["response_format"] == {"type": "json_object"}
