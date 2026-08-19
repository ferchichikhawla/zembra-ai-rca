import requests
import json
import os
import re
import logging

log = logging.getLogger("LLMClient")


def _redact_secrets(text: str) -> str:
    text = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", text)
    text = re.sub(r"(AIza)[A-Za-z0-9_-]+", r"\1[REDACTED]", text)
    text = re.sub(r"(gsk_)[A-Za-z0-9_-]+", r"\1[REDACTED]", text)
    return text


def _escape_invalid_escapes(text: str) -> str:
    valid_escapes = {'"', '\\', '/', 'b', 'f', 'n', 'r', 't'}
    result = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == '\\':
            if i + 1 < n:
                next_char = text[i+1]
                if next_char in valid_escapes:
                    result.append('\\')
                    result.append(next_char)
                    i += 2
                    continue
                elif next_char == 'u':
                    if i + 5 < n and all(c in '0123456789abcdefABCDEF' for c in text[i+2:i+6]):
                        result.append(text[i:i+6])
                        i += 6
                        continue
            result.append('\\\\')
            i += 1
        else:
            result.append(text[i])
            i += 1
    return "".join(result)


class LLMClient:
    def __init__(self, model="mistral:7b", url=None, provider=None, max_tokens=None):
        self.model = model
        self.provider = provider or ("gemini" if model.lower().startswith("gemini") else "ollama")
        self.url = url or os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
        self.timeout = 600  # 10 minutes pour les analyses profondes (Ollama local)
        self.groq_timeout = int(os.environ.get("GROQ_TIMEOUT", "30"))  # fail fast pour Groq
        self.max_tokens = max_tokens if max_tokens is not None else int(
            os.environ.get("GROQ_MAX_TOKENS", "2048")
        )
        self.gemini_api_key = (
            os.environ.get("GEMINI_API_KEY")
            or os.environ.get("API_KEY_gemini")
            or os.environ.get("API_KEY_GEMINI")
        )
        self.groq_api_key = (
            os.environ.get("GROQ_API_KEY")
            or os.environ.get("Groq_API_KEY")
            or os.environ.get("GROQ_API_key")
        )
        self.gemini_url = "https://generativelanguage.googleapis.com/v1beta/models"
        self.groq_url = os.environ.get(
            "GROQ_API_URL",
            "https://api.groq.com/openai/v1/chat/completions",
        )

    def generate(self, prompt: str, system: str = "") -> str:
        if self.provider == "gemini":
            return self._generate_gemini(prompt, system)
        if self.provider == "groq":
            return self._generate_groq(prompt, system)

        return self._generate_ollama(prompt, system)

    def _generate_ollama(self, prompt: str, system: str = "") -> str:
        payload = {
            "model":  self.model,
            "prompt": prompt,
            "system": system,
            "stream": False,
            "options": {
                "temperature": 0.1,   # plus bas = plus déterministe, moins d'hallucinations
                "num_ctx":     16000, # fenêtre de contexte large
                "num_predict": 4096,  # max tokens — augmenté pour éviter la troncature JSON
            }
        }
        try:
            response = requests.post(self.url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json().get("response", "")
        except Exception as e:
            log.error("LLM call failed: %s", e)
            return f"Error: {str(e)}"

    def _generate_gemini(self, prompt: str, system: str = "") -> str:
        if not self.gemini_api_key:
            return "Error: GEMINI_API_KEY or API_KEY_gemini is missing."
        if self.gemini_api_key.startswith("gsk_"):
            return (
                "Error: API_KEY_gemini contains a Groq API key, but provider='gemini' "
                "requires a Google Gemini API key."
            )

        url = f"{self.gemini_url}/{self.model}:generateContent?key={self.gemini_api_key}"
        payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 8192,
            },
        }

        try:
            response = requests.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
            candidates = data.get("candidates", [])
            if not candidates:
                return "Error: Gemini returned no candidates."

            content = candidates[0].get("content", {})
            parts = content.get("parts", [])
            text = "".join(
                part.get("text", "") for part in parts if isinstance(part, dict)
            )
            return text.strip()
        except requests.HTTPError as e:
            status_code = e.response.status_code if e.response is not None else "unknown"
            reason = e.response.reason if e.response is not None else "HTTP error"
            body = ""
            if e.response is not None:
                body = _redact_secrets(e.response.text[:500])
            message = f"Gemini API returned {status_code} {reason}."
            if body:
                message += f" Response: {body}"
            if status_code == 429:
                message += " Rate limit or quota exceeded; retry later or change Gemini quota/model."
            log.error("Gemini call failed: %s", message)
            return f"Error: {message}"
        except Exception as e:
            error = _redact_secrets(str(e))
            log.error("Gemini call failed: %s", error)
            return f"Error: {error}"

    def _generate_groq(self, prompt: str, system: str = "") -> str:
        if not self.groq_api_key:
            return "Error: GROQ_API_KEY or Groq_API_KEY is missing."
        if not self.groq_api_key.startswith("gsk_"):
            return "Error: Groq API key must start with gsk_."

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": self.max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.groq_api_key}",
            "Content-Type": "application/json",
        }

        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                response = requests.post(
                    self.groq_url,
                    headers=headers,
                    json=payload,
                    timeout=self.groq_timeout,
                )
                response.raise_for_status()
                data = response.json()
                choices = data.get("choices", [])
                if not choices:
                    return "Error: Groq returned no choices."
                message = choices[0].get("message", {})
                return str(message.get("content", "")).strip()

            except requests.HTTPError as e:
                status_code = e.response.status_code if e.response is not None else 0
                body = _redact_secrets(e.response.text[:600]) if e.response is not None else ""

                if status_code == 429 and attempt < max_retries:
                    # Parse retry-after from Groq error body
                    wait = 20  # default wait seconds
                    retry_match = re.search(r'try again in ([\d.]+)s', body)
                    if retry_match:
                        wait = min(int(float(retry_match.group(1))) + 2, 60)
                    log.warning(
                        "Groq 429 rate limit on attempt %d/%d — waiting %ds before retry.",
                        attempt, max_retries, wait,
                    )
                    import time; time.sleep(wait)
                    continue

                reason = e.response.reason if e.response is not None else "HTTP error"
                msg = f"Groq API returned {status_code} {reason}."
                if body:
                    msg += f" Response: {body}"
                if status_code == 413:
                    msg += " Request too large; reduce RCA_EVIDENCE_MAX_CHARS in .env."
                elif status_code == 429:
                    msg += " Rate limit exceeded after all retries."
                log.error("Groq call failed: %s", msg)
                return f"Error: {msg}"

            except Exception as e:
                error = _redact_secrets(str(e))
                log.error("Groq call failed: %s", error)
                return f"Error: {error}"

        return "Error: Groq max retries exceeded."

    def generate_json(self, prompt: str, system: str = "") -> dict:
        raw = self.generate(prompt, system)
        return self._extract_json(raw)

    def _extract_json(self, text: str) -> dict:
      
        if not text or text.startswith("Error:"):
            log.warning("Empty or error response from LLM.")
            return {}

        text = text.strip()

        # 1 — parse direct
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 2 — strip fences ```json ... ```
        fence_stripped = re.sub(r"```(?:json)?\s*|\s*```", "", text).strip()
        try:
            return json.loads(fence_stripped)
        except json.JSONDecodeError:
            pass

        depth = 0
        start = None
        for i, ch in enumerate(text):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start is not None:
                    candidate = text[start: i + 1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        depth = 0
                        start = None

        # 3 — try escaping invalid backslashes
        fixed_text = _escape_invalid_escapes(text)
        if fixed_text != text:
            try:
                return json.loads(fixed_text)
            except json.JSONDecodeError:
                pass

            fixed_fence_stripped = re.sub(r"```(?:json)?\s*|\s*```", "", fixed_text).strip()
            try:
                return json.loads(fixed_fence_stripped)
            except json.JSONDecodeError:
                pass

            depth = 0
            start = None
            for i, ch in enumerate(fixed_text):
                if ch == "{":
                    if depth == 0:
                        start = i
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0 and start is not None:
                        candidate = fixed_text[start: i + 1]
                        try:
                            return json.loads(candidate)
                        except json.JSONDecodeError:
                            depth = 0
                            start = None

        log.error("Could not extract JSON from LLM response. Preview: %s", text[:200])
        return {}
