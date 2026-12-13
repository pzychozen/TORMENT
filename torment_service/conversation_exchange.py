"""Exact chat serialization; attribution must come from a qualified receipt.

This marker is host metadata, not a secret or an authentication token. Public
text cannot mint it: only the separate completed-chat host method supplies it
to native admission. The native request fingerprint and PREPARED receipt bind
it to one scoped accepted occurrence, including when an EID is reinforced.
"""
from __future__ import annotations

import hashlib
import json


SCHEMA = "nornweave.chat-exchange/1"
ATTRIBUTION_KEY = "nornweave_chat_exchange"


def serialize_exchange(user_text, assistant_text, character_name):
    if not all(isinstance(value, str) for value in (user_text, assistant_text, character_name)):
        raise ValueError("Exchange speakers require text")
    if not character_name.strip() or character_name != character_name.strip():
        raise ValueError("Exchange character name is invalid")
    quote = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    text = f"User said: {quote(user_text)}\n{character_name} generated reply: {quote(assistant_text)}"
    text.encode("utf-8")
    return text


def _decode(text, character_name):
    try:
        prefix = "User said: "
        if not isinstance(text, str) or not text.startswith(prefix):
            return None
        decoder = json.JSONDecoder()
        user_text, end = decoder.raw_decode(text, len(prefix))
        separator = "\n" + character_name + " generated reply: "
        if not text.startswith(separator, end):
            return None
        assistant_text, end = decoder.raw_decode(text, end + len(separator))
        if end != len(text) or serialize_exchange(user_text, assistant_text, character_name) != text:
            return None
        return dict(user_text=user_text, assistant_text=assistant_text, character_name=character_name)
    except (ValueError, TypeError, UnicodeError):
        return None


def exchange_attribution(text, character_name):
    if _decode(text, character_name) is None:
        raise ValueError("Completed chat must have the exact serialized speaker structure")
    return dict(schema=SCHEMA, character_name=character_name,
                text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())


def parse_exchange(text, attribution, *, character_name=None):
    """Validate a receipt-bound marker before projecting either speaker.

    Calling this on arbitrary text/metadata does not establish native origin.
    History calls it only with attribution read from validated PREPARED facts.
    """
    if (not isinstance(attribution, dict)
            or set(attribution) != {"schema", "character_name", "text_sha256"}
            or attribution.get("schema") != SCHEMA
            or not isinstance(attribution.get("character_name"), str)
            or (character_name is not None and attribution["character_name"] != character_name)):
        return None
    decoded = _decode(text, attribution["character_name"])
    if decoded is None:
        return None
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != attribution["text_sha256"]:
        return None
    return decoded
