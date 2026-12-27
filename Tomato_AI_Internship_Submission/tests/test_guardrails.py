from app.core.guardrails import redact_text, enforce_blocked_topics
from fastapi import HTTPException
import pytest


def test_redacts_email_phone_aadhaar_and_pan():
    text = "Reach priya@example.com or 9876543210. Aadhaar 1234 5678 9012 PAN ABCDE1234F."
    result = redact_text(text)
    assert "priya@example.com" not in result
    assert "9876543210" not in result
    assert "1234 5678 9012" not in result
    assert "ABCDE1234F" not in result


def test_blocked_topic_rejected():
    with pytest.raises(HTTPException) as error:
        enforce_blocked_topics([{"role": "user", "content": "talk about prohibited phrase"}], ["prohibited phrase"])
    assert error.value.status_code == 400
