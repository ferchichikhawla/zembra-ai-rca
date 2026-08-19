"""
utils/cleaning.py — Compatibility shim.

The canonical cleaning pipeline is now in utils/agent_cleaning.py.
All new code should import directly from there:

    from utils.agent_cleaning import process_alert

This module keeps backward-compatible helpers used in a few legacy paths.
"""
import re
from typing import Optional

from utils.agent_cleaning import process_alert  # noqa: F401  (re-export)


def _extract_exception(text: str) -> str:
    """Extract PHP exception class name from raw alert text (regex fallback)."""
    t = re.sub(r'\bException\s*[\r\n]+\s*([A-Z]\w+(?:Exception|Error))', r'Exception: \1', text)
    t = re.sub(r'\bException\s*[\r\n]+\s*([A-Z]\w+)', r'Exception: \1', t)
    t = re.sub(r'\n+', ' ', t)
    for pattern in [
        r'Exception\s*:?\s*([A-Z]\w+(?:Exception|Error))',
        r'Exception([A-Z]\w+(?:Exception|Error))',
        r'(?:^|\s)([A-Z][A-Za-z]*(?:Exception|Error))\b',
    ]:
        m = re.search(pattern, t)
        if m:
            exc = m.group(1)
            if exc not in ('Error', 'Exception'):
                return exc
    return ""


def clean_message(text: str, use_ollama: bool = True, use_llm: bool = False) -> str:
    """
    Clean alert message — routes to the agent_cleaning pipeline (LLM-first) if use_ollama or use_llm is True.
    Falls back to a truncated raw text if the LLM is unavailable or disabled.
    """
    if use_ollama or use_llm:
        try:
            parsed = process_alert(text)
            msg = parsed.get("message", "").strip()
            if msg:
                return msg
        except Exception:
            pass

    # Last resort — truncated raw text
    exception = _extract_exception(text)
    fallback_text = text[:300].strip().replace('\n', ' ')
    if exception and exception not in fallback_text:
        return f"{fallback_text} [EXC] {exception}"
    return fallback_text


def clean_message_only(text: str) -> str:
    """Clean alert WITHOUT appending exception (for dataset storage)."""
    cleaned = clean_message(text)
    return re.sub(r'\s*\[EXC\]\s*\S+', '', cleaned).strip()
