import sys, os, re, json
from pathlib import Path
from typing import Optional

env_path = Path(".env")
if env_path.exists():
    for line in open(env_path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


HTML_ENTITIES = {
    "&lt;": "<", "&gt;": ">", "&amp;": "&",
    "&quot;": '"', "&#39;": "'", "&nbsp;": " ",
}

def strip_html(raw: str) -> str:
    text = raw
    for ent, ch in HTML_ENTITIES.items():
        text = text.replace(ent, ch)
    # Remove script and style elements entirely (with their contents)
    text = re.sub(r"<script\b[^>]*>([\s\S]*?)</script>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<style\b[^>]*>([\s\S]*?)</style>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    def _keep_domain(match):
        url = match.group(0)
        m = re.search(r'https?://([^/:\s]+)', url)
        if m:
            host = m.group(1).lower()
            parts = host.split('.')
            if len(parts) >= 2:
                if parts[-2] in ("com", "co", "org", "net", "gov", "edu") and len(parts) >= 3:
                    return parts[-3]
                return parts[-2]
            return host
        return " "
    text = re.sub(r"https?://\S+", _keep_domain, text)
    return re.sub(r"\s+", " ", text).strip()


SYSTEM_PROMPT = """You are an expert analyst for a PHP web-scraping infrastructure.
Your job: deeply read a raw error alert, understand the core problem, and return a single JSON object.

\u2550\u2550\u2550 STEP 1 \u2014 READ AND UNDERSTAND THE ALERT \u2550\u2550\u2550

Before writing anything, answer these questions in your head:
Q1. Which website or API was being scraped? (look for "outage on X", "fetch data from X", "X: product name", or the PHP filename like VrboAPI.php \u2192 Vrbo)
Q2. What is the ROOT CAUSE of the failure? Choose the most specific one:
    - cURL timeout     \u2192 connection timed out (cURL error 28, timed out after NNN milliseconds)
    - cURL connection  \u2192 connection failed (cURL error 7, 35, 56)
    - HTTP 403         \u2192 access forbidden / blocked (often Cloudflare)
    - HTTP 429         \u2192 rate limited / too many requests
    - HTTP 404         \u2192 page not found
    - HTTP 5xx         \u2192 remote server error
    - Cloudflare       \u2192 "Just a moment", bot challenges
    - Redis error      \u2192 Redis connection or memory limit
    - Parse error      \u2192 unexpected data format, missing selector, invalid JSON
    - PHP fatal        \u2192 ErrorException, FatalError, TypeErrors
Q3. What are the key details and the exact problem? (HTTP status, cURL code, specific failure reason.
    Prioritize specific inner error payloads like "PersistedQueryNotFound" over generic outer messages.)
Q4. What should be OMITTED? (product/listing names, file paths, line numbers, timestamps, URLs, SQL)

\u2550\u2550\u2550 STEP 2 \u2014 FILL THESE FIELDS \u2550\u2550\u2550

- network      : the name of the website, API, or internal service involved.
                 For scraping/outage errors, this is the site being scraped (e.g., Vrbo, Yell).
                 For internal component/infrastructure errors (Redis, database, proxies, connection timeouts), this is the name of that service/component (e.g., Redis, Mysql).
                 Look first for an explicit name in phrases like "outage on X", "fetch data from X", or a PHP filename.
                 If none is found, look at the queue name, job class name, or repository name in the stack trace or message body.
                 Use the most specific non-generic identifier available.
                 NEVER leave this empty if a service, website, or queue name can be identified.

- exception    : PHP exception class (e.g. "UnexpectedResponseCodeException", "ErrorException"). "" if absent.
- http_code    : HTTP status as string ("403", "500"). Use "" if code is 0 or absent.
- exception_code : PHP internal exception code as string ("0", "23000"). Use "0" if absent.
- file         : full PHP file path from the alert. "" if absent.
- line         : line number as string. "" if absent.
- server_time  : timestamp string "YYYY-MM-DD HH:MM:SS". null if absent.
- severity     : "minor" only if explicitly a warning/minor issue. Otherwise "major".
- service      : internal service if mentioned: "Redis", "MySQL", "Celery", "Playwright", "Proxy". null if none.
- layer        : from file path \u2014 "ReviewNetworks", "APIClients", "Jobs", "Controllers", "Unknown".
- message      : ONE concise sentence (see rules below).
- raw_message  : keep this empty ("").

\u2550\u2550\u2550 STEP 3 \u2014 RULES FOR THE "message" FIELD \u2550\u2550\u2550

Write a single, rich sentence that captures the full error chain from the alert.
✓ Start with the network name followed by a space (NO colon after the network name).
✓ Use the actual key phrases FROM the alert — do NOT paraphrase into different vocabulary.
  For example, do NOT change "Unable to fetch data" into "failed to fetch data", "fetch failed", or "failed to retrieve". Keep "unable to fetch data" exactly.
✓ Chain together the important information pieces (what failed → direct cause → root exception)
  separated by commas to form one informative sentence.
✓ Include the root/inner exception class name (e.g., "ConstraintViolationException",
  "TimeoutException") as it adds diagnostic value — use only the short class name,
  not the full Java/PHP package path.
✓ Include the HTTP status code if non-zero and present (e.g., "HTTP 403").
✓ For count/value mismatch alerts, include the exact numbers if stated
  (e.g., "review count mismatch: expected 366, actual 365").
✓ Keep key error phrases like "cURL error 28", "Undefined array key 'url'",
  "PersistedQueryNotFound" — these are the alert's own words.
✗ REMOVE all SQL queries (e.g., "SQL [insert into ...]").
✗ REMOVE Java/PHP package prefixes (e.g., "com.foo.bar.MyClass" → just "MyClass").
✗ REMOVE duplicate/repeated text — alerts often repeat the same message 2-3 times.
✗ REMOVE "nested exception is ..." preamble — keep only the exception class name.
✗ REMOVE "constraint [null]" and similar constraint metadata.
✗ REMOVE the "Major/Minor outage on X:" prefix — it is redundant with the network field.
✗ DO NOT append the PHP exception class (the one from the "exception" field) at the end.
  But DO include inner/root exception names that explain the cause.
✗ NEVER include raw HTML, javascript, CSS, or stack traces.
✗ NEVER include "HTTP 0" or a status code of 0.
✗ OMIT listing/product names, page URLs, file paths, line numbers, and timestamps.

EXAMPLE:
  Raw: "Major outage on ApartmentRatings: Failed to pull token from source for ApartmentRatings:
  could not insert: [com.apartmentratings.model.managercenter.ManagerCenterCsrfToken]; SQL [insert
  into websimpl_aptrate.manager_center_csrf_token ...]; constraint [null]; nested exception is
  org.hibernate.exception.ConstraintViolationException: could not insert: [...]"

  Cleaned message: "ApartmentRatings failed to pull token from source, could not insert ManagerCenterCsrfToken, ConstraintViolationException"

\u2550\u2550\u2550 OUTPUT FORMAT \u2550\u2550\u2550

Return ONLY valid JSON. No markdown, no code fences, no explanation.

{
  "network": "...",
  "exception": "...",
  "http_code": "...",
  "exception_code": "0",
  "file": "...",
  "line": "...",
  "server_time": "...",
  "severity": "major",
  "service": null,
  "layer": "...",
  "message": "...",
  "raw_message": ""
}"""


def call_llm(alert_text: str, clean_text: str) -> dict:
    user_message = f"""ALERT TEXT (original):
---
{alert_text[:4000]}
---

ALERT TEXT (HTML stripped):
---
{clean_text[:4000]}
---

Return ONLY the JSON object as specified. No markdown, no explanation."""

    result = _call_ollama(user_message) or _call_groq(user_message)
    return result or {}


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


def _parse_json(content: str) -> dict:
    content = re.sub(r"^```(?:json)?\s*", "", content.strip())
    content = re.sub(r"\s*```\s*$", "", content).strip()
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise ValueError(f"No JSON object found in LLM response: {content[:200]}")

    json_str = match.group()
    json_str = sanitize_json_escapes(json_str)
    data = json.loads(json_str)

    # Normalise http_code: "0", "null", None → "" (internal representation)
    hc = str(data.get("http_code", "")).strip()
    data["http_code"] = "" if hc in ("0", "null", "None", "") else hc

    # Clean the message field
    if data.get("message"):
        msg = data["message"]
        # Strip SQL statements like SQL [insert into ...]
        msg = re.sub(r'\bSQL\s*\[[^\]]+\](?:;\s*)?', '', msg, flags=re.IGNORECASE)
        # Strip constraint info like constraint [null]
        msg = re.sub(r'\bconstraint\s*\[[^\]]*\](?:;\s*)?', '', msg, flags=re.IGNORECASE)
        # Strip nested exception is ...
        # Remove "nested exception is" preamble but preserve the exception class name
        # (the Java package prefix will be cleaned by the next regex)
        msg = re.sub(r'\bnested exception is\s+', '', msg, flags=re.IGNORECASE)
        # Strip Java package prefixes, keeping only the class name (e.g. com.foo.Bar -> Bar)
        msg = re.sub(r'\b[a-z0-9_]+(?:\.[a-z0-9_]+)*\.([A-Z]\w+)\b', r'\1', msg)
        # Remove brackets around single words (e.g. [Bar] -> Bar)
        msg = re.sub(r'\[([a-zA-Z0-9_]+)\]', r'\1', msg)

        msg = re.sub(r'\[0\]\s*:\s*', '', msg)
        msg = re.sub(r'\[0\]', '', msg)
        msg = re.sub(r'\b(?:with\s+|and\s+)?(?:HTTP\s+(?:status\s+|code\s+)?|status\s+|code\s+)0\b', '', msg, flags=re.IGNORECASE)
        msg = re.sub(r'\[(\d{3,4})\](?:\s*:\s*)', r'HTTP \1 ', msg)
        msg = re.sub(r'\[(\d{3,4})\]', r'HTTP \1', msg)
        msg = re.sub(r'\bfor\s+HTTP\s+\d+\b', '', msg)
        msg = re.sub(r'^(?:Major|Minor)\s+outage\s+on\s+\S[\S ]*?:\s*', '', msg, flags=re.IGNORECASE).strip()
        msg = re.sub(r'^(?:Major|Minor)\s+outage\s+on\s+\S[\S ]*?\s+', '', msg, flags=re.IGNORECASE).strip()
        # Remove duplicated phrase "X: X" where both sides are the same
        msg = re.sub(r'(.{10,80}):\s*\1', r'\1', msg, flags=re.IGNORECASE)
        # Remove duplicate consecutive phrases (n-gram dedup, allowing separator chars)
        msg = re.sub(r'\b(.{10,80})\b[\s,;:|]+(\1\b)+', r'\1', msg, flags=re.IGNORECASE)
        # Remove duplicate consecutive phrases (standard n-gram dedup)
        msg = re.sub(r'\b(.{10,80})\s+\1\b', r'\1', msg, flags=re.IGNORECASE)
        msg = re.sub(r'\b\S+\.amazonaws\.com\b', '', msg)
        msg = re.sub(r'\bfor\s{2,}', 'for ', msg)
        msg = re.sub(r'\bgetaddrinfo\s+for\s+failed', 'getaddrinfo failed', msg)

        # Strip exception name first before stripping trailing prepositions
        exc = data.get("exception", "")
        if exc and exc in msg:
            msg = msg.replace(exc, "").strip()

        msg = re.sub(r'\s+(?:for|from|to|in|on|at|by|with|of|and|or|but)\s*$', '', msg, flags=re.IGNORECASE)
        msg = re.sub(r'\s+', ' ', msg).strip()
        msg = msg.rstrip(' .,;:')
        data["message"] = msg

    return data


def _call_ollama(user_message: str) -> Optional[dict]:
    try:
        import ollama
        host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        client = ollama.Client(host=host)
        client.list()
        model = os.environ.get("OLLAMA_MODEL", "llama3.1:8b")
        resp = client.chat(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_message},
            ],
            options={"temperature": 0.0, "num_predict": 1024, "num_ctx": 8192},
        )
        raw = resp["message"]["content"]
        if not raw.strip():
            return None
        return _parse_json(raw)
    except Exception as e:
        print(f"[Ollama] {e}")
        return None


def _call_groq(user_message: str) -> Optional[dict]:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        print("[Groq] No GROQ_API_KEY set")
        return None
    try:
        from groq import Groq
        resp = Groq(api_key=api_key).chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_message},
            ],
            temperature=0.0,
            max_tokens=1024,
        )
        return _parse_json(resp.choices[0].message.content)
    except Exception as e:
        print(f"[Groq] {e}")
        return None


OUTPUT_KEYS = [
    "network", "exception", "http_code", "exception_code", "file", "line",
    "server_time", "severity", "service", "layer",
    "message", "raw_message",
]

GENERIC_FILES = {
    "connection", "connector", "mysqlconnection", "databasemanager", "database",
    "db", "handler", "client", "index", "api", "worker", "job", "unknown", "null",
    "phpredisconnector", "redisconnector", "redis", "redisjob", "store", "horizon",
    "illuminate", "laravel", "base", "abstract", "service",
}

def _derive_network_from_file(file_path: str) -> str:
    """
    Extrait le nom réseau depuis le chemin du fichier PHP.
    Ex: /api/.../PhpRedisConnector.php  → "PhpRedisConnector"
        /api/.../VrboAPI.php            → "VrboAPI"
        /api/.../ProxyConfig.php        → "ProxyConfig"
    """
    if not file_path:
        return ""
    basename = os.path.basename(file_path)           
    derived = re.sub(r"\.php$", "", basename, flags=re.IGNORECASE)
    if derived.lower() in GENERIC_FILES:
        return ""
    return derived


def process_alert(raw: str) -> dict:
    clean = strip_html(raw)
    llm_result = call_llm(raw.strip(), clean)

    if not llm_result:
        print("[Agent] LLM returned nothing — returning raw fallback")
        return {
            "network": "",
            "exception": "",
            "http_code": "0",
            "exception_code": "0",
            "file": "",
            "line": "",
            "server_time": None,
            "severity": "major",
            "service": None,
            "layer": "Unknown",
            "message": "Alert processing failed — LLM unavailable. See raw_message.",
            "raw_message": raw.strip(),
        }

    # Always overwrite raw_message with the true original
    llm_result["raw_message"] = raw.strip()

    # Normalize file path if it starts with glued text like "File/api/" or "ForbiddenFile/api/"
    file_path = llm_result.get("file", "")
    if file_path and "/api/" in file_path:
        llm_result["file"] = re.sub(r'^.*?(?=/api/)', '', file_path)

    # FIX 1 : network vide ou générique → dériver du service, du fichier ou des requêtes SQL/URLs
    network = str(llm_result.get("network", "")).strip()
    service = str(llm_result.get("service", "") or "").strip()
    if not network or network.lower() in GENERIC_FILES:
        if service and service.lower() not in GENERIC_FILES:
            derived = service
        else:
            file_path = llm_result.get("file", "")
            derived = _derive_network_from_file(file_path)

        if not derived:
            # Fallback 1: chercher un NomFichier.php dans la première ligne de l'alerte
            first_line = raw.strip().split('\n')[0]
            m = re.search(r'\b([A-Za-z0-9_]+)\.php', first_line)
            derived = m.group(1) if m else ""
            if derived.lower() in GENERIC_FILES:
                derived = ""

        if not derived:
            # Fallback 2: Chercher dans les requêtes SQL (e.g. update instagram_posts set)
            sql_match = re.search(r'\b(?:update|into|from|join)\s+`?([a-zA-Z0-9]+)_[a-zA-Z0-9_]+`?', raw, re.IGNORECASE)
            if sql_match:
                derived = sql_match.group(1)

        if not derived:
            # Fallback 3: Chercher des domaines de réseaux/sites connus dans les URLs
            urls = re.findall(r'https?://(?:[a-zA-Z0-9-]+\.)*([a-zA-Z0-9-]+)\.[a-z]{2,}', raw, re.IGNORECASE)
            known_networks = {"instagram", "stayz", "yell", "etsy", "lendingtree", "vrbo", "airbnb", "tripadvisor", "facebook", "linkedin", "twitter"}
            for domain in urls:
                domain_lower = domain.lower()
                for kn in known_networks:
                    if kn in domain_lower:
                        derived = kn
                        break
                if derived:
                    break

        if not derived:
            # Fallback 4: chercher un nom de Job/Repository/Listener dans le stack trace
            # Itère tous les matchs pour sauter les noms génériques (redisjob, store...)
            for job_match in re.finditer(
                r'/([A-Za-z0-9]+?)(?:Job|Repository|Listener|Handler|Worker)\.php',
                raw, re.IGNORECASE
            ):
                candidate = job_match.group(1)
                if candidate.lower() not in GENERIC_FILES and len(candidate) > 2:
                    derived = candidate   # garde la casse originale CamelCase
                    break

        if not derived:
            # Fallback 5: si aucun site web, mais signature d'infra interne Redis/MySQL
            raw_lower = raw.lower()
            if "redis" in raw_lower:
                derived = "Redis"
            elif any(x in raw_lower for x in ("sqlstate", "pdoexception", "queryexception", "mysql", "database")):
                derived = "MySQL"

        if derived:
            # Préserver la casse CamelCase originale (pas de .title() qui casse la casse)
            llm_result["network"] = derived[0].upper() + derived[1:]
        else:
            llm_result["network"] = ""

    # Synchroniser service d'après le network si le service est vide
    if not llm_result.get("service"):
        net_lower = llm_result.get("network", "").lower()
        if "redis" in net_lower:
            llm_result["service"] = "Redis"
        elif "mysql" in net_lower or "database" in net_lower:
            llm_result["service"] = "MySQL"

    # FIX 2 : http_code vide → afficher "0"
    if not llm_result.get("http_code"):
        llm_result["http_code"] = "0"

    # FIX 2b : exception_code — extract from raw alert "Code\n23000" or "Code0"
    if not llm_result.get("exception_code") or str(llm_result.get("exception_code", "")).strip() in ("", "null", "None"):
        code_match = re.search(r'(?:^|\n)\s*Code\s*[:\n]?\s*(\d+)', raw)
        llm_result["exception_code"] = code_match.group(1) if code_match else "0"

    # FIX 3 : exception vide → extraire du texte brut, sinon "Error" par défaut
    if not llm_result.get("exception"):
        # Try to extract from raw alert: "Exception\nSomethingException" or "Exception: Something"
        exc_match = re.search(r'(?:^|\n)\s*Exception[:\s]*\n?\s*(\w+(?:Exception|Error)\w*)', raw, re.IGNORECASE)
        if exc_match:
            llm_result["exception"] = exc_match.group(1)
        else:
            llm_result["exception"] = "Error"

    # Ensure network name is at start of message (NO colon after network name)
    network = llm_result.get("network", "")
    msg = llm_result.get("message", "")
    if network and msg:
        # Strip "Network:" or "Network :" → "Network" if LLM added a colon
        if msg.lower().startswith(network.lower() + ":"):
            msg = network + " " + msg[len(network)+1:].lstrip()
        elif msg.lower().startswith(network.lower() + " :"):
            msg = network + " " + msg[len(network)+2:].lstrip()
        elif not msg.lower().startswith(network.lower()):
            msg = f"{network} {msg}"

    # Strip exception name from message (it's already in the "exception" field)
    exc = llm_result.get("exception", "")
    if exc and exc in msg:
        msg = msg.replace(exc, "").strip()
        # Clean up leftover separators: trailing/leading commas, double commas
        msg = re.sub(r',\s*,', ',', msg)
        msg = re.sub(r',\s*$', '', msg)
        msg = re.sub(r'\s+', ' ', msg).strip()

    # Post-processing: Correct common LLM paraphrasing hallucinations
    if "unable to fetch" in raw.lower() and "failed to fetch data" in msg.lower():
        msg = re.sub(r'\bfailed to fetch data\b', 'unable to fetch data', msg, flags=re.IGNORECASE)

    # Clean double spaces/commas and trailing punctuation
    msg = re.sub(r',\s*,', ',', msg)
    msg = re.sub(r'\s*,\s*$', '', msg)
    msg = re.sub(r'\s+', ' ', msg).strip()

    # Remove comma before HTTP and colon after HTTP code (e.g. "..., HTTP 403: Forbidden" -> "... HTTP 403 Forbidden")
    msg = re.sub(r',\s*HTTP\b', r' HTTP', msg, flags=re.IGNORECASE)
    msg = re.sub(r'\bHTTP\s+(\d{3,4})\s*:\s*', r'HTTP \1 ', msg, flags=re.IGNORECASE)
    msg = re.sub(r'\s+', ' ', msg).strip()

    llm_result["message"] = msg

    # Fix layer from file path
    file_path = llm_result.get("file", "")
    if file_path:
        for layer in ("ReviewNetworks", "APIClients", "Jobs", "Controllers", "Crawlers", "Connectors"):
            if layer in file_path:
                llm_result["layer"] = layer
                break
    else:
        llm_result["layer"] = "Unknown"

    defaults = {
        "network": "", "exception": "Error", "http_code": "0", "exception_code": "0",
        "file": "", "line": "", "server_time": None, "severity": "major",
        "service": None, "layer": "Unknown", "message": "", "raw_message": "",
    }
    return {k: llm_result.get(k, defaults[k]) for k in OUTPUT_KEYS}


def process_batch(alerts: list) -> list:
    return [process_alert(a) for a in alerts]


DEMO_ALERTS = [

r"""
BbbAPI.php [82]
Unable to fetch data from Better Business Bureau: Proxy Authentication Required
Message: Unable to fetch data from Better Business Bureau: Proxy Authentication Required
File: /api/app/Http/Classes/APIClients/BbbAPI.php
Line: 82
Exception: ThirdPartyAPIException
Code: 0
Time on server: 2024-07-14 21:06:45
"""

]


def main():
    if len(sys.argv) > 1:
        alert_file = sys.argv[1]
        if not os.path.exists(alert_file):
            print(f"File not found: {alert_file}")
            sys.exit(1)
        raw = open(alert_file, encoding="utf-8").read().strip()
        if not raw:
            print("Empty file.")
            sys.exit(1)

        # Support two separator styles:
        # 1. Legacy: explicit "---" line separator  → \n---\n
        # 2. Default: one or more blank lines between alerts → \n\n+
        if "\n---\n" in raw:
            parts = re.split(r"\n---\n", raw)
        else:
            # Split on one or more blank lines (lines that are empty or whitespace only)
            parts = re.split(r"\n[ \t]*\n", raw)

        alerts = [a.strip() for a in parts if a.strip()]
        print(f"Found {len(alerts)} alert(s) in file.\n")
    else:
        print("No file provided — running demo alerts.\n")
        alerts = DEMO_ALERTS

    for i, alert in enumerate(alerts, 1):
        print(f"\n{'='*60}\nALERT #{i} INPUT\n{'='*60}")
        print(alert.strip())
        print(f"\n{'='*60}\nOUTPUT JSON\n{'='*60}")
        result = process_alert(alert)
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

