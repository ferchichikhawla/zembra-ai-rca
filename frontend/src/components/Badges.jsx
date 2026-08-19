import React from 'react';

/** Severity Badge */
export function SeverityBadge({ severity }) {
  if (!severity) return <span className="severity-pill pill-unknown">—</span>;
  const s = severity.toLowerCase();
  const cls =
    s === 'major'    ? 'pill-major'    :
    s === 'minor'    ? 'pill-minor'    :
    s === 'reminder' ? 'pill-reminder' : 'pill-unknown';
  return <span className={`severity-pill ${cls}`}>{severity}</span>;
}

/** HTTP Code Badge */
export function HttpCodeBadge({ code }) {
  const c = Number(code);
  const cls =
    c === 0               ? 'http-null' :
    c >= 200 && c < 300   ? 'http-ok'   :
    c >= 400 && c < 500   ? 'http-4xx'  :
    c >= 500              ? 'http-5xx'  : 'http-null';
  return <span className={`http-badge-mono ${cls}`}>{c === 0 ? '—' : c}</span>;
}

/**
 * ML Classification Category Badge — 6 catégories Zembra
 * Parser Error = CODE BUG (rouge vif), les autres = SYSTEM BUG
 */
const CATEGORY_STYLES = {
  'Crawl Timeout':  { bg: 'rgba(251,146,60,0.15)',  border: '#fb923c', color: '#fb923c',  icon: '⏱' },
  'Anti-Bot Block': { bg: 'rgba(168,85,247,0.15)',  border: '#a855f7', color: '#a855f7',  icon: '🛡' },
  'Token Failure':  { bg: 'rgba(234,179,8,0.15)',   border: '#eab308', color: '#ca8a04',  icon: '🔑' },
  'Target Error':   { bg: 'rgba(59,130,246,0.15)',  border: '#3b82f6', color: '#3b82f6',  icon: '🌐' },
  'Parser Error':   { bg: 'rgba(239,68,68,0.18)',   border: '#ef4444', color: '#ef4444',  icon: '⚠' },
  'Infra Failure':  { bg: 'rgba(156,163,175,0.15)', border: '#9ca3af', color: '#9ca3af',  icon: '🔧' },
};

export function TypeErreurBadge({ label, showIcon = true }) {
  if (!label) return <span style={{ color: 'var(--text-light)', fontSize: '0.78rem' }}>—</span>;
  const style = CATEGORY_STYLES[label];
  if (!style) {
    // Fallback for unknown labels (legacy)
    return (
      <span style={{
        display: 'inline-flex', alignItems: 'center', gap: 4,
        padding: '2px 8px', borderRadius: 4, fontSize: '0.72rem', fontWeight: 600,
        background: 'rgba(100,116,139,0.12)', border: '1px solid #475569',
        color: '#94a3b8',
      }}>{label}</span>
    );
  }
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      padding: '2px 8px', borderRadius: 4, fontSize: '0.72rem', fontWeight: 700,
      background: style.bg, border: `1px solid ${style.border}`, color: style.color,
      whiteSpace: 'nowrap', letterSpacing: '0.01em',
    }}>
      {showIcon && <span style={{ fontSize: '0.7rem' }}>{style.icon}</span>}
      {label}
    </span>
  );
}

/** Description tooltip pour les 6 catégories */
export const CATEGORY_DESCRIPTIONS = {
  'Crawl Timeout':  'SYSTEM BUG — Timeout réseau ou file saturée (cURL 28, MaxAttemptsExceededException)',
  'Anti-Bot Block': 'SYSTEM BUG — Blocage par le site cible (403, 418, Cloudflare, Captcha)',
  'Token Failure':  'SYSTEM BUG — Jeton expiré ou pool épuisé (OutOfTokensException)',
  'Target Error':   'SYSTEM BUG — Erreur du site cible (502, 503, 429) · NON-BUG si 404',
  'Parser Error':   'CODE BUG ⚠ — Structure HTML/JSON changée (TypeError, Undefined array key)',
  'Infra Failure':  'SYSTEM BUG — Panne infra interne (ProxyServiceException, Redis OOM)',
};
