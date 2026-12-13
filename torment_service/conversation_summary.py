"""Optional August 9 TORMENT bounded paired representation for NEW Solo chat.

Original reference: examples/lived_use_chat.py, _truncate_summary_text and
build_ingest_summary (9110966f, 2026-08-09). This is not a new summarizer.
The exact attributed exchange remains the native input/source; only its
supplied_summary differs. Build once, freeze in the existing outbox, retry as-is.
"""
import os
import re
from pathlib import Path

USER_SUMMARY_MAX_CHARS = 500
ASSISTANT_SUMMARY_MAX_CHARS = 1200
SECRET_ENV_NAMES = ('ANTHROPIC_API_KEY', 'OPENROUTER_API_KEY', 'TORMENT_CHAT_API_KEY')


def _truncate_summary_text(text: str, max_chars: int) -> str:
    if len(text) <= int(max_chars):
        return text
    clipped = text[: int(max_chars)]
    if not clipped:
        return ""
    if clipped[-1].isspace():
        return clipped.rstrip()
    for index in range(len(clipped) - 1, -1, -1):
        if clipped[index].isspace():
            if index > 0:
                return clipped[:index].rstrip()
            break
    return clipped.rstrip()


def _safe_text(text, environ=None):
    # Same original known-secret redaction, on typed chat strings only.
    env = environ or os.environ
    for name in SECRET_ENV_NAMES:
        secret = str(env.get(name, '')).strip()
        if secret:
            text = text.replace(secret, '[redacted-secret]')
    return text


def build_paired_summary(user_text, assistant_text, character_name, *, environ=None):
    if not all(isinstance(value, str) for value in (user_text, assistant_text, character_name)):
        raise ValueError('Paired summary requires the original typed speakers')
    user_short = _truncate_summary_text(_safe_text(user_text, environ).strip(), USER_SUMMARY_MAX_CHARS)
    assistant_short = _truncate_summary_text(
        _safe_text(assistant_text, environ).strip().replace('\n\n', '\n'), ASSISTANT_SUMMARY_MAX_CHARS)
    return f'User said: {user_short}\n{character_name} responded: {assistant_short}'


def validate_frozen(value):
    # Do not rebuild using today's environment/configuration during recovery.
    # The original text/attribution and this exact representation are jointly
    # bound by the existing native request fingerprint and PREPARED record.
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Frozen paired summary must be nonempty text')
    value.encode('utf-8')
    return value

