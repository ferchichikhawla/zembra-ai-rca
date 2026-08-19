import os
import sys
import re
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from utils.llm_client import LLMClient


class QueryBuilderAgent:

    CATEGORY_STRATEGIES = {

        "Parser Error": {
            "layer": "CODE_LAYER",
            "focus": """
Focus ONLY on:
- PHP parser bugs
- XPath failures
- JSON extraction issues
- undefined array keys
- null handling
- malformed payload parsing

NEVER search for:
- Cloudflare
- proxies
- Redis
- infrastructure
- OAuth
"""
        },

        "Anti-Bot Block": {
            "layer": "ANTI_BOT_LAYER",
            "focus": """
Focus ONLY on:
- Cloudflare
- CAPTCHA
- TLS fingerprinting
- residential proxies
- browser impersonation
- scraping detection

NEVER search for:
- Laravel exception handling
- parser fixes
- try/catch fixes
- PHP middleware
"""
        },

        "Infra Failure": {
            "layer": "INFRA_LAYER",
            "focus": """
Focus ONLY on:
- Redis OOM / maxmemory errors
- proxy authentication failures (407, credentials)
- queue worker crashes
- retry storms
- MySQL deadlocks / connection pool
- Horizon memory leaks
- cURL proxy configuration (CURLOPT_PROXY, CURLOPT_PROXYUSERPWD)
- Laravel HTTP client proxy settings (Guzzle proxy option)

NEVER search for:
- parser fixes
- XPath
- Cloudflare bypass
- Laravel middleware auth
"""
        },

        "Crawl Timeout": {
            "layer": "NETWORK_LAYER",
            "focus": """
Focus ONLY on:
- cURL timeout errors
- connection timeout
- proxy timeout
- HTTP client timeout configuration
- network latency
- slow external API responses
- timeout retry strategies

NEVER search for:
- parser fixes
- Redis/MySQL infrastructure
- Cloudflare bypass
- OAuth tokens
"""
        },

        "Token Failure": {
            "layer": "AUTH_LAYER",
            "focus": """
Focus ONLY on:
- OAuth lifecycle
- token expiration
- refresh workflows
- token pools
- credential rotation
- API authentication failures

NEVER search for:
- parser fixes
- Laravel middleware generation
- try/catch
- PHP exception handling
"""
        },

        "Target Error": {
            "layer": "TARGET_LAYER",
            "focus": """
Focus ONLY on:
- external API instability
- pagination drift
- inconsistent payloads
- review count mismatch
- deleted pages
- temporary outages

NEVER search for:
- parser fixes
- Laravel exception handling
"""
        }
    }

    BANNED_PATTERNS = [
        "stack overflow",
        "reddit",
        "github",
        ".php line",
        ".php:",
        "vendor/",
        "app/http",
        "try catch",
        "debugging techniques",
        "exception handling best practices"
    ]

    def __init__(self, llm_client=None):
        provider = os.environ.get("LLM_PROVIDER", "groq")
        model = (
            os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
            if provider == "ollama"
            else os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
        )
        self.llm = llm_client or LLMClient(model=model, provider=provider)

    def build_queries(self, classification: dict, raw_alert: str = "") -> dict:

        category = classification.get("classifier", "Unknown")
        exception = classification.get("exception", "")
        message = classification.get("message", "")
        reasoning = classification.get("reasoning", "")
        service_target = (classification.get("service_target") or "Unknown").strip()
        confidence = float(classification.get("confidence") or 0.0)
        keyword_signals = self._extract_keyword_signals(classification)

        strategy = self.CATEGORY_STRATEGIES.get(
            category,
            self.CATEGORY_STRATEGIES["Infra Failure"]
        )

        system_prompt = f"""
You are an SRE engineer tasked with finding solutions to a production incident.
Your goal is to generate web search queries that will find actionable solutions,
documentation, or community answers for THIS specific incident.

FAILURE DOMAIN: {strategy['layer']}

SEARCH FOCUS:
{strategy['focus']}

QUERY RULES:
- Each query must be derived directly from the incident signals below (exception,
    message, category, reasoning, extracted keywords). Do NOT invent terms not present in the incident.
- You must leverage the provided classification reasoning (under 'Context' in the prompt) to target the specific root cause and failing layer.
- Each query must target a DIFFERENT angle: cause, fix, configuration, workaround.
- Queries must look like something a senior SRE would type into Google or Stack Overflow.
- Maximum 8 words per query. No file paths, no PHP code snippets.
- Do NOT include generic terms like "best practices", "debugging", "try catch".
- Do NOT use hardcoded examples or external templates; build only from the classification and reasoning.
- Primary anchor: service_target = {service_target}
- Confidence score: {confidence:.2f}
- Do not mention Redis, MySQL, Celery, Horizon, or Proxy Pool unless that component
    appears in service_target, the extracted keywords, the reasoning, or the raw alert itself.

EXTRACTED KEYWORDS:
{", ".join(keyword_signals) if keyword_signals else "(none)"}
"""

        prompt = f"""
INCIDENT SIGNALS:
  Exception : {exception}
  Message   : {message}
  Category  : {category}
  Context   : {reasoning}

Based ONLY on these signals, generate exactly 5 web search queries that would help
an SRE find a solution to this specific incident.

Each query must:
1. Be grounded in a signal from the incident above (exception name, error message,
   HTTP code, component name, classification reasoning in Context, etc.)
2. Target a technical angle (root cause / fix / configuration / workaround)
3. Be concise and technical — as if typed into Stack Overflow or Google

Prefer the extracted keywords and details from the Context (reasoning) when they are available.
Build queries that combine those signals with the exception/message to target the underlying issue.
Do not rely on example phrases; derive queries from the signals and reasoning only.
Use the service_target as the main component anchor when confidence is high.
If confidence is low, stay component-neutral rather than guessing Redis/MySQL.

Output JSON only:
{{
    "queries": [
        "query derived from signal 1",
        "query derived from signal 2",
        "query derived from signal 3",
        "query derived from signal 4",
        "query derived from signal 5"
    ]
}}
"""

        print(f"   [QueryBuilder] Building {category} queries...")

        result = self.llm.generate_json(prompt, system_prompt)

        queries = result.get("queries", [])
        cleaned = []

        for q in queries:

            q = q.strip()
            q_lower = q.lower()

            if any(b in q_lower for b in self.BANNED_PATTERNS):
                continue

            if self._contains_unsupported_component(q_lower, classification, keyword_signals, raw_alert):
                continue

            if len(q.split()) > 8:
                continue

            if "/" in q or "\\" in q:
                continue

            if len(q) < 8:
                continue

            cleaned.append(q)

        if len(cleaned) < 2:
            # If the LLM returned too few usable queries, build deterministic
            # fallback queries from alert signals (exception, SQL column, raw message).
            cleaned = self._fallback_queries(classification, raw_alert, keyword_signals)

        return {
            "queries": cleaned[:5],
            "layer": strategy["layer"],
            "category": category
        }

    def _fallback_queries(
        self,
        classification: dict,
        raw_alert: str,
        keyword_signals: list[str] | None = None,
    ) -> list:
        """Generate deterministic fallback queries when LLM output is insufficient.

        Tries to derive useful search phrases from the exception, message and
        any SQL column patterns present in the raw alert. Keeps queries concise
        and filters banned patterns.
        """
        exc = (classification.get("exception") or "").strip()
        msg = (classification.get("message") or "").strip()
        service_target = (classification.get("service_target") or "").strip()
        keywords = [k.strip() for k in (keyword_signals or []) if isinstance(k, str) and k.strip()]

        combined = (raw_alert or "") + " " + msg

        candidates: list[str] = []

        # 0) keyword-based query seeds from classifier extraction
        if keywords:
            key_seed = self._compose_keyword_seed(keywords)
            if key_seed:
                candidates.append(key_seed)

            if exc:
                candidates.append(f"{exc} {' '.join(keywords[:3])}")

            if msg:
                candidates.append(f"{' '.join(keywords[:3])} {msg.split()[0]}")

        if service_target:
            if exc:
                candidates.append(f"{service_target} {exc}")
            elif msg:
                candidates.append(f"{service_target} {msg.split()[0]}")

        # 1) exception-focused — only for Parser Error (null field is not relevant for Infra/network failures)
        category = (classification.get("classifier") or "").strip()
        if exc and category == "Parser Error":
            candidates.append(f"{exc} parser null field")

        # 2) SQL column -> JSON field style
        col_match = re.search(r"column ['\"]?(\w+)['\"]?", combined, re.IGNORECASE)
        if col_match:
            col = col_match.group(1).lower()
            candidates.append(f"{col} null NOT NULL column")
            candidates.append(f"{col} payload missing field")

        # 3) columns from SET ... = ? patterns
        sql_cols = re.findall(r"(\w+)\s*=\s*\?", combined)
        for c in sql_cols:
            c = c.lower()
            candidates.append(f"{c} parser missing payload field")

        # 4) short message fragments — only if message is specific enough
        # For Infra Failure the raw message often contains the target name (not useful for search)
        # so we prefer a keyword+exception combo instead
        if msg:
            if category == "Infra Failure" and keywords:
                # build a targeted query: exception + most specific keyword
                specific_kws = [k for k in keywords if any(
                    tok in k for tok in ("407", "proxy", "auth", "credential", "timeout", "redis", "oom")
                )]
                if specific_kws and exc:
                    candidates.append(f"{exc} {specific_kws[0]}")
                elif specific_kws:
                    candidates.append(specific_kws[0])
            else:
                words = msg.split()
                frag = " ".join(words[:6])
                if len(frag) >= 8:
                    candidates.append(frag)

        # Clean and deduplicate
        cleaned: list[str] = []
        for q in candidates:
            q = q.strip()
            q_lower = q.lower()
            if any(b in q_lower for b in self.BANNED_PATTERNS):
                continue
            if self._contains_unsupported_component(q_lower, classification, keywords, raw_alert):
                continue
            # enforce max words
            parts = q.split()
            if len(parts) > 8:
                q = " ".join(parts[:8])
            if len(q) < 8:
                continue
            if q not in cleaned:
                cleaned.append(q)

        return cleaned[:5]

    def _contains_unsupported_component(
        self,
        query_lower: str,
        classification: dict,
        keyword_signals: list[str],
        raw_alert: str,
    ) -> bool:
        """Reject component mentions that are not grounded in the incident signals."""
        grounded_text = " ".join([
            str(classification.get("service_target", "")),
            str(classification.get("exception", "")),
            str(classification.get("message", "")),
            str(classification.get("reasoning", "")),
            " ".join(keyword_signals or []),
            raw_alert or "",
        ]).lower()

        components = ["redis", "mysql", "celery", "horizon", "proxy pool"]
        for component in components:
            if component in query_lower and component not in grounded_text:
                return True
        return False

    def _extract_keyword_signals(self, classification: dict) -> list[str]:
        """Read normalized search keywords from classifier output.

        Supports both the current `extracted_signals.keywords` field and a direct
        `keywords` field for compatibility.
        """
        extracted = classification.get("extracted_signals") or {}
        raw_keywords = extracted.get("keywords") or classification.get("keywords") or []

        keywords: list[str] = []
        for item in raw_keywords:
            if not isinstance(item, str):
                continue
            kw = item.strip().lower()
            if not kw:
                continue
            if kw not in keywords:
                keywords.append(kw)

        return keywords[:10]

    def _compose_keyword_seed(self, keywords: list[str]) -> str:
        """Compose a short search query seed from extracted keywords."""
        if not keywords:
            return ""

        seed_parts: list[str] = []
        for kw in keywords[:4]:
            if len(kw.split()) > 4:   # accept up to 4-word phrases
                continue
            seed_parts.append(kw)

        return " ".join(seed_parts[:6]).strip()