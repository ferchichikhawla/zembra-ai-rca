"""
signal_analyzer.py
──────────────────
Extract primary alert signals and enforce evidence hierarchy for RCA.

Evidence tiers (strongest → weakest):
  TIER 1 — Alert body: exception, message, HTTP code, response HTML signatures
  TIER 2 — Classifier extracted_signals (keywords, http_codes, file path layer)
  TIER 3 — Web search evidence (community docs — supporting only)
  TIER 4 — Case memory (validated history — reference only, never overrides TIER 1)

Block levels (Anti-Bot):
  1 — Simple HTTP (403/429) — technical fix possible
  2 — WAF / JS challenge (Cloudflare, AWS WAF, DataDome…) — no direct fix
  3 — TLS / browser fingerprinting — no direct fix
  4 — IP reputation / ASN ban — no direct fix
  5 — Account ban / legal block — no direct fix
"""
from __future__ import annotations

import re
from typing import Any

# ── Constants ──────────────────────────────────────────────────────────────────

ZEMBRA_INFRA_TARGETS = frozenset({
    "redis", "laravel queue", "mysql", "horizon", "proxy pool",
})

WAF_SIGNATURE_PATTERNS: list[tuple[str, str, str]] = [
    (r"awswaf|aws\s*waf",           "awswaf",       "AWS WAF bot challenge interstitial"),
    (r"challenge\.js",              "challenge.js", "JavaScript bot-challenge page"),
    (r"cloudflare",                 "cloudflare",   "Cloudflare bot protection"),
    (r"turnstile",                  "turnstile",    "Cloudflare Turnstile CAPTCHA"),
    (r"cf-ray",                     "cf-ray",       "Cloudflare request fingerprint"),
    (r"datadome\.co",               "datadome",     "DataDome bot protection"),
    (r"px\.js|perimeterx",          "perimeterx",   "PerimeterX bot protection"),
    (r"incapsula|imperva",          "imperva",      "Imperva / Incapsula WAF"),
    (r"interstitial",               "interstitial", "Anti-bot interstitial page"),
    (r"verifying your connection",  "interstitial", "Connection-verification interstitial"),
    (r"just a moment",              "cf-challenge", "Cloudflare JS challenge page"),
    (r"recaptcha|hcaptcha",         "captcha",      "CAPTCHA challenge page"),
]

# Block level signatures — scanned on full raw_alert (no truncation)
# Higher level = harder to bypass
BLOCK_LEVEL_SIGNATURES: list[tuple[str, int]] = [
    # Level 5 — legal / permanent account ban
    (r"dmca|legal\s+notice|account.{0,15}terminat|permanently.{0,15}ban", 5),
    # Level 4 — IP / ASN reputation ban
    (r"ip.{0,10}ban|asn.{0,10}block|autonomous\s+system|ip\s+reputation", 4),
    # Level 3 — TLS / browser fingerprinting
    (r"ja3|tls.{0,10}fingerprint|sensor_data|akamai.{0,5}bm.{0,5}telemetry", 3),
    # Level 2 — WAF / JS challenge (most common)
    (r"just a moment",                   2),
    (r"challenges\.cloudflare\.com",     2),
    (r"challenge\.js",                   2),
    (r"awswaf|aws\s*waf",                2),
    (r"turnstile",                       2),
    (r"cf-ray",                          2),
    (r"datadome\.co",                    2),
    (r"px\.js|perimeterx",              2),
    (r"incapsula|imperva",              2),
    (r"verifying your connection",       2),
    (r"recaptcha|hcaptcha",             2),
    # Level 1 — simple HTTP rate limit / firewall (only if nothing higher matched)
    (r"\b(403|429|418)\b",              1),
]

BLOCK_LEVEL_META: dict[int, tuple[str, bool]] = {
    # level: (label, has_technical_fix)
    1: ("Simple HTTP block (rate limit / firewall rule)",         True),
    2: ("WAF / JS challenge (Cloudflare, AWS WAF, DataDome…)",   False),
    3: ("TLS / browser fingerprinting",                          False),
    4: ("IP reputation / ASN ban",                               False),
    5: ("Account ban / legal block",                             False),
}

MITIGATION_PATTERNS = re.compile(
    r"user-?agent|rotate.*ip|retry mechanism|bypass|proxy rotation|"
    r"change.*header|flush.*cache",
    re.IGNORECASE,
)

FORBIDDEN_REMEDIATION = re.compile(
    r"googlebot|bot\.html|spoof|impersonat|bypass.*(?:waf|captcha|cloudflare|challenge)|"
    r"execute.*challenge\.js|contourn",
    re.IGNORECASE,
)

FORBIDDEN_DANGEROUS = re.compile(
    r"rm\s+-rf|delete.*\blog\b|truncate.*\blog\b|drop\s+table",
    re.IGNORECASE,
)

FORBIDDEN_EXTERNAL_CHECK_PATTERNS = [
    r"inspect.*\b{target}\b",
    r"\b{target}\b.*\blogs?\b",
    r"\b{target}\b.*\bapi\b",
    r"\bapi\s+logs?\b.*\b{target}\b",
]


# ── Block level detection ──────────────────────────────────────────────────────

def detect_block_level(raw_alert: str) -> dict[str, Any]:
    """
    Scan the FULL raw_alert for block level signatures.
    Returns the highest level detected with metadata.
    No truncation — must read the entire alert including HTML body.
    """
    raw_lower = raw_alert.lower()
    max_level = 0

    for pattern, level in BLOCK_LEVEL_SIGNATURES:
        if level <= max_level:
            continue  # skip lower levels once we have a higher one
        if re.search(pattern, raw_lower, re.IGNORECASE):
            max_level = level

    if max_level == 0:
        return {
            "level":             0,
            "label":             "Unknown",
            "has_technical_fix": False,
            "decision_required": False,
        }

    label, has_fix = BLOCK_LEVEL_META[max_level]
    return {
        "level":             max_level,
        "label":             label,
        "has_technical_fix": has_fix,
        "decision_required": not has_fix,
    }


def build_decision_required(
    signals: dict[str, Any],
    alert_data: dict[str, Any],
    block_info: dict[str, Any],
) -> dict[str, Any]:
    """
    Build decision_required block for Anti-Bot cases with no technical fix.
    This replaces practical_actions / dangerous_actions in the RCA report
    when the block cannot be resolved by a Zembra code change.
    """
    target   = signals.get("service_target", "external site")
    waf_keys = ", ".join(s["key"] for s in signals.get("waf_signatures", [])) or "WAF/challenge"
    level    = block_info.get("level", 2)
    label    = block_info.get("label", "WAF block")

    options = [
        f"Contact {target} to request authorized API access or data export agreement",
        f"Suspend automated scraping of {target} to avoid permanent IP ban",
        f"Investigate whether {target} offers an official API (OAuth / API key)",
    ]
    if level == 2:
        options.append(
            "If scraping is explicitly authorized by ToS: use headless browser "
            "(Playwright + stealth) with realistic headers, cookies, and throttling"
        )
    if level >= 3:
        options.append(
            "TLS fingerprinting detected — standard HTTP clients (Guzzle, cURL) are "
            "identifiable; curl-cffi with TLS impersonation required if authorized"
        )
    if level >= 4:
        options.append(
            f"IP/ASN may be permanently flagged by {target} — "
            "clean residential IP pool required before any retry"
        )

    return {
        "type":          "BUSINESS",
        "level":         level,
        "label":         label,
        "reason":        (
            f"{label} confirmed in alert body ({waf_keys}). "
            f"No Zembra code change can bypass this — "
            f"the block is enforced server-side by {target}."
        ),
        "options":       options,
        "no_direct_fix": True,
    }


# ── Core signal extraction ─────────────────────────────────────────────────────

def is_external_scraping_target(service_target: str) -> bool:
    st = (service_target or "").lower().replace(" scraper", "").replace(" api", "").strip()
    return bool(st) and st not in ZEMBRA_INFRA_TARGETS


def detect_layer_from_file(file_path: str) -> str:
    fp = file_path or ""
    if "APIClients" in fp:
        return "APIClients (HTTP transport — outbound request to external site)"
    if "ReviewNetworks" in fp:
        return "ReviewNetworks (parser — processes scraped payload)"
    return "Unknown layer"


def extract_primary_signals(alert_data: dict[str, Any], raw_alert: str = "") -> dict[str, Any]:
    """Build TIER 1 + TIER 2 signal bundle used for cause ranking and validation."""
    extracted = alert_data.get("extracted_signals") or {}
    combined  = f"{raw_alert}\n{alert_data.get('message', '')}\n{alert_data.get('reasoning', '')}".lower()

    waf_signatures: list[dict[str, str]] = []
    for pattern, key, label in WAF_SIGNATURE_PATTERNS:
        if re.search(pattern, combined, re.IGNORECASE):
            waf_signatures.append({"key": key, "label": label})

    http_codes = list(extracted.get("http_codes") or [])
    if not http_codes:
        pattern = r"\b(10[0-3]|20[0-8]|226|30[0-8]|40[0-9]|41[0-8]|42[1-6]|428|429|431|451|50[0-9]|51[0-1])\b"
        for code in re.findall(pattern, combined):
            if code not in http_codes:
                http_codes.append(code)

    keywords = [
        str(k).lower() for k in (extracted.get("keywords") or [])
        if isinstance(k, str) and k.strip()
    ]

    file_path       = alert_data.get("file") or ""
    layer           = detect_layer_from_file(file_path)
    external_target = is_external_scraping_target(alert_data.get("service_target", ""))

    # Block level detection — full alert, no truncation
    block_info = detect_block_level(raw_alert) if raw_alert else {"level": 0, "decision_required": False}

    direct_causes: list[str] = []
    if waf_signatures:
        direct_causes.append(waf_signatures[0]["label"])
    if "403" in [str(c) for c in http_codes] and waf_signatures:
        direct_causes.append("HTTP 403 with WAF challenge page — anti-bot block on outbound scrape")
    elif "403" in [str(c) for c in http_codes]:
        direct_causes.append("HTTP 403 Forbidden on outbound HTTP request to external target")

    return {
        "exception":        alert_data.get("exception", ""),
        "message":          alert_data.get("message", ""),
        "service_target":   alert_data.get("service_target", ""),
        "file":             file_path,
        "layer":            layer,
        "external_target":  external_target,
        "keywords":         keywords,
        "http_codes":       [str(c) for c in http_codes],
        "waf_signatures":   waf_signatures,
        "direct_causes":    direct_causes,
        "classifier":       alert_data.get("classifier", ""),
        "block_info":       block_info,
    }


# ── Block builders ─────────────────────────────────────────────────────────────

def build_primary_signals_block(signals: dict[str, Any]) -> str:
    block_info = signals.get("block_info", {})
    lines = [
        "=== TIER 1 — PRIMARY ALERT SIGNALS (HIGHEST AUTHORITY) ===",
        f"Exception      : {signals.get('exception')}",
        f"Message        : {signals.get('message')}",
        f"HTTP codes     : {', '.join(signals.get('http_codes', [])) or '(none)'}",
        f"Failing layer  : {signals.get('layer')}",
        f"Service target : {signals.get('service_target')}",
        f"External site  : {'YES — scraped web target, NOT Zembra-owned API' if signals.get('external_target') else 'NO — Zembra infrastructure'}",
    ]
    if block_info.get("level", 0) > 0:
        fix_note = "technical fix possible" if block_info.get("has_technical_fix") else "NO direct fix — business decision required"
        lines.append(f"Block level    : {block_info['level']} — {block_info['label']} ({fix_note})")
    if signals.get("waf_signatures"):
        lines.append("Response signatures detected in alert body:")
        for sig in signals["waf_signatures"]:
            lines.append(f"  • [{sig['key']}] → {sig['label']}")
    if signals.get("direct_causes"):
        lines.append("Strongest direct cause hints (rank these FIRST):")
        for cause in signals["direct_causes"]:
            lines.append(f"  ► {cause}")
    if signals.get("keywords"):
        lines.append(f"Classifier keywords : {', '.join(signals['keywords'])}")
    if block_info.get("decision_required"):
        lines.append(
            "⚠ NO_DIRECT_FIX: Block level ≥ 2 — no Zembra code change resolves this. "
            "practical_actions must be DIAGNOSTIC only. decision_required block is mandatory."
        )
    else:
        lines.append(
            "RULE: TIER 1 signals outrank all web/case-memory evidence. "
            "Rank 1 cause MUST align with a direct cause hint or explicit alert signature."
        )
    return "\n".join(lines)


def build_zembra_scraping_baseline(signals: dict[str, Any]) -> str:
    classifier = signals.get("classifier", "Unknown")
    layer      = signals.get("layer", "unknown layer")
    target     = signals.get("service_target", "unknown")
    return (
        "ZEMBRA CONTEXT: Zembra is a B2B review scraping platform. "
        "Pipeline: API → ReviewJob → Redis Queue → Horizon Workers → "
        "APIClients (HTTP fetch) → ReviewNetworks (parse) → MySQL → Webhook. "
        f"This incident: category={classifier}, layer={layer}, target={target}."
    )


def build_category_scraping_context(signals: dict[str, Any]) -> str:
    classifier = signals.get("classifier", "")
    target     = signals.get("service_target", "external target")
    layer      = signals.get("layer", "")
    block_info = signals.get("block_info", {})

    if classifier == "Anti-Bot Block":
        fix_note = (
            "No Zembra code fix available — block is server-side."
            if block_info.get("decision_required")
            else "Investigate headers and request fingerprint."
        )
        return (
            f"Anti-Bot Block: APIClients HTTP request to {target} was blocked "
            f"({block_info.get('label', 'WAF/challenge')}). {fix_note}"
        )

    contexts = {
        "Parser Error": (
            f"Parser Error: ReviewNetworks failed to map scraped payload from {target} into MySQL. "
            f"Fix belongs in ReviewNetworks parser."
        ),
        "Infra Failure": (
            f"Infra Failure: Redis, Laravel Queue, Horizon, or MySQL failed while processing "
            f"scrape jobs for {target}."
        ),
        "Crawl Timeout": (
            f"Crawl Timeout: HTTP client or proxy timed out fetching {target}. "
            f"Failure in APIClients transport layer or proxy pool."
        ),
        "Token Failure": (
            f"Token Failure: authentication to {target} API failed (expired OAuth, invalid API key)."
        ),
        "Target Error": (
            f"Target Error: {target} changed, removed the page, or returned unexpected payload."
        ),
    }
    return contexts.get(classifier, f"Scraping incident on {target} at layer {layer}.")


def build_scraping_context_block(
    signals: dict[str, Any],
    alert_data: dict[str, Any] | None = None,
    raw_alert: str = "",
) -> str:
    if not is_403_scraping_case(signals, alert_data, raw_alert):
        return ""

    lines = [
        "=== ZEMBRA SCRAPING CONTEXT (HTTP 403 / ANTI-BOT) ===",
        build_zembra_scraping_baseline(signals),
        "",
        "Category context:",
        build_category_scraping_context(signals),
    ]

    block_info = signals.get("block_info", {})
    if block_info.get("decision_required"):
        lines.extend([
            "",
            "⚠ NO TECHNICAL FIX AVAILABLE:",
            f"  Block type: {block_info.get('label')}",
            "  This block is enforced server-side by the target site.",
            "  Zembra engineers cannot resolve this with a code change.",
            "  Required: business decision (API contract, suspend scraping).",
        ])

    if signals.get("external_target"):
        target = signals.get("service_target", "external site")
        lines.extend([
            "",
            f"External target rules ({target}):",
            "  - NO access to target internal logs/admin.",
            "  - Investigation: Zembra worker logs, saved HTTP response body, curl from worker.",
            "  - Step 1 = DIAGNOSTIC only (no IP rotation or UA change before confirmation).",
        ])

    return "\n".join(lines)


# ── Cause scoring ──────────────────────────────────────────────────────────────

def score_cause_alignment(cause_text: str, signals: dict[str, Any]) -> float:
    cause_l = (cause_text or "").lower()
    score   = 0.0

    for sig in signals.get("waf_signatures", []):
        key         = sig["key"].lower()
        label_words = sig["label"].lower().split()
        if key in cause_l:
            score += 15.0
        if any(w in cause_l for w in label_words if len(w) > 4):
            score += 8.0

    if signals.get("waf_signatures") and re.search(
        r"\b(waf|bot protection|anti-bot|challenge|interstitial)\b", cause_l
    ):
        score += 14.0

    for code in signals.get("http_codes", []):
        if code in cause_l or f"http {code}" in cause_l:
            score += 5.0

    for kw in signals.get("keywords", []):
        if kw in cause_l:
            score += 4.0

    for direct in signals.get("direct_causes", []):
        hits = sum(1 for w in direct.lower().split() if len(w) > 4 and w in cause_l)
        score += hits * 3.0

    if signals.get("waf_signatures") and re.search(
        r"\b(ip[- ]based|firewall restriction|geo.?block)\b", cause_l
    ):
        score -= 12.0

    if re.search(r"\btls\b|\bssl\b", cause_l) and not re.search(
        r"\btls\b|\bssl\b|certificate|handshake",
        f"{signals.get('message', '')} {signals.get('exception', '')}".lower(),
    ):
        score -= 10.0

    return score


def reorder_causes_by_signals(causes: list[dict], signals: dict[str, Any]) -> list[dict]:
    if not causes:
        return causes
    scored = sorted(
        [(score_cause_alignment(str(item.get("cause", "")), signals), item) for item in causes],
        key=lambda x: x[0],
        reverse=True,
    )
    reordered = []
    for rank, (align_score, item) in enumerate(scored, 1):
        updated = dict(item)
        updated["rank"]   = rank
        updated["likely"] = rank == 1
        if align_score >= 12:
            updated["evidence_tier"] = "TIER_1_ALERT"
            updated["confidence"]    = "high"
        elif align_score >= 5:
            updated["evidence_tier"] = "TIER_2_CLASSIFIER"
            updated["confidence"]    = "medium"
        else:
            updated["evidence_tier"] = "TIER_3_INFERRED"
            updated["confidence"]    = "low"
        reordered.append(updated)
    return reordered


# ── Filters ────────────────────────────────────────────────────────────────────

def is_forbidden_external_check(check_text: str, service_target: str) -> bool:
    if not is_external_scraping_target(service_target):
        return False
    target  = re.escape((service_target or "").lower().replace(" scraper", "").replace(" api", "").strip())
    check_l = (check_text or "").lower()
    for pattern in FORBIDDEN_EXTERNAL_CHECK_PATTERNS:
        if re.search(pattern.format(target=target), check_l, re.IGNORECASE):
            return True
    return False


def is_premature_mitigation(action: dict[str, Any]) -> bool:
    step = str(action.get("step", "")).lower()
    text = f"{action.get('command', '')} {action.get('explanation', '')}"
    is_step_one = "immediate" in step or re.search(r"\b1\b", step) or step.strip().startswith("1")
    if not is_step_one:
        return False
    if re.search(r"\b(curl|grep|tail|log|inspect|tinker|redis-cli|mysql)\b", text, re.I):
        return False
    return bool(MITIGATION_PATTERNS.search(text))


def filter_alternative_hypotheses(
    hypotheses: list[dict],
    signals: dict[str, Any],
    grounded_text: str,
) -> list[dict]:
    grounded_l  = grounded_text.lower()
    waf_keys    = {s["key"].lower() for s in signals.get("waf_signatures", [])}
    filtered    = []

    for hyp in hypotheses:
        cause = str(hyp.get("cause", "")).lower()

        # Drop TLS/SSL if not in alert
        if re.search(r"\btls\b|\bssl\b", cause):
            if not re.search(r"\btls\b|\bssl\b|certificate", grounded_l):
                continue

        # Drop generic IP block when WAF confirmed (it's the same thing, just less precise)
        if waf_keys and re.search(r"\bip[- ]based\b", cause):
            continue

        # Drop WAF challenge as "alternative" when WAF signatures ARE in the alert
        # (it's not an alternative — it's confirmed)
        if waf_keys and re.search(r"waf|challenge.page|interstitial|cloudflare", cause):
            continue

        filtered.append(hyp)
    return filtered


def filter_investigation_checks(checks: list[dict], service_target: str) -> list[dict]:
    if not is_external_scraping_target(service_target):
        return checks
    return [
        chk for chk in checks
        if not is_forbidden_external_check(chk.get("check", ""), service_target)
    ]


def filter_practical_actions(actions: list[dict]) -> list[dict]:
    filtered = []
    for act in actions:
        if is_premature_mitigation(act):
            continue
        text = f"{act.get('command', '')} {act.get('explanation', '')}"
        if FORBIDDEN_REMEDIATION.search(text):
            continue

        # Strip alert raw text accidentally injected into code_snippet
        snippet = act.get("code_snippet", "") or ""
        if snippet and re.search(
            r"(Exception:|File:|Line:|Time on server:|Message:.*Token expired)",
            snippet, re.IGNORECASE
        ):
            act = {**act, "code_snippet": "", "snippet_language": ""}

        # Strip config key=value lines from narrative (they belong in code_snippet)
        narrative = act.get("narrative", "") or ""
        if narrative and re.search(r"^[A-Z_]{3,}=\S+", narrative, re.MULTILINE):
            cleaned_narrative = "\n".join(
                line for line in narrative.splitlines()
                if not re.match(r"^[A-Z_]{3,}=", line.strip())
            ).strip()
            act = {**act, "narrative": cleaned_narrative}

        # Reject steps that have no command AND no narrative (empty step)
        cmd = (act.get("command") or "").strip()
        narrative = (act.get("narrative") or act.get("explanation") or "").strip()
        if not cmd and not narrative:
            continue

        filtered.append(act)
    return filtered


def filter_dangerous_actions(dangerous: list[dict]) -> list[dict]:
    return [
        d for d in dangerous
        if not FORBIDDEN_DANGEROUS.search(f"{d.get('command', '')} {d.get('risk', '')}")
    ]


# ── Case detection helpers ─────────────────────────────────────────────────────

def is_403_scraping_case(
    signals: dict[str, Any],
    alert_data: dict[str, Any] | None = None,
    raw_alert: str = "",
) -> bool:
    if "403" in [str(c) for c in signals.get("http_codes", [])]:
        return True
    parts   = [signals.get("message", ""), signals.get("exception", "")]
    if alert_data:
        parts.extend([alert_data.get("message", ""), alert_data.get("exception", "")])
    if raw_alert:
        parts.append(raw_alert)
    combined = " ".join(str(p) for p in parts if p)
    return bool(re.search(r"\b403\b|\[403\]|forbidden", combined, re.IGNORECASE))


def is_scraping_anti_bot_case(
    signals: dict[str, Any],
    alert_data: dict[str, Any] | None = None,
    raw_alert: str = "",
) -> bool:
    if not is_403_scraping_case(signals, alert_data, raw_alert):
        return False
    return (
        signals.get("external_target") is True
        and signals.get("classifier") == "Anti-Bot Block"
    )


# ── Scraping analysis template ─────────────────────────────────────────────────

def _waf_label_list(signals: dict[str, Any]) -> str:
    labels = [s["label"] for s in signals.get("waf_signatures", [])]
    return labels[0] if labels else "WAF / bot-mitigation"


def build_scraping_analysis_template(
    signals: dict[str, Any],
    alert_data: dict[str, Any],
) -> dict[str, Any]:
    target      = signals.get("service_target", "external site")
    file_path   = signals.get("file") or alert_data.get("file") or "APIClients/*.php"
    layer       = signals.get("layer", "APIClients")
    waf_label   = _waf_label_list(signals)
    http_code   = signals.get("http_codes", ["403"])[0] if signals.get("http_codes") else "403"
    sig_keys    = ", ".join(s["key"] for s in signals.get("waf_signatures", [])) or "challenge page"
    block_info  = signals.get("block_info", {})
    client_class = file_path.split("/")[-1].replace(".php", "") if file_path else f"{target}API"

    root_cause_scraping_context = (
        f"Traffic from the Zembra worker is detected as automated by {waf_label}. "
        f"{target} protects its public content against scraping — "
        f"HTTP {http_code} returned with {sig_keys} signatures in the response body. "
        f"Failure in {layer} at {file_path}. "
        + (
            "No Zembra code fix can bypass this block — it is enforced server-side by the target."
            if block_info.get("decision_required")
            else "Verify whether the code targets the official API or the public HTML page."
        )
    )

    # recommended_solutions always from template — never overridden by LLM
    recommended_solutions = [
        {
            "category": "Prefer official API",
            "detail": f"If {target} offers an official API, use it with OAuth or API key. This is the robust, ToS-compliant path.",
        },
        {
            "category": "Respect Terms of Service",
            "detail": f"Review {target} ToS — scraping protected pages may violate usage conditions.",
        },
        {
            "category": "Do NOT bypass WAF/CAPTCHA",
            "detail": "Do not execute challenge.js server-side or bypass CAPTCHA. Fragile, likely violates ToS, causes permanent bans.",
        },
        {
            "category": "Contractual / authorized access",
            "detail": f"Contact {target} to request authorized data access or a data export agreement.",
        },
        {
            "category": "If scraping is explicitly authorized",
            "detail": (
                "Use headless browser (Playwright/Puppeteer) with JS execution, realistic headers, "
                "cookie/session management, request throttling, and reputable IP pools — "
                "only with explicit written authorization from the target."
            ),
        },
    ]

    diagnostic_logging = [
        f"On HTTP {http_code}: log URL, request headers, status code, and first 1–2 KB of response body.",
        f"Look for {sig_keys} signatures in the response body to confirm block type.",
        "Log source IP and timestamp — useful if contacting the target for authorized access.",
        "Never log secrets (Authorization tokens, API keys) — redact before storage.",
    ]

    priority_next_steps = [
        {
            "priority": 1,
            "action":  f"Inspect response body saved by the worker — confirm {sig_keys} interstitial.",
            "command": f"grep -A20 'UnexpectedResponseCodeException\\|403' storage/logs/laravel.log | tail -30",
        },
        {
            "priority": 2,
            "action":  f"Verify URL in {file_path} — is it api.{target.lower()}.com/... or a public HTML page?",
            "command": f"grep -n 'http\\|base_uri\\|baseUri\\|endpoint' {file_path}",
        },
        {
            "priority": 3,
            "action":  f"Reproduce from worker: capture full response headers + body preview.",
            "command": f"curl -i -sS -A 'ZembraScraper/1.0' 'https://www.{target.lower()}.com/' | head -c 3000",
        },
        {
            "priority": 4,
            "action":  f"If {sig_keys} confirmed in body — stop retries and escalate to business decision.",
            "command": f"php artisan queue:failed | grep {target.lower()}",
        },
    ]

    advice_and_alternatives = [
        f"If data is public but not API-accessible, request authorization from {target} (data export agreement).",
        "Avoid third-party WAF/CAPTCHA bypass services — high legal and operational risk.",
        f"Share (redacted) with {target} support: URL called, headers sent, first 500 chars of {http_code} body.",
        f"Inspect {client_class} URL construction — confirm API endpoint vs HTML page.",
    ]

    code_example = {
        "language":    "php",
        "description": f"Log 403 body preview from {target} without executing returned JS challenge.",
        "snippet": (
            "try {\n"
            "    $resp = $client->request('GET', $url, [\n"
            "        'headers'     => [\n"
            "            'Authorization' => 'Bearer ' . $accessToken,\n"
            "            'Accept'        => 'application/json',\n"
            "        ],\n"
            "        'http_errors' => false,\n"
            "    ]);\n"
            "    if ($resp->getStatusCode() === 403) {\n"
            "        $preview = substr((string) $resp->getBody(), 0, 2000);\n"
            "        Log::warning('403 body preview', [\n"
            "            'url'     => $url,\n"
            "            'preview' => $preview,\n"
            "        ]);\n"
            "        // Do NOT execute any JS returned in the body\n"
            "        throw new UnexpectedResponseCodeException(403);\n"
            "    }\n"
            "} catch (RequestException $e) { throw $e; }"
        ),
    }

    return {
        "root_cause_scraping_context": root_cause_scraping_context,
        "recommended_solutions":       recommended_solutions,  # always from template
        "diagnostic_logging":          diagnostic_logging,
        "priority_next_steps":         priority_next_steps,
        "advice_and_alternatives":     advice_and_alternatives,
        "code_example":                code_example,
        "decision_required":           build_decision_required(signals, alert_data, block_info)
                                       if block_info.get("decision_required") else None,
    }


# ── Enrichment entry points ────────────────────────────────────────────────────

def enrich_universal_scraping_context(
    data: dict[str, Any],
    signals: dict[str, Any],
    alert_data: dict[str, Any],
) -> dict[str, Any]:
    raw_alert = alert_data.get("raw_alert", "")
    if not is_403_scraping_case(signals, alert_data, raw_alert):
        return data

    baseline = build_zembra_scraping_baseline(signals)
    category = build_category_scraping_context(signals)

    data["scraping_context"] = {
        "platform":          "Zembra B2B review scraping",
        "incident_category": signals.get("classifier", ""),
        "failing_layer":     signals.get("layer", ""),
        "service_target":    signals.get("service_target", ""),
        "is_external_target": signals.get("external_target", False),
        "baseline_narrative": baseline,
        "category_narrative": category,
        "block_level":        signals.get("block_info", {}).get("level", 0),
        "no_direct_fix":      signals.get("block_info", {}).get("decision_required", False),
    }

    rcl = data.setdefault("root_cause_likely", {})
    if not rcl.get("scraping_context") or len(str(rcl["scraping_context"])) < 80:
        rcl["scraping_context"] = f"{baseline} {category}".strip()

    return data


def enrich_scraping_analysis(
    data: dict[str, Any],
    signals: dict[str, Any],
    alert_data: dict[str, Any],
) -> dict[str, Any]:
    raw_alert = alert_data.get("raw_alert", "")

    if not is_403_scraping_case(signals, alert_data, raw_alert):
        data.pop("scraping_context",  None)
        data.pop("scraping_analysis", None)
        rcl = data.get("root_cause_likely")
        if isinstance(rcl, dict):
            rcl.pop("scraping_context", None)
        return data

    data = enrich_universal_scraping_context(data, signals, alert_data)

    if not is_scraping_anti_bot_case(signals, alert_data, raw_alert):
        return data

    template = build_scraping_analysis_template(signals, alert_data)
    existing = data.get("scraping_analysis")
    if not isinstance(existing, dict):
        existing = {}

    # Merge — but recommended_solutions always comes from template
    merged = dict(template)
    for key, val in existing.items():
        if key == "recommended_solutions":
            continue  # template always wins
        if key == "decision_required":
            continue  # set by template only
        if val and (not isinstance(val, str) or len(val.strip()) > 20):
            merged[key] = val

    data["scraping_analysis"] = merged

    # Attach decision_required at report top level if no direct fix
    if merged.get("decision_required"):
        data["decision_required"] = merged["decision_required"]
        # Clear dangerous_actions — not applicable when no fix exists
        data["dangerous_actions"] = []

    # Sync root cause
    rcl = data.setdefault("root_cause_likely", {})
    if merged.get("root_cause_scraping_context"):
        rcl["scraping_context"] = merged["root_cause_scraping_context"]
        if len(str(rcl.get("technical_analysis", ""))) < 100:
            rcl["technical_analysis"] = merged["root_cause_scraping_context"]

    # Replace weak practical_actions with priority_next_steps (diagnostic only)
    steps = merged.get("priority_next_steps", [])
    if steps:
        data["practical_actions"] = [
            {
                "step":        f"{s.get('priority', i)} – Diagnostic",
                "command":     s.get("command", ""),
                "explanation": s.get("action", ""),
            }
            for i, s in enumerate(steps, 1)
        ]

    data["practical_actions"] = filter_practical_actions(data.get("practical_actions", []))
    data["dangerous_actions"]  = filter_dangerous_actions(data.get("dangerous_actions", []))

    return data