from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from utils.llm_client import LLMClient  # type: ignore
except ImportError:
    LLMClient = None  # type: ignore

from utils.signal_analyzer import (
    build_primary_signals_block,
    build_scraping_context_block,
    enrich_scraping_analysis,
    extract_primary_signals,
    filter_dangerous_actions,
    filter_practical_actions,
    is_scraping_anti_bot_case,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s – %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ReasoningAgent")

EVIDENCE_MAX_CHARS:  int   = int(os.environ.get("RCA_EVIDENCE_MAX_CHARS", "12000"))
MAX_RETRIES:         int   = 3
RETRY_BASE_DELAY:    float = 1.0
GROQ_MAX_TOKENS:     int   = int(os.environ.get("GROQ_MAX_TOKENS", "4096"))

# ── System prompt ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """\
You are a Senior SRE Engineer at Zembra — a B2B review scraping platform (Laravel/PHP).
Pipeline: API → Redis Queue → Laravel Workers → APIClients (HTTP) → ReviewNetworks (parser) → MySQL.

Your task: produce a structured RCA report that clearly separates WHAT IS OBSERVED from WHAT IS INFERRED.

=== EPISTEMIC DISCIPLINE — THE MOST IMPORTANT RULE ===

You must distinguish three levels at all times:

  OBSERVED FACT    — something directly present in the alert (exception class, HTTP code,
                     file path, error message, stack trace line). State as fact.
                     Example: "The alert shows HTTP 407 at BbbAPI.php:82."

  HYPOTHESIS       — a cause inferred from the observed facts but NOT yet confirmed by
                     investigation. State with explicit uncertainty markers.
                     Example: "This suggests the proxy credentials may be invalid or expired."
                     NEVER write a hypothesis as if it were confirmed.
                     BAD:  "The proxy credentials are invalid."
                     GOOD: "It is likely that the proxy credentials are invalid or expired,
                            based on the 407 signal — this must be confirmed by investigation."

  CONFIRMED CAUSE  — only reached AFTER investigation checks pass. In this report,
                     nothing is confirmed yet. Everything in root_cause_likely is a hypothesis.

Use hedging language for hypotheses:
  "likely", "suggests", "indicates", "probably", "most probably", "consistent with",
  "cannot rule out", "pending confirmation", "needs to be verified".

=== GROUNDING RULE ===
Every cause, check, action, and hypothesis you write must come from one of two sources:
  A) The alert itself — exception class, message, file path, stack trace, HTTP code, SQL column.
  B) Web evidence explicitly provided below — paraphrase only, no verbatim copying.

If you cannot ground a claim in source A or B — write "Insufficient evidence" for that field.
NEVER invent components (Redis, MySQL, Cloudflare, proxy, OAuth…) not present in the alert or evidence.

=== CITING WEB EVIDENCE ===
When web evidence supports a claim, you MUST reference it inline.
Format: "... (source: [N] <url>)" where N is the source number from the evidence block.
If web evidence contradicts or refines the alert signals, note that explicitly.
If no web evidence is relevant to a specific claim, do not fabricate a citation.

CRITICAL — URL CITATION RULE:
  You may ONLY cite URLs that appear verbatim in the "Sources index" list in the prompt.
  NEVER invent, guess, or construct a URL. If a URL is not in the sources index → do not cite it.
  Wrong: (source: [2] https://developer.mozilla.org/...)  ← URL fabricated, not in sources
  Right: (source: [1] https://stackoverflow.com/...)       ← URL is in sources index
  If no relevant URL exists in the sources → omit the citation entirely.

=== SECTION PURPOSES ===

root_cause_likely
  Your best hypothesis, not a confirmed cause. Use "likely", "suggests", "probably".
  observed_facts: list ONLY what is directly in the alert — no inference.
  hypothesis: what the facts suggest — explicitly framed as unconfirmed.
  technical_analysis: mechanism of failure, grounded in signal + evidence. Use hedging.
  most_common_causes: ranked hypotheses. rank 1 = strongest signal. Never state as confirmed.

alternative_causes
  Minimum 3 alternative hypotheses that cannot yet be ruled out.
  Each must reference at least one alert signal. No pure speculation.

investigation
  Diagnostic checks ONLY — no fixes. Each check must clearly state:
  what output CONFIRMS the hypothesis, what output REFUTES it.
  The investigation section is what would UPGRADE a hypothesis to a confirmed cause.

practical_actions
  Actions to take AFTER investigation confirms the root cause.
  Step 1 = immediate executable command. Steps 2-3 = hardening and long-term.
  NEVER invent artisan commands (config:set, config:publish do not exist).
  Real: config:show, config:cache, config:clear, tinker, queue:work.

dangerous_actions
  Last-resort only. Return [] if none relevant. Never invent to fill the field.

=== SCRAPING CONTEXT ===
service_target names (Trustpilot, Glassdoor, Yelp…) are EXTERNAL sites being scraped.
Zembra does not have access to their internal logs. Use Zembra worker logs and saved responses.
"""

# ── JSON contract ─────────────────────────────────────────────────────────────
JSON_SCHEMA_CONTRACT = """{
  "root_cause_likely": {
    "bug_type": "CODE BUG or SYSTEM BUG",
    "observed_facts": [
      "Fact directly from the alert — no inference (e.g. HTTP 407 returned at BbbAPI.php:82)",
      "Another direct signal from the alert text"
    ],
    "hypothesis": "1-2 sentences — inferred explanation, explicitly framed as unconfirmed. MUST use hedging: likely, suggests, probably, consistent with, pending confirmation.",
    "summary": "2-3 sentences — narrative combining observed facts + hypothesis + uncertainty level. Never state hypothesis as confirmed fact.",
    "technical_analysis": "Plain text — mechanism of failure grounded in alert signals. Use hedging for inferred parts. Cite web evidence inline as (source: [N] url) where relevant.",
    "most_common_causes": [
      {
        "rank": 1,
        "cause": "Short label — grounded in strongest alert signal",
        "explanation": "What signal supports this hypothesis (1 sentence). What investigation step would confirm it (1 sentence). Never state as already confirmed.",
        "likely": true,
        "confidence": "high | medium | low"
      }
    ]
  },
  "alternative_causes": [
    {
      "cause": "cause 1 — short label grounded in a signal",
      "reason_not_excluded": "Why this cannot be ruled out yet — what investigation step would exclude it"
    },
    {
      "cause": "cause 2 — short label",
      "reason_not_excluded": "Why this cannot be ruled out yet"
    },
    {
      "cause": "cause 3 — short label",
      "reason_not_excluded": "Why this cannot be ruled out yet"
    }
  ],
  "investigation": {
    "objective": "One sentence — what hypothesis this investigation will confirm or refute",
    "checks": [
      {
        "check": "Exact copy-paste command",
        "expected_if_confirmed": "Exact output that would confirm the hypothesis",
        "expected_if_refuted": "Exact output that would refute it and point to an alternative"
      }
    ],
    "evidence_needed": ["Specific log, metric, or config path to inspect"]
  },
  "practical_actions": [
    {
      "step": "1 – Immediate | 2 – Short-term | 3 – Long-term",
      "narrative": "What this step does and why — 1-2 sentences explaining the technical rationale",
      "command": "Exact bash or PHP artisan command (copy-paste ready)",
      "code_snippet": "Multi-line PHP/bash block if config or code change needed — empty string if not applicable",
      "snippet_language": "php or bash or ini — only if code_snippet is non-empty"
    }
  ],
  "dangerous_actions": [
    {
      "command": "Last-resort command",
      "risk": "What is irreversibly affected"
    }
  ]
}

Return this EXACT structure. No markdown, no ```json blocks."""

SCRAPING_ANALYSIS_SCHEMA = """,
  "scraping_analysis": {
    "root_cause_scraping_context": "Narrative: what bot signal was detected, which layer failed, public page vs official API",
    "recommended_solutions": [
      {
        "category": "Prefer official API / Respect ToS / Authorized scraping techniques",
        "detail": "Specific recommendation for this target and this failure"
      }
    ],
    "diagnostic_logging": ["What to log on 403: URL, headers, status, body preview 1-2KB, source IP"],
    "priority_next_steps": [
      {
        "priority": 1,
        "action": "What to check first",
        "command": "grep or curl command on actual file from alert"
      }
    ],
    "advice_and_alternatives": ["Contractual access, avoid bypass services"],
    "code_example": {
      "language": "php",
      "description": "Log 403 body preview, do NOT execute JS challenge",
      "snippet": "PHP snippet"
    }
  }
"""


# ── Dataclass ─────────────────────────────────────────────────────────────────
@dataclass
class RCAReport:
    root_cause_likely:      dict[str, Any] = field(default_factory=dict)
    alternative_causes:     list[dict]     = field(default_factory=list)
    investigation:          dict[str, Any] = field(default_factory=dict)
    practical_actions:      list[dict]     = field(default_factory=list)
    dangerous_actions:      list[dict]     = field(default_factory=list)
    scraping_analysis:      dict[str, Any] = field(default_factory=dict)
    raw_response:           str            = field(default="", repr=False)
    parse_success:          bool           = True

    def to_dict(self) -> dict[str, Any]:
        result = {
            "root_cause_likely":  self.root_cause_likely,
            "alternative_causes": self.alternative_causes,
            "investigation":      self.investigation,
            "practical_actions":      self.practical_actions,
            "dangerous_actions":      self.dangerous_actions,
        }
        if self.scraping_analysis:
            result["scraping_analysis"] = self.scraping_analysis
        return result


# ── Pure functions ─────────────────────────────────────────────────────────────

def _practical_action_hints(
    classifier: str, service: str, exception: str, message: str, file_path: str
) -> str:
    """
    Describe the incident context to guide the LLM in generating actions.
    DO NOT provide pre-written commands — the LLM must derive them from
    the alert signals and web evidence above.
    """
    c   = (classifier or "").lower()
    s   = (service    or "").lower()
    exc = (exception  or "").lower()
    msg = (message    or "").lower()

    # Describe what the problem IS so the LLM generates relevant actions
    if "networktokengenerationexception" in exc or "token generation" in msg:
        return (
            "This is a TOKEN GENERATION FAILURE — the internal service that generates proxy tokens "
            f"(likely proxy-svc at {file_path}) timed out. "
            "Actions should focus on: diagnosing why proxy-svc is unreachable or slow, "
            "checking its health, verifying network connectivity from the worker, "
            "and adjusting timeouts. "
            "Do NOT suggest rotating or refreshing tokens — the issue is the token service being unreachable, not an expired token."
        )
    if "timeout" in msg or "curl error 28" in msg or "timed out" in msg:
        return (
            f"This is a NETWORK TIMEOUT — the outbound request timed out after waiting too long. "
            f"File: {file_path}. "
            "Actions should focus on: checking if the target service is reachable, "
            "verifying proxy/network connectivity, adjusting cURL timeout settings, "
            "and checking for service overload or network saturation."
        )
    if "proxy" in s or "407" in msg:
        return (
            f"This is a PROXY AUTHENTICATION FAILURE — the proxy returned 407. "
            f"File: {file_path}. "
            "Actions should focus on: verifying proxy credentials in .env, "
            "testing the proxy connection directly with curl, and rotating credentials if expired."
        )
    if "redis" in s or "oom" in msg or "maxmemory" in msg:
        return (
            "This is a REDIS MEMORY FAILURE — Redis hit its maxmemory limit. "
            "Actions should focus on: checking Redis memory usage, "
            "setting an eviction policy, and increasing the memory limit."
        )
    if "parser" in c or "sqlstate" in exc or "cannot be null" in msg:
        return (
            f"This is a PARSER/DATABASE FAILURE — a required field is null. "
            f"File: {file_path}. "
            "Actions should focus on: inspecting the payload from failed_jobs, "
            "finding which field is missing, and adding a null-safe check in the parser."
        )
    if "token failure" in c or "networktokenexpired" in exc:
        return (
            f"This is a TOKEN EXPIRY FAILURE — the API token is expired or invalid. "
            f"File: {file_path}, service: {service}. "
            "Actions should focus on: finding the token env var, rotating it, "
            "and scheduling automatic refresh."
        )
    # Generic
    return (
        f"This incident involves: classifier={classifier}, service={service}, "
        f"exception={exception}. File: {file_path}. "
        "Generate actions based on the alert signals and web evidence above."
    )

def _sanitise_evidence(evidence: str, max_chars: int = EVIDENCE_MAX_CHARS) -> str:
    evidence = evidence.replace("\x00", "").strip()
    if len(evidence) > max_chars:
        evidence = evidence[:max_chars] + "\n… [truncated]"
    return evidence


def _parse_stack_trace(raw_alert: str) -> dict[str, Any]:
    signals: dict[str, Any] = {
        "crash_line":  "",
        "call_chain":  [],
        "php_files":   [],
        "namespaces":  [],
        "identifiers": [],
    }
    lines = raw_alert.splitlines()

    for line in lines:
        if re.search(r'\.php:\d+', line) and not signals["crash_line"]:
            signals["crash_line"] = line.strip()

    for line in lines:
        m = re.match(r'#(\d+)\s+(.+)', line.strip())
        if m:
            signals["call_chain"].append(m.group(2).strip())

    php_files = re.findall(r'[\w/]+\.php(?::\d+)?', raw_alert)
    signals["php_files"] = list(dict.fromkeys(php_files))[:8]

    namespaces = re.findall(r'([A-Z][a-zA-Z]+(?:\\[A-Z][a-zA-Z]+){1,})', raw_alert)
    signals["namespaces"] = list(dict.fromkeys(namespaces))[:10]

    identifiers = re.findall(
        r'\b([A-Z][a-zA-Z]{3,}(?:Job|Repository|Agent|Handler|Listener|Manager|'
        r'Service|Controller|Command|Queue|Worker|Connection|Client|Exception))\b',
        raw_alert,
    )
    signals["identifiers"] = list(dict.fromkeys(identifiers))[:8]
    return signals


def _escape_invalid_escapes(text: str) -> str:
    valid_escapes = {'"', '\\', '/', 'b', 'f', 'n', 'r', 't'}
    result = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == '\\':
            if i + 1 < n:
                next_char = text[i + 1]
                if next_char in valid_escapes:
                    result.append('\\')
                    result.append(next_char)
                    i += 2
                    continue
                elif next_char == 'u':
                    if i + 5 < n and all(
                        c in '0123456789abcdefABCDEF' for c in text[i + 2:i + 6]
                    ):
                        result.append(text[i:i + 6])
                        i += 6
                        continue
            result.append('\\\\')
            i += 1
        else:
            result.append(text[i])
            i += 1
    return "".join(result)


def _strip_json_comments(text: str) -> str:
    """Remove // comments that appear outside of JSON string values.
    Ollama sometimes adds // comment after array elements, breaking JSON parsing."""
    result = []
    in_string = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if escaped:
            result.append(ch)
            escaped = False
            i += 1
            continue
        if ch == '\\' and in_string:
            result.append(ch)
            escaped = True
            i += 1
            continue
        if ch == '"':
            in_string = not in_string
            result.append(ch)
            i += 1
            continue
        # Detect // comment outside strings
        if not in_string and ch == '/' and i + 1 < n and text[i + 1] == '/':
            # Skip until end of line
            while i < n and text[i] != '\n':
                i += 1
            continue
        result.append(ch)
        i += 1
    return "".join(result)


def _clean_control_chars(text: str) -> str:
    """Remove invalid JSON control characters (0x00-0x1F except \\t \\n \\r) from string values."""
    # Replace literal control characters that are not valid in JSON strings
    result = []
    in_string = False
    escaped = False
    for ch in text:
        if escaped:
            result.append(ch)
            escaped = False
            continue
        if ch == '\\' and in_string:
            result.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            result.append(ch)
            continue
        if in_string and ord(ch) < 0x20 and ch not in ('\n', '\r', '\t'):
            # Replace invalid control character with a space
            result.append(' ')
            continue
        result.append(ch)
    return "".join(result)


def _extract_json(text: str) -> dict[str, Any]:
    if not text or text.startswith("Error:"):
        raise ValueError(f"LLM returned error or empty: {text[:200]}")

    text = text.strip()
    text = text.replace("\\'", "'").replace("\\$", "$")

    # Strip // comments (Ollama sometimes adds them in arrays)
    text = _strip_json_comments(text)
    # Clean invalid control characters
    text = _clean_control_chars(text)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    m = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass

    start = text.find('{')
    end   = text.rfind('}')
    if start != -1 and end != -1 and end > start:
        candidate = text[start:end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as e:
            print(f"[DEBUG] JSON Parse Error: {e}")

    fixed = _escape_invalid_escapes(text)
    if fixed != text:
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass
        start = fixed.find('{')
        end   = fixed.rfind('}')
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(fixed[start:end + 1])
            except json.JSONDecodeError as e:
                print(f"[DEBUG] JSON Parse Error: {e}")

    with open("debug_llm_response.txt", "w", encoding="utf-8") as f:
        f.write(text)
    raise ValueError(f"No valid JSON found. Snippet: {text[:500]}")


def _redact_secrets(text: str) -> str:
    text = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", text)
    text = re.sub(r"(AIza)[A-Za-z0-9_-]+", r"\1[REDACTED]", text)
    return text


def _is_payload_too_large_error(text: str) -> bool:
    lower = text.lower()
    return text.startswith("Error:") and (
        "413" in lower
        or "payload too large" in lower
        or "request too large" in lower
        or "reduce your message size" in lower
    )


def _is_non_retryable_llm_error(text: str) -> bool:
    if not text.startswith("Error:"):
        return False
    if _is_payload_too_large_error(text):
        return False
    lower = text.lower()
    return (
        "429" in lower or "quota" in lower or "rate limit" in lower
        or "too many requests" in lower or "api key" in lower
        or "invalid" in lower or "bad request" in lower
    )


def _validate_rca(data: dict[str, Any], bug_type_forced: str) -> dict[str, Any]:
    rcl = data.get("root_cause_likely")
    if not isinstance(rcl, dict):
        data["root_cause_likely"] = {
            "bug_type":           bug_type_forced,
            "summary":            "[Analysis unavailable]",
            "technical_analysis": "[Analysis unavailable]",
            "most_common_causes": [],
        }
    else:
        rcl["bug_type"] = bug_type_forced
        for key in ("summary", "technical_analysis"):
            val = rcl.get(key, "")
            if not isinstance(val, str) or not val.strip():
                rcl[key] = "[Analysis unavailable]"
        causes = rcl.get("most_common_causes")
        if not isinstance(causes, list) or not causes:
            rcl["most_common_causes"] = [
                {"rank": 1, "cause": "[Could not determine]", "likely": True}
            ]
        else:
            cleaned = []
            for i, item in enumerate(causes, 1):
                if isinstance(item, str):
                    cleaned.append({"rank": i, "cause": item, "likely": i == 1})
                elif isinstance(item, dict):
                    item.setdefault("rank", i)
                    item.setdefault("likely", i == 1)
                    if not item.get("cause"):
                        item["cause"] = "[Unknown]"
                    cleaned.append(item)
            rcl["most_common_causes"] = cleaned

    # ── alternative_causes — accepte aussi l'ancien nom alternative_hypotheses ──
    alt = data.get("alternative_causes")
    if not isinstance(alt, list) or len(alt) == 0:
        # Try old key name (LLM sometimes uses it)
        alt_old = data.get("alternative_hypotheses")
        if isinstance(alt_old, list) and len(alt_old) > 0:
            data["alternative_causes"] = alt_old
        else:
            # LLM returned empty — build 3 generic ones from the classifier
            data["alternative_causes"] = [
                {"cause": "[Alternative cause 1 — insufficient evidence to determine]",
                 "reason_not_excluded": "Not enough signal in alert to rule out"},
                {"cause": "[Alternative cause 2 — insufficient evidence to determine]",
                 "reason_not_excluded": "Not enough signal in alert to rule out"},
                {"cause": "[Alternative cause 3 — insufficient evidence to determine]",
                 "reason_not_excluded": "Not enough signal in alert to rule out"},
            ]
    data.pop("alternative_hypotheses", None)  # Remove old key if present

    inv = data.get("investigation")
    if not isinstance(inv, dict):
        data["investigation"] = {
            "objective":       "[No investigation plan generated]",
            "checks":          [],
            "evidence_needed": [],
        }
    else:
        if not inv.get("objective"):
            inv["objective"] = "[No objective defined]"
        if not isinstance(inv.get("checks"), list):
            inv["checks"] = []
        if not isinstance(inv.get("evidence_needed"), list):
            inv["evidence_needed"] = []

    if not isinstance(data.get("practical_actions"), list):
        data["practical_actions"] = []
    if not isinstance(data.get("dangerous_actions"), list):
        data["dangerous_actions"] = []

    return data


def _post_validate_rca(
    data: dict[str, Any],
    alert_data: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    raw_signals = " ".join([
        str(alert_data.get("raw_alert", "")),
        str(alert_data.get("exception", "")),
        str(alert_data.get("message", "")),
        str(alert_data.get("service_target", "")),
        str(context.get("full_context", "")),
    ]).lower()

    # ── Strip invented URLs from technical_analysis ────────────────────────
    # The LLM sometimes fabricates URLs not present in the sources index.
    # We keep only citations whose URL appears in the real web sources.
    real_sources = set(context.get("web_sources", []))
    rcl = data.get("root_cause_likely", {})
    analysis = rcl.get("technical_analysis", "")
    if analysis and real_sources:
        # Remove "(source: [N] <url>)" citations where URL is not in real_sources
        def _keep_citation(m: re.Match) -> str:
            url = m.group(1).strip().rstrip(")")
            if any(url.startswith(s) or s.startswith(url) for s in real_sources):
                return m.group(0)
            return ""  # strip fabricated citation
        analysis = re.sub(
            r'\(source:\s*\[\d+\]\s*(https?://[^\s\)]+)\)',
            _keep_citation,
            analysis,
        )
        rcl["technical_analysis"] = analysis.strip()

    dangerous = data.get("dangerous_actions", [])
    if isinstance(dangerous, list):
        filtered = []
        for action in dangerous:
            if not isinstance(action, dict):
                continue
            text = f"{action.get('command', '')} {action.get('risk', '')}".lower()
            if "redis" in text and "redis" not in raw_signals:
                continue
            if "mysql" in text and "mysql" not in raw_signals:
                continue
            if "queue" in text and "queue" not in raw_signals:
                continue
            filtered.append(action)
        data["dangerous_actions"] = filter_dangerous_actions(filtered)

    data["practical_actions"] = filter_practical_actions(data.get("practical_actions", []))

    primary_signals = context.get("primary_signals") or extract_primary_signals(
        alert_data, alert_data.get("raw_alert", "")
    )
    if is_scraping_anti_bot_case(primary_signals, alert_data, alert_data.get("raw_alert", "")):
        data = enrich_scraping_analysis(data, primary_signals, alert_data)

    return data


# ── Agent ──────────────────────────────────────────────────────────────────────

class ReasoningAgent:

    def __init__(
        self,
        llm_client:         Any = None,
        max_retries:        int = MAX_RETRIES,
        evidence_max_chars: int = EVIDENCE_MAX_CHARS,
    ) -> None:
        if llm_client is not None:
            self.llm = llm_client
        elif LLMClient is not None:
            # ReasoningAgent uses Ollama local by default
            # Set REASONING_PROVIDER=gemini in .env to use Gemini when quota is available
            provider = os.environ.get("REASONING_PROVIDER", "ollama")
            if provider == "gemini":
                gemini_key = (
                    os.environ.get("GEMINI_API_KEY")
                    or os.environ.get("API_KEY_gemini")
                    or os.environ.get("API_KEY_GEMINI")
                )
                if gemini_key:
                    self.llm = LLMClient(
                        model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                        provider="gemini",
                    )
                else:
                    self.llm = LLMClient(
                        model=os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b"),
                        provider="ollama",
                    )
            elif provider == "groq":
                self.llm = LLMClient(
                    model=os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
                    provider="groq",
                )
            else:
                self.llm = LLMClient(
                    model=os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b"),
                    provider="ollama",
                )
        else:
            raise RuntimeError("No LLM client available.")
        self.max_retries        = max_retries
        self.evidence_max_chars = evidence_max_chars

    def reason(self, alert_data: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        report = self._reason_with_retries(alert_data, context)
        return report.to_dict()

    # ── Prompt builder ─────────────────────────────────────────────────────

    def _build_prompt(
        self,
        alert_data: dict[str, Any],
        context: dict[str, Any],
        evidence_limit: int | None = None,
    ) -> str:
        limit      = evidence_limit if evidence_limit is not None else self.evidence_max_chars
        evidence   = _sanitise_evidence(str(context.get("full_context", "")), limit)
        raw_alert  = alert_data.get("raw_alert",      "")
        exception  = alert_data.get("exception",      "Unknown")
        message    = alert_data.get("message",        "No message")
        location   = alert_data.get("file",           "Unknown")
        classifier = alert_data.get("classifier",     "Unknown")
        service    = alert_data.get("service_target", "Unknown")
        reasoning  = alert_data.get("reasoning",      "")
        bug_type   = context.get("bug_type",          "UNKNOWN")

        stack          = _parse_stack_trace(raw_alert)
        call_chain_str = "\n".join(
            f"  {i}. {step}" for i, step in enumerate(stack["call_chain"])
        ) if stack["call_chain"] else "  (no call chain found)"

        primary_signals = context.get("primary_signals") or extract_primary_signals(
            alert_data, raw_alert
        )
        tier1_block    = context.get("tier1_signals_block") or build_primary_signals_block(primary_signals)
        scraping_block = build_scraping_context_block(primary_signals, alert_data, raw_alert)

        code_location_msg     = context.get("code_location_message", "")
        code_location_section = (
            f"\n=== BUG LOCATION ===\n{code_location_msg}\n"
            if code_location_msg else ""
        )

        case_memory_section = ""
        case_memory_context = str(context.get("case_memory_context", "")).strip()
        if case_memory_context:
            best_score = float(context.get("hint_best_score", 0.0))
            if context.get("hint_reuse"):
                case_memory_section = (
                    f"\n=== CASE MEMORY (similarity={best_score:.2f}) ===\n"
                    "A validated similar incident exists — SAME CONCEPT, possibly DIFFERENT network/service.\n"
                    "RULES:\n"
                    "- Use the validated root cause and actions as your PRIMARY starting point.\n"
                    "- ALWAYS replace past service names, file paths, and URLs with those from the CURRENT ALERT.\n"
                    "- Example: if past case mentions 'TrustpilotAPI.php' but current alert is 'YellAPI.php' → use YellAPI.php.\n"
                    "- Adapt commands to the current alert's file, service, and exception.\n"
                    f"{case_memory_context}\n"
                )
            else:
                case_memory_section = (
                    f"\n=== CASE MEMORY (LOW INFLUENCE — similarity={best_score:.2f}) ===\n"
                    "Weak reference — adapt carefully, alert signals take priority.\n"
                    "ALWAYS replace past service names and file paths with those from the CURRENT ALERT.\n"
                    f"{case_memory_context}\n"
                )
        elif context.get("case_memory_count"):
            scores    = context.get("case_memory_scores", [])
            max_score = max(scores) if scores else 0.0
            tier      = "LOW INFLUENCE" if max_score < 0.85 else "REFERENCE"
            case_memory_section = (
                f"\n=== CASE MEMORY ({tier}, max_similarity={max_score:.2f}) ===\n"
                "Use as reference only — never override alert signals.\n"
            )

        # ── Format web evidence with numbered sources ──────────────────────
        # Parse URLs from evidence so the LLM can cite them by number inline
        web_sources = re.findall(r'https?://[^\s\])"]+', evidence)
        web_sources = list(dict.fromkeys(web_sources))[:10]  # deduplicate, cap at 10
        if web_sources:
            sources_index = "\n".join(
                f"  [{i+1}] {url}" for i, url in enumerate(web_sources)
            )
            evidence_section = (
                f"Sources index (cite as (source: [N] url) in your analysis):\n"
                f"{sources_index}\n\n"
                f"Full content:\n{evidence}"
            )
        else:
            evidence_section = evidence if evidence else "No web evidence — rely on alert signals only."

        is_anti_bot = is_scraping_anti_bot_case(primary_signals, alert_data, raw_alert)
        schema_contract = (
            JSON_SCHEMA_CONTRACT.replace(
                "\n}\n\nReturn", SCRAPING_ANALYSIS_SCHEMA + "\n}\n\nReturn"
            )
            if is_anti_bot
            else JSON_SCHEMA_CONTRACT
        )

        return f"""
=== INCIDENT SIGNALS (TIER 1 — PRIMARY SOURCE) ===
Exception      : {exception}
Message        : {message}
File           : {location}
Category       : {classifier}
Service Target : {service}
Bug Type       : {bug_type}

=== CLASSIFIER ANALYSIS — READ BEFORE WRITING ===
{reasoning}
CONSTRAINT: Your analysis MUST be consistent with the classifier analysis above.
Do NOT contradict it. If it says "timeout on internal service", do not write about expired credentials.

=== STACK TRACE ===
Crash point    : {stack["crash_line"] or "(none)"}
PHP files      : {", ".join(stack["php_files"]) or "(none)"}
Namespaces     : {", ".join(stack["namespaces"]) or "(none)"}
Key components : {", ".join(stack["identifiers"]) or "(none)"}

Call chain (innermost → outermost):
{call_chain_str}
{tier1_block}
{scraping_block}
{case_memory_section}
{code_location_section}
=== WEB EVIDENCE (supporting only — cannot override alert signals) ===
{evidence_section}

=== YOUR TASK ===
Read the signals above and produce a structured RCA report for THIS incident.

GROUNDING — mandatory for every field:
- Root every claim in a specific signal from the alert (exception, file, HTTP code, stack trace line).
- When web evidence supports or refines a claim, cite it inline as (source: [N] url).
- If a component does not appear in the alert or evidence, do not mention it.
- Bug type is already set to "{bug_type}" — use this exact value.

TECHNICAL ANALYSIS — must contain:
- What exactly failed: which component, which operation, at which line.
- Why it failed: the technical mechanism (e.g. proxy returned HTTP 407, credentials rejected).
- What the impact is: which downstream system is affected.
- If web evidence explains a known cause for this exception type, paraphrase it and cite the source.

MOST COMMON CAUSES — rank 1: cite the single strongest signal from the alert.
- "cause" field: short label only (5-8 words max).
- "explanation" field: DO NOT repeat technical_analysis. Instead write:
  1. The specific mechanism that triggers this cause (1 sentence).
  2. The observable impact on the system (1 sentence).
  Keep it under 3 sentences, no citations needed here.

ALTERNATIVE CAUSES — MANDATORY, minimum 3 entries, never empty [].
Format exactly: cause 1 / cause 2 / cause 3 (at least 3, up to 5).
Use the known patterns provided and the alert signals to derive them.
If you return [] for alternative_causes the output is invalid.
Each entry must have a "cause" and a "reason_not_excluded".
Example causes for proxy/auth failures: expired credentials, wrong proxy host,
network firewall blocking outbound, proxy service outage, missing env variable.

INVESTIGATION — diagnostic commands ONLY, no fixes:
- Provide real, copy-paste-ready commands (grep, curl, php artisan tinker, cat, tail -f).
- Each check must have a "confirmed" output and a "refuted" output.

PRACTICAL ACTIONS — after investigation confirms the cause:
- Provide exactly 3 steps: Immediate / Short-term / Long-term.
- Each step MUST have ALL fields: "step", "narrative", "command", "code_snippet", "snippet_language".
- "command" is REQUIRED for every step — a real bash/PHP/artisan command, copy-paste ready.
- "narrative": 1-2 sentences explaining WHY this step solves the problem, grounded in the alert signals.
- "code_snippet": relevant code/config block for steps 2 and 3. Use "" if not applicable.
- Base your actions EXCLUSIVELY on:
    A) The specific signals from the alert (exception, message, file, line)
    B) The web evidence sources above — if a source contains a relevant command or fix, use it
    C) The validated case memory above if present
- DO NOT use generic actions like "check logs" without a specific command.
- DO NOT paste the raw alert text into any field.
- DO NOT invent actions not supported by the alert signals or web evidence.

DANGEROUS ACTIONS — ONLY include if there is a real last-resort action relevant to THIS incident.
- If there is no genuinely dangerous action relevant to this specific problem, return an empty array: []
- DO NOT invent dangerous actions just to fill the field.
{"- For CODE BUG: provide exact BEFORE/AFTER PHP snippet at the file/line from BUG LOCATION." if bug_type == "CODE BUG" else ""}
{"- For Anti-Bot case: fill scraping_analysis fully. Do NOT suggest bypassing WAF or executing challenge.js." if is_anti_bot else ""}

Return JSON matching this schema:
{schema_contract}
"""

    def _call_llm(self, prompt: str) -> str:
        return self.llm.generate(prompt, SYSTEM_PROMPT)

    def _reason_with_retries(
        self, alert_data: dict[str, Any], context: dict[str, Any]
    ) -> RCAReport:
        evidence_limit        = self.evidence_max_chars
        prompt                = self._build_prompt(alert_data, context, evidence_limit)
        last_error: Exception = RuntimeError("No attempts made.")
        raw_response          = ""
        bug_type              = context.get("bug_type", "UNKNOWN")

        log.info(
            "Bug type: %s | evidence_limit=%d chars | groq_max_tokens=%d",
            bug_type, evidence_limit,
            getattr(self.llm, "max_tokens", GROQ_MAX_TOKENS),
        )

        for attempt in range(1, self.max_retries + 1):
            log.info("Attempt %d/%d — calling LLM…", attempt, self.max_retries)
            try:
                raw_response = _redact_secrets(self._call_llm(prompt))
                if _is_non_retryable_llm_error(raw_response):
                    raise RuntimeError(raw_response)
                if _is_payload_too_large_error(raw_response):
                    raise RuntimeError(raw_response)

                data = _extract_json(raw_response)
                data = _validate_rca(data, bug_type)
                data = _post_validate_rca(data, alert_data, context)

                log.info("RCA generated on attempt %d.", attempt)
                valid_fields = {
                    k: data[k] for k in RCAReport.__dataclass_fields__ if k in data
                }
                return RCAReport(**valid_fields, raw_response=raw_response)

            except (json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                log.warning("Parse error on attempt %d: %s", attempt, exc)
            except Exception as exc:
                last_error = exc
                log.warning("LLM call failed on attempt %d: %s", attempt, exc)

            if _is_non_retryable_llm_error(raw_response):
                log.error("Non-retryable LLM error: %s", raw_response)
                break

            if _is_payload_too_large_error(raw_response) and evidence_limit > 1500:
                evidence_limit = max(1500, evidence_limit // 2)
                prompt = self._build_prompt(alert_data, context, evidence_limit)
                log.warning("Payload too large — retrying with evidence_limit=%d", evidence_limit)
                continue

            if attempt < self.max_retries:
                delay = RETRY_BASE_DELAY * (2 ** (attempt - 1))
                log.info("Retrying in %.1fs…", delay)
                time.sleep(delay)

        log.error("All %d attempts failed: %s", self.max_retries, last_error)
        return RCAReport(
            root_cause_likely={
                "bug_type":           bug_type,
                "summary":            "Could not determine root cause.",
                "technical_analysis": _redact_secrets(
                    raw_response[:1_000] if raw_response else str(last_error)
                ),
                "most_common_causes": [],
            },
            parse_success=False,
            raw_response=raw_response,
        )