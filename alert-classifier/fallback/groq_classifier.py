"""
Groq LLM fallback classifier for low-confidence SBERT predictions.

Label taxonomy (scraping domain):
  Crawl Timeout          — network/API timeout during crawl
  Anti-Bot Block         — blocked by anti-bot protection
  Token Failure          — token expired, generation failed, race condition
  Target Error           — target server error, page deleted, rate limited
  Parser Error           — parsing failure, selector missing, HTML changed
  Infra Failure          — internal proxy, cache, DB, framework errors
"""
import json
import logging
import os
from typing import Optional, Dict


def sanitize_json_escapes(s: str) -> str:
    result = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == '\\':
            if i + 1 >= n:
                result.append('\\\\')
                i += 1
            else:
                next_char = s[i+1]
                if next_char in ['"', '\\', '/', 'b', 'f', 'n', 'r', 't']:
                    result.append(s[i:i+2])
                    i += 2
                elif next_char == 'u':
                    if i + 5 < n and all(c in '0123456789abcdefABCDEF' for c in s[i+2:i+6]):
                        result.append(s[i:i+6])
                        i += 6
                    else:
                        result.append('\\\\u')
                        i += 2
                else:
                    result.append('\\\\' + next_char)
                    i += 2
        else:
            result.append(s[i])
            i += 1
    return "".join(result)

logger = logging.getLogger("alert_classifier")


# ---------------------------------------------------------------------------
# Label taxonomy — parent labels + sub-labels
# ---------------------------------------------------------------------------

LABEL_DEFINITIONS = {
    # ── Crawl Timeout ──────────────────────────────────────────────────────
    "Crawl Timeout": (
        "SYSTEM BUG — Network or API timeout during crawl. "
        "The PHP code is correct; the network or workers are overloaded. "
        "Signals: cURL error 28 ('operation timed out'), 'Connection timed out', "
        "'Read timeout', MaxAttemptsExceededException (job exhausted all retry attempts), "
        "queue saturation, max crawl retries exceeded."
    ),

    # ── Anti-Bot Block ─────────────────────────────────────────────────────
    "Anti-Bot Block": (
        "SYSTEM BUG — Request blocked by anti-bot / anti-scraping protection. "
        "NEVER modify the PHP parsing code for these errors. "
        "Solution: IP rotation or headless browser mode. "
        "Signals: HTTP 403 (Forbidden), HTTP 418 (I'm a teapot), "
        "Cloudflare block, CAPTCHA, 'Bot detection', 'Access denied', "
        "'Just a moment', IP ban, browser fingerprint challenge."
    ),

    # ── Token Failure ──────────────────────────────────────────────────────
    "Token Failure": (
        "SYSTEM BUG — Token or authentication failure. "
        "Session expired or token pool exhausted. "
        "Signals: OutOfTokensException, NetworkTokenExpiredException, "
        "NetworkTokenGenerationException, API token expired, "
        "CSRF token expired, token generation failed, "
        "social account pool low, invalid token, token storage race condition."
    ),

    # ── Target Error ───────────────────────────────────────────────────────
    "Target Error": (
        "SYSTEM BUG (or NON-BUG for 404) — Error from the target website itself. "
        "Signals: HTTP 502 Bad Gateway, HTTP 503 Service Unavailable (site down), "
        "HTTP 429 Too Many Requests (rate limited by target), "
        "HTTP 500 Internal Server Error from target, "
        "HTTP 410 Gone, unexpected HTTP response from target. "
        "SPECIAL CASE: HTTP 404 / InvalidPageException = NON-BUG "
        "(the business page has simply closed — expected behavior)."
    ),

    # ── Parser Error ───────────────────────────────────────────────────────
    "Parser Error": (
        "CODE BUG ⚠ — The ONLY real code bug. A developer MUST fix the PHP selectors. "
        "Occurs when the target site changed its HTML/JSON structure. "
        "GOLDEN RULE (95%): if the source file is from ReviewNetworks/ folder, "
        "it is almost certainly a Parser Error. "
        "Signals: TypeError, ErrorException, 'Undefined array key', "
        "'Undefined index', MissingFieldException, InvalidDataFormatFromSource, "
        "DOM element not found, XPath/Regex selector broken, "
        "scraped count mismatch, return value type error, "
        "HTML structure changed since last scrape."
    ),

    # ── Infra Failure ──────────────────────────────────────────────────────
    "Infra Failure": (
        "SYSTEM BUG — Internal Zembra infrastructure failure. "
        "The code is correct but physical resources are saturated or unavailable. "
        "Signals: ProxyServiceException (internal proxy failure), "
        "SQLSTATE HY001 (MySQL out of memory / sort buffer), "
        "MySQL deadlock or DB lock timeout, Redis OOM / maxmemory, "
        "Redis connection refused, 'Maximum execution time exceeded', "
        "Fatal error (PHP memory limit), job timeout (not crawl timeout), "
        "socket error, proxy-svc internal error, framework code error."
    ),
}

# Flat list for validation
ALL_LABELS = list(LABEL_DEFINITIONS.keys())

# Sub-label → parent label mapping (for reference/logging)
SUBLABEL_MAP = {
    # Crawl Timeout
    "Max Crawl Retries":        "Crawl Timeout",
    # Anti-Bot Block
    # (no named sub-labels, all are Anti-Bot Block)
    # Token Failure
    "API Token Expired":        "Token Failure",
    "API Token Gen Failed":     "Token Failure",
    "CSRF Token Expired":       "Token Failure",
    "Token Storage Race":       "Token Failure",
    "Social Account Pool Low":  "Token Failure",
    # Target Error
    "Target Server Error":      "Target Error",
    "Target Page Deleted":      "Target Error",
    "Scraper Rate Limited":     "Target Error",
    # Parser Error
    "Parser Type Mismatch":     "Parser Error",
    "Missing Selector Key":     "Parser Error",
    "HTML Structure Changed":   "Parser Error",
    "Scraped Count Mismatch":   "Parser Error",
    # Infra Failure
    "Internal Proxy Failure":   "Infra Failure",
    "Cache Failure":            "Infra Failure",
    "DB Sort Buffer OOM":       "Infra Failure",
    "DB Lock Timeout":          "Infra Failure",
    "Framework Code Error":     "Infra Failure",
}


class GroqClassifier:
    """Groq LLM-based fallback classifier for low-confidence SBERT predictions."""

    def __init__(self):
        self.enabled = False
        self.api_key = os.environ.get("GROQ_API_KEY", "").strip()
        if self.api_key:
            try:
                import httpx
                from groq import Groq
                self.client = Groq(api_key=self.api_key, http_client=httpx.Client(timeout=20.0))
                self.enabled = True
                logger.info("Groq classifier enabled")
            except ImportError:
                logger.warning("groq package not installed — Groq fallback disabled")

    def classify(
        self,
        message: str,
        exception: str = "",
        sbert_prediction: Optional[Dict] = None,
    ) -> Optional[Dict]:
        """
        Classify alert using Groq LLM.

        Args:
            message:          Raw or cleaned alert message
            exception:        Extracted exception class name
            sbert_prediction: SBERT result dict (for context)

        Returns:
            Dict with label, confidence, reason — or None on failure
        """
        if not self.enabled:
            return None

        try:
            from utils.groq_client import check_cooldown
            if check_cooldown():
                return None
        except Exception:
            pass

        try:
            # Build label descriptions
            label_list = "\n".join(
                f"- {label}: {desc}" for label, desc in LABEL_DEFINITIONS.items()
            )

            # Add SBERT context if available
            sbert_context = ""
            if sbert_prediction and "top3" in sbert_prediction:
                sbert_context = "\nSBERT top-3 predictions (for reference):\n"
                for item in sbert_prediction["top3"]:
                    sbert_context += f"  - {item['label']}: {item['confidence']}%\n"

            prompt = f"""You are an expert in classifying web scraping alerts.
Classify the alert below into EXACTLY ONE of these 6 categories:

{label_list}

Alert:
{message[:1500]}

Exception: {exception or "None"}
{sbert_context}

Rules (apply in this priority order):
1. GOLDEN RULE: If source file path contains "ReviewNetworks/" → "Parser Error" (95% certain)
2. cURL error 28, 'operation timed out', 'Connection timed out', MaxAttemptsExceededException → "Crawl Timeout"
3. HTTP 403, HTTP 418, Cloudflare, Captcha, 'Bot detection', 'Just a moment', 'Access denied' → "Anti-Bot Block"
4. OutOfTokensException, NetworkTokenExpiredException, NetworkTokenGenerationException, token/CSRF expired → "Token Failure"
5. HTTP 502, HTTP 503 (site down), HTTP 429 (rate limited), HTTP 410 → "Target Error"
   EXCEPTION: HTTP 404 / InvalidPageException → "Target Error" (NON-BUG, business closed)
6. TypeError, ErrorException, 'Undefined array key', 'Undefined index', MissingFieldException, XPath/selector broken → "Parser Error"
7. ProxyServiceException, SQLSTATE HY001, Redis OOM, MySQL deadlock, 'Maximum execution time', fatal error → "Infra Failure"

Respond ONLY with valid JSON (no markdown):
{{"label": "one of the 6 categories", "confidence": 80, "reason": "brief explanation"}}"""

            response = self.client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=200,
            )

            result_text = response.choices[0].message.content.strip()

            # Strip markdown code blocks if present
            result_text = result_text.strip("`")
            if result_text.startswith("json"):
                result_text = result_text[4:].strip()

            result_text = sanitize_json_escapes(result_text)
            result = json.loads(result_text)

            if not isinstance(result, dict):
                return None

            label = result.get("label", "").strip()

            # Validate label
            if label not in ALL_LABELS:
                # Try case-insensitive match
                for valid in ALL_LABELS:
                    if valid.lower() == label.lower():
                        label = valid
                        break
                else:
                    logger.warning(f"Groq returned unknown label: {label}")
                    return None

            confidence = float(result.get("confidence", 75))
            reason = result.get("reason", "Groq LLM classification")

            logger.info(f"Groq classified: {label} ({confidence}%) — {reason}")

            return {
                "label": label,
                "confidence": confidence,
                "source": "groq",
                "reason": reason,
            }

        except json.JSONDecodeError as e:
            logger.error(f"Groq returned invalid JSON: {e}")
            return None
        except Exception as e:
            try:
                from utils.groq_client import handle_groq_error
                handle_groq_error(e)
            except Exception:
                logger.error(f"Groq classification failed: {e}")
            return None
