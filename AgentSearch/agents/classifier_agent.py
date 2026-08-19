import sys
import json
import os
import re
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import requests
from utils.llm_client import LLMClient


class ClassifierAgent:

    def __init__(self, llm_client=None):
        provider = os.environ.get("LLM_PROVIDER", "groq")
        model = (
            os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
            if provider == "ollama"
            else os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
        )
        self.llm = llm_client or LLMClient(model=model, provider=provider)
        self.gemini_api_key = (
            os.environ.get("GEMINI_API_KEY")
            or os.environ.get("API_KEY_gemini")
            or os.environ.get("API_KEY_GEMINI")
        )
        self.gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

    # ─────────────────────────────────────────────────────────────────────────
    # Internal helpers
    # ─────────────────────────────────────────────────────────────────────────

    def _call_gemini(self, prompt: str, system_prompt: str) -> str:
        """Route to configured LLM provider. Uses Gemini if available, else falls back to self.llm."""
        # If provider is ollama, skip Gemini/Groq entirely
        if os.environ.get("LLM_PROVIDER", "groq") == "ollama":
            return self.llm.generate(prompt, system_prompt)

        if not self.gemini_api_key:
            return self.llm.generate(prompt, system_prompt)

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096},
        }

        try:
            response = requests.post(url, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            candidates = data.get("candidates", [])
            if not candidates:
                return self.llm.generate(prompt, system_prompt)

            content = candidates[0].get("content", {})
            parts = content.get("parts", [])
            text = "".join(
                part.get("text", "") for part in parts if isinstance(part, dict)
            )
            if text.strip():
                return text
        except Exception:
            pass

        return self.llm.generate(prompt, system_prompt)

    # ─────────────────────────────────────────────────────────────────────────
    # Post-processing guards (deterministic overrides)
    # ─────────────────────────────────────────────────────────────────────────

    def _postprocess_service_target(self, result: dict, raw_alert: str) -> dict:
        exc = str(result.get("exception", "")).lower()
        msg = str(result.get("message", "")).lower()
        file_path = str(result.get("file", "")).lower()
        alert_lower = raw_alert.lower()
        combined = f"{exc} {msg} {file_path} {alert_lower}"

        def _override(field: str, new_val: str, reason: str) -> None:
            if result.get(field) != new_val:
                result["_postprocess_note"] = reason
                result[field] = new_val

        # Rule K — PHP method signature incompatibility
        php_signature_error = (
            "errorexception" in exc
            and any(tok in msg for tok in (
                "should be compatible", "declaration of", "must be compatible",
                "must implement interface", "cannot redeclare",
            ))
        )
        if php_signature_error:
            _override("classifier", "Infra Failure", "postprocess:php_signature")
            _override("service_target", "API Middleware", "postprocess:php_signature")
            return result

        # Rule L — Proxy authentication failure (407 / credentials expirés)
        proxy_auth_failure = (
            "proxy authentication required" in msg
            or "proxy authentication required" in alert_lower
            or re.search(r"\b407\b", combined)
        )
        if proxy_auth_failure:
            _override("classifier", "Infra Failure", "postprocess:proxy_auth")
            _override("service_target", "Proxy Credentials", "postprocess:proxy_auth")

        # Rule G — Redis / OOM
        redis_signals = (
            "redisexception" in exc
            or "predisexception" in exc
            or any(tok in msg for tok in ("oom", "maxmemory", "out of memory"))
        )
        if redis_signals:
            _override("service_target", "Redis", "postprocess:redis_oom")
            _override("classifier", "Infra Failure", "postprocess:redis_oom")

        # Rule H — Laravel Queue retry limit
        elif "maxattemptsexceededexception" in exc:
            _override("service_target", "Laravel Queue", "postprocess:max_attempts")
            _override("classifier", "Infra Failure", "postprocess:max_attempts")

        # Rule I — PHP max_execution_time
        php_exec_timeout = (
            "maximumexecutiontimeexceeded" in exc
            or "maximum execution time" in msg
            or ("fatalerror" in exc and "execution time" in msg)
            or re.search(r"max(?:imum)?\s+execution\s+time\s+of\s+\d+", combined)
        )
        if php_exec_timeout:
            _override("classifier", "Infra Failure", "postprocess:php_exec_timeout")
            _override("service_target", "Laravel Queue", "postprocess:php_exec_timeout")

        # Rule J — cURL / HTTP network timeout
        network_timeout = any(
            tok in combined
            for tok in (
                "curl error 28", "operation timed out", "connection timed out",
                "gateway timeout", "504", "transfer closed",
            )
        )
        if network_timeout and not php_exec_timeout and not proxy_auth_failure:
            if result.get("classifier") != "Crawl Timeout":
                _override("classifier", "Crawl Timeout", "postprocess:network_timeout")
            if result.get("service_target") in (None, "", "Unknown"):
                result["service_target"] = "Proxy Pool"

        # Rule M — Token generation timeout (internal service failure, not Crawl Timeout)
        token_generation_failure = "networktokengenerationexception" in exc
        if token_generation_failure:
            _override("classifier", "Infra Failure", "postprocess:token_generation_timeout")
            _override("service_target", "Token Service", "postprocess:token_generation_timeout")

        # Rule — SQLSTATE / database errors
        sqlstate_error = (
            "sqlstate" in exc.lower()
            or "queryexception" in exc.lower()
            or "illuminate\\database" in combined
            or re.search(r"sqlstate\[\w+\]", combined)
        )
        if sqlstate_error and not redis_signals:
            raw_exc_field = str(result.get("exception", ""))
            if (
                raw_exc_field.upper().startswith("SQLSTATE")
                or re.match(r"SQLSTATE\s*\[", raw_exc_field, re.IGNORECASE)
                or "\\" in raw_exc_field
            ):
                class_match = re.search(
                    r"\bException([A-Z][a-zA-Z]+Exception)\b"
                    r"|\b(Query|Integrity|Connection|Constraint)Exception\b",
                    raw_alert,
                )
                if class_match:
                    result["exception"] = next(g for g in class_match.groups() if g)
                else:
                    result["exception"] = "QueryException"
                if not result.get("message") or result["message"] == raw_exc_field:
                    result["message"] = raw_exc_field

            null_constraint = (
                bool(re.search(r"sqlstate\[23000\]", combined))
                or "integrity constraint violation" in combined
            ) and "cannot be null" in combined

            job_match = re.search(
                r"Failed Job:\s*([A-Za-z][a-zA-Z0-9]*?)(?=SQLSTATE|\s|$)", raw_alert
            )

            _override("classifier", "Parser Error", "postprocess:sqlstate_parser")
            if null_constraint:
                if job_match:
                    _override("service_target", job_match.group(1), "postprocess:null_constraint_parser")
                elif result.get("service_target") in (None, "", "Unknown", "MySQL database", "MySQL / Laravel Job"):
                    _override("service_target", "Review Parser", "postprocess:null_constraint_parser")
            else:
                if job_match:
                    _override("service_target", job_match.group(1), "postprocess:sqlstate_job")
                elif result.get("service_target") in (None, "", "Unknown", "MySQL database"):
                    _override("service_target", "MySQL / Laravel Job", "postprocess:sqlstate")

        return result

    def _enrich_reasoning(self, result: dict, raw_alert: str) -> dict:
        reasoning = str(result.get("reasoning", "")).strip()

        # Patterns that indicate a weak/generic reasoning (metadata repeat or rule reference)
        weak_patterns = (
            "matches the trigger", "indicates a timeout", "which matches",
            "triggering the", "alert indicates",
            "rule 1", "rule 2", "rule 3", "rule 4", "rule 5", "rule 6",
            "rule i", "rule j", "rule g", "rule h",
            "classified as", "the alert reports",   # pure metadata repetition
        )
        is_weak = (
            len(reasoning) < 80
            or any(p in reasoning.lower() for p in weak_patterns)
        )
        if not is_weak:
            return result

        exc       = result.get("exception", "Unknown")
        msg       = (result.get("message") or "")[:120]
        target    = result.get("service_target", "Unknown")
        classifier = result.get("classifier", "Unknown")
        exc_lower = exc.lower()
        msg_lower = msg.lower()

        # Concept-based fallback reasoning per category
        if classifier == "Infra Failure":
            if any(t in exc_lower for t in ("networktokengenerationexception",)) or "token generation" in msg_lower:
                result["reasoning"] = (
                    f"The token generation service (proxy-svc) failed to respond within the timeout — "
                    f"the internal cURL call timed out after {msg[:60] if msg else '90 seconds'}. "
                    f"This means our infrastructure cannot obtain a valid proxy token for outbound requests. "
                    f"This is not a Crawl Timeout — the failure is in our internal token service, not in the connection to the target site."
                )
            elif any(t in exc_lower for t in ("redisexception", "predisexception")) or "oom" in msg_lower or "maxmemory" in msg_lower:
                result["reasoning"] = (
                    f"Redis hit its memory limit (maxmemory) and is rejecting write commands with an OOM error. "
                    f"Horizon workers cannot enqueue or process scraping jobs until memory is freed or the limit is raised. "
                    f"This is not a Crawl Timeout — the failure is at the Redis infrastructure layer, not in the HTTP connection."
                )
            elif "proxy authentication" in msg_lower or "407" in msg_lower:
                result["reasoning"] = (
                    f"The outbound HTTP request was blocked by the proxy server because the credentials are invalid or expired (HTTP 407). "
                    f"No data can be fetched from {target} until the proxy credentials are rotated and reloaded. "
                    f"This is not an Anti-Bot Block — the rejection comes from our own proxy infrastructure, not the target site."
                )
            elif "maxattemptsexceeded" in exc_lower:
                result["reasoning"] = (
                    f"The Laravel job for {target} has been retried the maximum number of times and will no longer be attempted. "
                    f"This means a scraping task has permanently failed — root cause of the retries needs investigation. "
                    f"This is not a Parser Error — the failure is in job execution, not in data parsing."
                )
            elif "maximumexecutiontime" in exc_lower or "maximum execution time" in msg_lower:
                result["reasoning"] = (
                    f"The PHP worker exceeded the maximum execution time, causing the job to be killed mid-execution. "
                    f"This indicates a slow or stuck operation — likely a network call or database query without timeout. "
                    f"This is not a Crawl Timeout — the timeout is enforced by PHP, not by the HTTP client."
                )
            else:
                result["reasoning"] = (
                    f"The Zembra infrastructure failed internally while processing a job for {target}. "
                    f"The error '{msg}' indicates a system-level failure in our own stack, not in the target site. "
                    f"Investigation should focus on our infrastructure components, not the external site."
                )

        elif classifier == "Token Failure":
            result["reasoning"] = (
                f"The authentication token used to access {target} has expired or been invalidated. "
                f"The API client at the APIClients layer can no longer make authenticated requests until the token is refreshed. "
                f"This is not an Infra Failure — the infrastructure is working, but the credential for this specific API is no longer valid."
            )

        elif classifier == "Parser Error":
            result["reasoning"] = (
                f"The scraper successfully fetched data from {target} but failed to save it to the database. "
                f"The error '{msg}' indicates the parsed payload is missing a required field or contains an incompatible value. "
                f"This is not an Infra Failure — the database and queue are functioning, the problem is in the data mapping logic."
            )

        elif classifier == "Anti-Bot Block":
            result["reasoning"] = (
                f"The target site {target} is actively blocking the scraper — the request was rejected before any data was returned. "
                f"The error signals a WAF or bot-mitigation system that detected our scraping activity. "
                f"This is not a Crawl Timeout — a response was received, but it was a block page, not the expected content."
            )

        elif classifier == "Crawl Timeout":
            result["reasoning"] = (
                f"The HTTP request to {target} timed out — no response was received within the allowed time. "
                f"This could indicate a slow target site, proxy latency, or a network issue between our workers and the target. "
                f"This is not an Infra Failure — our infrastructure is running, but the outbound connection did not complete."
            )

        elif classifier == "Target Error":
            result["reasoning"] = (
                f"The target listing or page at {target} no longer exists or returned an error response (404/410). "
                f"This is an expected failure for deleted or unavailable content — not a bug in our infrastructure or parser. "
                f"The job should be marked as resolved and the listing deactivated in our system."
            )

        else:
            result["reasoning"] = (
                f"The alert indicates a failure in the {classifier} category while processing {target}. "
                f"Message: '{msg}'. "
                f"Investigation should focus on the {target} component and the specific error pattern."
            )

        return result

    # ─────────────────────────────────────────────────────────────────────────
    # Deterministic signal tokens
    # ─────────────────────────────────────────────────────────────────────────

    _WAF_TOKENS = [
        "cloudflare", "challenge.js", "challenges.cloudflare.com",
        "just a moment", "awswaf", "aws waf", "turnstile", "cf-ray",
        "datadome", "imperva", "incapsula", "perimeterx", "px.js",
        "interstitial", "verifying your connection", "captcha",
        "robot", "bot detection", "recaptcha", "hcaptcha",
    ]
    _INFRA_TOKENS = [
        "redisexception", "predisexception", "oom", "maxmemory",
        "out of memory", "maxattemptsexceeded", "maximumexecutiontimeexceeded",
        "socketcollection", "fast-cgi-client", "deadlock", "lock wait timeout",
        "proxy authentication required",
    ]
    _NETWORK_TOKENS = [
        "curl error 28", "operation timed out", "connection timed out",
        "gateway timeout", "transfer closed", "ssl handshake",
    ]

    def _scan_full_alert(self, raw_alert: str) -> list[str]:
        found = []
        lower = raw_alert.lower()
        for token in self._WAF_TOKENS + self._INFRA_TOKENS + self._NETWORK_TOKENS:
            if token in lower and token not in found:
                found.append(token.replace(" ", ".").replace("-", ""))
        return found

    def extract_query_keywords(self, raw_alert: str, classification: dict) -> list[str]:
        """
        Extrait des signaux diagnostics techniques à forte valeur sémantique.
        Deuxième passe LLM dédiée aux keywords — remplace les keywords faibles du classifier.
        """
        # Step 1 — signaux déterministes connus (WAF, infra, network)
        deterministic = self._scan_full_alert(raw_alert)

        system_prompt = """
Tu es un expert SRE et Web Scraping chargé d'extraire des mots-clés techniques à forte valeur diagnostique depuis une alerte brute.

OBJECTIF : Extraire uniquement les signaux techniques les plus pertinents pour la recherche de similarité, le RCA et la génération de requêtes de recherche Stack Overflow / GitHub.

RÈGLES :
- Ne pas se limiter aux mots exacts présents dans le message — déduire les concepts techniques lorsque les preuves sont explicites.
- Privilégier les signaux à forte valeur sémantique (mécanisme de l'échec, composant concerné, technologie impliquée).
- Ignorer le bruit : timestamps, chemins de fichiers complets, HTML générique, IDs aléatoires, nonces, tokens.
- Les mots-clés doivent être courts, réutilisables et orientés diagnostic.
- Retourner entre 5 et 15 mots-clés maximum.

Output : un tableau JSON de chaînes en minuscules uniquement. Pas de markdown, pas d'explication.
"""
        prompt = f"""
Alerte brute :
{raw_alert[:2000]}

Reasoning de l'incident :
{classification.get('reasoning', '')}

Catégorie : {classification.get('classifier', '')}
Composant défaillant : {classification.get('service_target', '')}
Exception : {classification.get('exception', '')}
Message : {classification.get('message', '')}

Extrais les mots-clés techniques qui décrivent le concept du problème et aident à trouver un fix.
"""
        print("   [Classifier] Extraction des keywords diagnostics...")
        raw = self._call_gemini(prompt, system_prompt)

        llm_keywords: list[str] = []
        try:
            parsed = json.loads(raw.strip())
            if isinstance(parsed, list):
                llm_keywords = [str(k).lower() for k in parsed if k]
        except Exception:
            pass

        if not llm_keywords:
            try:
                match = re.search(r"\[.*?\]", raw, re.DOTALL)
                if match:
                    parsed = json.loads(match.group())
                    if isinstance(parsed, list):
                        llm_keywords = [str(k).lower() for k in parsed if k]
            except Exception:
                pass

        # Merge : déterministes en premier (signaux certains), puis LLM
        merged = list(deterministic)
        deterministic_normalized = {d.replace(".", " ") for d in deterministic}
        for kw in llm_keywords:
            if kw not in merged and kw not in deterministic_normalized:
                merged.append(kw)

        if deterministic:
            print(f"   [Classifier] Signaux détectés (full scan): {deterministic}")

        return merged[:15]

    # ─────────────────────────────────────────────────────────────────────────
    # Core classification
    # ─────────────────────────────────────────────────────────────────────────

    def _classify_core(self, raw_alert: str) -> dict:
        system_prompt = """
You are a Senior SRE at Zembra, a Laravel/PHP review scraping platform.
You receive production alerts from the scraping pipeline and must classify each one.

Your classification must be grounded in what you actually read in the alert.
Do not reference rule numbers or tables in your reasoning — describe what you see.

--- CATEGORIES ---

Anti-Bot Block
  The target website is actively blocking the scraper.
  Signals: HTTP 403, 418, 429; challenge pages (cloudflare, awswaf, turnstile, challenge.js);
  CAPTCHA redirects; interstitial HTML in response body.

Crawl Timeout
  A network or HTTP timeout occurred between the scraper and the target (or proxy).
  Signals: cURL error 28, "operation timed out" in HTTP/cURL context, HTTP 504 gateway timeout.
  NOT this: PHP FatalError about max_execution_time, or fast-cgi-client crashes — those are Infra Failure.

Infra Failure
  Our own infrastructure crashed or was overloaded.
  Signals: RedisException, OOM/maxmemory, MaxAttemptsExceededException (job retry exhausted),
  PHP FatalError with "maximum execution time", fast-cgi-client/SocketCollection.php crashes,
  MySQL HY001 or server gone away.
  Proxy auth failure: HTTP 407 or "Proxy Authentication Required" — proxy credentials are
  invalid or expired. service_target must be "Proxy Credentials" (not "Proxy Pool").

Parser Error
  The scraper fetched a page but failed to map or persist the parsed payload into MySQL.
  Signals: "Undefined array key", TypeError in a parser class, MalformedXPathQueryException,
  null pointer in parser logic, SQLSTATE / QueryException / integrity constraint violations when saving data.

Token Failure
  Authentication or session token is expired or invalid.
  Signals: NetworkTokenExpiredException, OAuth errors, 401 in APIClients layer.

Target Error
  The review target no longer exists or returned an expected negative response.
  Signals: HTTP 404/410, InvalidPageException, deleted listing.

--- REASONING REQUIREMENT ---

The "reasoning" field must explain the CONCEPT of what is happening technically — not just repeat metadata.

Write like an SRE explaining to a colleague what this alert means:
1. What technically failed and WHY (the root mechanism, not just the exception name).
2. What impact this has on the system or pipeline.
3. Why this is NOT the closest alternative category.

BAD  — just repeats metadata:
  "The alert reports RedisException in /api/vendor/... Classified as Infra Failure / Redis."

GOOD — explains the concept:
  "Redis hit its maxmemory limit and is now rejecting all write commands with OOM.
   This means Horizon workers can no longer enqueue or process jobs until memory is freed or the limit is raised.
   This is not a Parser Error because the failure happens at the infrastructure layer before any data is parsed."

Never write: "The alert matches [category]." or "This triggers rule X."
Always explain WHAT is failing and WHY.

--- OUTPUT ---

Return strict JSON only. No markdown, no preamble.

{
    "exception": "Exact exception class name from the alert",
    "message": "The most informative error message from the alert — preserve the target name and HTTP code if present",
    "file": "File path from the alert, or null",
    "line": null,
    "classifier": "Anti-Bot Block | Crawl Timeout | Infra Failure | Parser Error | Token Failure | Target Error",
    "service_target": "Specific component or network name",
    "reasoning": "2-3 sentences explaining the technical concept: what failed, why, what the impact is, and why not the alternative category",
    "extracted_signals": {
        "keywords": ["3 to 6 short phrases describing the ROOT CAUSE CONCEPT — what technically failed and why. Used to search Stack Overflow and GitHub. Describe the failure mechanism using technology + symptom. Do NOT use category labels, class names, file paths, or HTTP codes alone."],
        "http_codes": ["HTTP status codes explicitly present in the alert, e.g. 403, 407, 504"],
        "sql_columns": [],
        "service_names": [],
        "timestamps": [],
        "other": []
    }
}
"""
        prompt = f"""
RAW ALERT:
{raw_alert}

Read the alert carefully. Classify the incident based on what you observe in the alert text.
Write reasoning that quotes or paraphrases specific signals you found.
"""
        print("   [Classifier] Analyse de l'alerte...")
        raw_response = self._call_gemini(prompt, system_prompt)
        return self.llm._extract_json(raw_response)

    def _extract_http_codes(self, raw_alert: str) -> list[str]:
        pattern = r"\b(10[0-3]|20[0-8]|226|30[0-8]|40[0-9]|41[0-8]|42[1-6]|428|429|431|451|50[0-9]|51[0-1])\b"
        found = re.findall(pattern, raw_alert)
        seen = set()
        unique_codes = []
        for code in found:
            if code not in seen:
                seen.add(code)
                unique_codes.append(code)
        return unique_codes

    # ─────────────────────────────────────────────────────────────────────────
    # Public entry point
    # ─────────────────────────────────────────────────────────────────────────

    def classify(self, raw_alert: str) -> dict:
        """Full classification pipeline."""
        # Step 1 — LLM reads the alert and classifies
        result = self._classify_core(raw_alert)

        # Step 2 — Deterministic correction of known misclassification patterns
        result = self._postprocess_service_target(result, raw_alert)

        # Step 3 — Replace generic/rule-based reasoning with alert-grounded text
        result = self._enrich_reasoning(result, raw_alert)

        # Step 4 — Extract HTTP codes ONLY deterministically (ignore LLM http_codes — they hallucinate)
        http_codes = self._extract_http_codes(raw_alert)
        if "extracted_signals" not in result or result["extracted_signals"] is None:
            result["extracted_signals"] = {}
        result["extracted_signals"]["http_codes"] = http_codes

        # Step 5 — Replace weak keywords with concept-focused ones via dedicated LLM call
        current_keywords = result["extracted_signals"].get("keywords", [])
        is_weak_keywords = (
            not current_keywords
            or len(current_keywords) < 2
            or all(
                any(bad in kw.lower() for bad in (
                    "forbidden", "challenge page", "html content",
                    "http 403", "http 401", "http 407", "http 404",
                    "anti-bot block", "token failure", "infra failure",
                    "parser error", "crawl timeout",
                ))
                for kw in current_keywords
            )
        )
        if is_weak_keywords:
            better_keywords = self.extract_query_keywords(raw_alert, result)
            if better_keywords:
                result["extracted_signals"]["keywords"] = better_keywords

        return result