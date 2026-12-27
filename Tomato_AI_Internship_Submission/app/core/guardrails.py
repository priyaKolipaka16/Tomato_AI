import re
from fastapi import HTTPException

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", re.I)
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
AADHAAR = re.compile(r"(?<!\d)(?:\d{4}[ -]?){2}\d{4}(?!\d)")
PAN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", re.I)


def redact_text(text: str) -> str:
    text = EMAIL.sub("[REDACTED_EMAIL]", text)
    text = AADHAAR.sub("[REDACTED_AADHAAR]", text)
    text = PAN.sub("[REDACTED_PAN]", text)
    text = PHONE.sub("[REDACTED_PHONE]", text)
    return text


def redact_messages(messages):
    result = []
    for message in messages:
        item = dict(message)
        content = item.get("content")
        if isinstance(content, str):
            item["content"] = redact_text(content)
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                part = dict(part) if isinstance(part, dict) else part
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    part["text"] = redact_text(part["text"])
                new_parts.append(part)
            item["content"] = new_parts
        if isinstance(item.get("tool_calls"), list):
            safe_calls = []
            for call in item["tool_calls"]:
                safe_call = dict(call)
                function = dict(safe_call.get("function") or {})
                if isinstance(function.get("arguments"), str):
                    function["arguments"] = redact_text(function["arguments"])
                safe_call["function"] = function
                safe_calls.append(safe_call)
            item["tool_calls"] = safe_calls
        result.append(item)
    return result


def enforce_blocked_topics(messages, blocked_topics):
    parts = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            parts.extend(str(part.get("text", "")) for part in content if isinstance(part, dict))
    text = " ".join(parts).casefold()
    matched = [topic for topic in blocked_topics or [] if topic and topic.casefold() in text]
    if matched:
        raise HTTPException(status_code=400, detail={
            "error": "blocked_topic", "message": "Request contains a blocked topic", "blocked": matched
        })


def validate_messages(messages):
    if not messages:
        return "At least one message is required."
    if len(messages) > 50:
        return "Maximum 50 messages allowed."
    total = 0
    has_text = False
    for index, message in enumerate(messages, 1):
        role = message.get("role")
        if role not in {"system", "user", "assistant", "tool"}:
            return f"Message {index} has an unsupported role."
        content = message.get("content")
        if content is None:
            continue
        if not isinstance(content, (str, list)):
            return f"Message {index} content must be text or a content array."
        if isinstance(content, str):
            total += len(content)
            has_text = has_text or bool(content.strip())
        if total > 30000:
            return "Conversation exceeds 30000 characters."
    if not has_text and not any(m.get("tool_calls") for m in messages):
        return "At least one non-empty message is required."
    return None
