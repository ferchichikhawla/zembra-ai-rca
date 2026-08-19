import React, { useState, useEffect, useRef, useCallback } from 'react';
import { RefreshCw, Search, Calendar, Terminal } from 'lucide-react';
import { TypeErreurBadge, SeverityBadge } from './Badges';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

/* ─── helpers ────────────────────────────────────────────────── */

/** Colorise une ligne de console (style ANSI simplifié) */
function lineColor(line) {
  if (!line) return '#9ca3af';
  const l = line.toLowerCase();
  if (l.includes('error') || l.includes('échec') || l.includes('failed')) return '#f87171';
  if (l.includes('warning') || l.includes('[warn]')) return '#fbbf24';
  if (l.includes('[info]') || l.includes('sauvegardé') || l.includes('✓')) return '#4ade80';
  if (l.includes('===') || l.includes('───')) return '#60a5fa';
  if (l.startsWith('  $') || l.startsWith('    $')) return '#c084fc';
  if (l.includes('[pipeline]') || l.includes('[casememory]')) return '#38bdf8';
  return '#e5e7eb';
}

/* ─── Minimal inline table ───────────────────────────────────── */
function Table({ columns, rows, empty = 'No alerts found' }) {
  if (!rows || rows.length === 0)
    return (
      <div style={{ textAlign: 'center', padding: '40px 0', color: '#9ca3af', fontSize: '0.85rem' }}>
        <div style={{ fontSize: '2rem', marginBottom: 8 }}>📋</div>
        {empty}
      </div>
    );

  return (
    <div style={{ overflowX: 'auto', flex: 1 }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.82rem' }}>
        <thead>
          <tr style={{ background: '#f9fafb' }}>
            {columns.map((c) => (
              <th
                key={c.key}
                style={{
                  padding: '10px 12px', textAlign: c.align || 'left',
                  color: '#6b7280', fontWeight: 600, fontSize: '0.72rem',
                  textTransform: 'uppercase', letterSpacing: '0.05em',
                  borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap',
                }}
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr
              key={row.id || i}
              style={{ borderBottom: '1px solid #f3f4f6', background: i % 2 === 0 ? '#fff' : '#fafbfc' }}
              onMouseEnter={(e) => (e.currentTarget.style.background = '#f0f9ff')}
              onMouseLeave={(e) => (e.currentTarget.style.background = i % 2 === 0 ? '#fff' : '#fafbfc')}
            >
              {columns.map((c) => (
                <td
                  key={c.key}
                  style={{ padding: '12px', color: '#374151', textAlign: c.align || 'left', verticalAlign: 'top' }}
                >
                  {c.render ? c.render(row[c.key], row) : (row[c.key] ?? '—')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ─── Terminal output pane ───────────────────────────────────── */
function ConsolePane({ lines, running, report }) {
  const bottomRef = useRef(null);

  // Auto-scroll to bottom on new lines
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [lines]);

  const isEmpty = lines.length === 0 && !running;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Terminal body */}
      <div
        style={{
          flex: 1,
          background: '#0f172a',
          borderRadius: 8,
          padding: '14px 16px',
          overflowY: 'auto',
          fontFamily: '"Cascadia Code", "Fira Code", "Consolas", monospace',
          fontSize: '0.73rem',
          lineHeight: 1.65,
          minHeight: 0,
        }}
      >
        {isEmpty && (
          <div style={{ color: '#4b5563', textAlign: 'center', marginTop: 60 }}>
            <div>Sélectionne une alerte pour lancer l'analyse RCA</div>
          </div>
        )}

        {running && lines.length === 0 && (
          <div style={{ color: '#60a5fa', display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ animation: 'blink 1s step-end infinite' }}>▋</span>
            Démarrage de l'orchestrateur…
          </div>
        )}

        {lines.map((ln, i) => (
          <div key={i} style={{ color: lineColor(ln), whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {ln || '\u00a0'}
          </div>
        ))}

        {running && lines.length > 0 && (
          <span style={{ color: '#60a5fa', animation: 'blink 1s step-end infinite' }}>▋</span>
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  );
}

/* ─── Main Page ──────────────────────────────────────────────── */
export default function AIAssistantPage() {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);

  const [selectedAlert, setSelectedAlert] = useState(null);
  const [consoleLines, setConsoleLines] = useState([]);
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState(null);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [confirmStatus, setConfirmStatus] = useState(null); // 'success' | 'error' | null

  const esRef = useRef(null);   // EventSource reference
  const PAGE_SIZE = 25;

  /* ── Load alerts ─────────────────────────────────────────────── */
  const loadAlerts = useCallback(() => {
    setLoading(true);
    setError(null);
    const today = new Date().toISOString().split('T')[0];
    const params = new URLSearchParams({
      limit: PAGE_SIZE,
      offset: (page - 1) * PAGE_SIZE,
      date_from: today,
      date_to: today,
    });
    if (searchQuery.trim()) params.append('search', searchQuery.trim());
    if (severityFilter) params.append('severity', severityFilter);

    fetch(`${BASE_URL}/api/raw-alerts?${params}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { setAlerts(d.items || []); setTotal(d.total || 0); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [page, searchQuery, severityFilter]);

  useEffect(() => { loadAlerts(); }, [page]);

  /* ── Close any open EventSource ─────────────────────────────── */
  const closeStream = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
  }, []);

  /* ── Launch RCA stream via SSE ──────────────────────────────── */
  const launchRCA = useCallback((alert) => {
    closeStream();
    setConsoleLines([]);
    setReport(null);
    setRunning(true);

    const encodedMsg = encodeURIComponent(alert.message || '');
    const url = `${BASE_URL}/api/rca-stream?message=${encodedMsg}`;

    const es = new EventSource(url);
    esRef.current = es;

    es.onmessage = (e) => {
      try {
        const evt = JSON.parse(e.data);

        if (evt.type === 'line') {
          setConsoleLines((prev) => [...prev, evt.line]);
        } else if (evt.type === 'done') {
          setRunning(false);
          if (evt.report) setReport(evt.report);
          es.close();
          esRef.current = null;
        } else if (evt.type === 'error') {
          setConsoleLines((prev) => [...prev, `[ERROR] ${evt.line}`]);
          setRunning(false);
          es.close();
          esRef.current = null;
        }
      } catch (_) {
        /* ignore malformed event */
      }
    };

    es.onerror = () => {
      setRunning(false);
      setConsoleLines((prev) => [...prev, '[SSE] Connection closed.']);
      es.close();
      esRef.current = null;
    };
  }, [closeStream]);

  /* ── Cleanup on unmount ──────────────────────────────────────── */
  useEffect(() => () => closeStream(), [closeStream]);

  /* ── Handlers ────────────────────────────────────────────────── */
  const handleCheckbox = (row) => {
    if (selectedAlert?.id === row.id) {
      // Deselect
      closeStream();
      setSelectedAlert(null);
      setConsoleLines([]);
      setReport(null);
      setRunning(false);
    } else {
      setSelectedAlert(row);
      launchRCA(row);
    }
  };

  const handleCancel = () => {
    closeStream();
    setSelectedAlert(null);
    setConsoleLines([]);
    setReport(null);
    setRunning(false);
  };

  const handleConfirm = async () => {
    if (!report) return;
    setConfirmLoading(true);
    setConfirmStatus(null);
    try {
      const res = await fetch(`${BASE_URL}/api/rca-confirm`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ report }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      const data = await res.json();
      setConfirmStatus('success');
      // Brief pause so the user sees the success state, then reset
      setTimeout(() => {
        handleCancel();
        setConfirmStatus(null);
      }, 1800);
    } catch (e) {
      setConfirmStatus('error');
      setConsoleLines((prev) => [...prev, `[ERROR] Confirm failed: ${e.message}`]);
    } finally {
      setConfirmLoading(false);
    }
  };

  /* ── Pagination ──────────────────────────────────────────────── */
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const startIndex = (page - 1) * PAGE_SIZE + 1;
  const endIndex = Math.min(page * PAGE_SIZE, total);

  /* ─────────────────────────────────────────────────────────────── */
  return (
    <div style={{
      background: '#f9fafb', minHeight: '100vh',
      padding: '24px 28px', fontFamily: 'inherit',
      display: 'flex', flexDirection: 'column', gap: 20,
    }}>

      {/* ── Header ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 800, color: '#111827' }}>
            IA Assistant
          </h1>
          <p style={{ margin: '3px 0 0', fontSize: '0.75rem', color: '#9ca3af' }}>
            Today's alerts • Root cause analysis • Real-time console output
          </p>
        </div>
        <button
          onClick={loadAlerts}
          style={{
            display: 'flex', alignItems: 'center', gap: 6,
            padding: '7px 16px', borderRadius: 6,
            border: '1px solid #e5e7eb', background: '#fff',
            color: '#374151', fontSize: '0.78rem', cursor: 'pointer', fontWeight: 500,
          }}
        >
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      {/* ── Filters bar ── */}
      <div style={{
        background: '#fff', border: '1px solid #e5e7eb', borderRadius: 8,
        padding: '16px 20px', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#6b7280', fontSize: '0.78rem', fontWeight: 500 }}>
          <Calendar size={14} />
          Today's Alerts
        </div>

        <div style={{ flex: 1, minWidth: 280, position: 'relative' }}>
          <Search size={14} style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: '#9ca3af' }} />
          <input
            type="text"
            placeholder="Search networks, exceptions, messages..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && loadAlerts()}
            style={{
              width: '100%', paddingLeft: 36, paddingRight: 12, paddingTop: 8, paddingBottom: 8,
              border: '1px solid #e5e7eb', borderRadius: 6, fontSize: '0.8rem',
              color: '#374151', outline: 'none', boxSizing: 'border-box',
            }}
          />
        </div>

        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          style={{
            padding: '8px 12px', border: '1px solid #e5e7eb', borderRadius: 6,
            fontSize: '0.78rem', color: '#374151', background: '#fff', cursor: 'pointer',
          }}
        >
          <option value="">All Severities</option>
          <option value="major">Major</option>
          <option value="minor">Minor</option>
        </select>

        <button
          onClick={loadAlerts}
          style={{
            padding: '8px 16px', borderRadius: 6, border: 'none',
            background: '#3b82f6', color: '#fff', cursor: 'pointer',
            fontSize: '0.78rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6,
          }}
        >
          <Search size={12} /> Search
        </button>
      </div>

      {/* ── Two column layout ── */}
      <div style={{ display: 'flex', gap: 20, flex: 1, minHeight: 600 }}>

        {/* LEFT – alerts table */}
        <div style={{ flex: '0 0 55%', display: 'flex', flexDirection: 'column', gap: 12 }}>

          {!loading && (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '0.8rem', color: '#6b7280' }}>
              <span>Showing {total > 0 ? startIndex : 0}–{endIndex} of {total} alerts</span>
              {total > PAGE_SIZE && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1}
                    style={{ width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb', background: '#fff', cursor: page === 1 ? 'not-allowed' : 'pointer', color: page === 1 ? '#d1d5db' : '#374151', fontSize: '0.85rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>‹</button>
                  <span style={{ fontSize: '0.82rem', fontWeight: 600, color: '#111827', minWidth: 20, textAlign: 'center' }}>{page}</span>
                  <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages}
                    style={{ width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb', background: '#fff', cursor: page === totalPages ? 'not-allowed' : 'pointer', color: page === totalPages ? '#d1d5db' : '#374151', fontSize: '0.85rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>›</button>
                </div>
              )}
            </div>
          )}

          {error && (
            <div style={{ background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8, padding: '12px 16px', color: '#dc2626', fontSize: '0.82rem' }}>
              ⚠ Error loading alerts: {error}
            </div>
          )}

          <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden', flex: 1, display: 'flex', flexDirection: 'column' }}>
            <Table
              empty="No alerts found for today"
              columns={[
                {
                  key: 'select', label: '✓', align: 'center',
                  render: (_, row) => (
                    <input
                      type="checkbox"
                      checked={selectedAlert?.id === row.id}
                      onChange={() => handleCheckbox(row)}
                      disabled={running && selectedAlert?.id !== row.id}
                      style={{ width: 16, height: 16, cursor: 'pointer', accentColor: '#8b5cf6' }}
                    />
                  ),
                },
                {
                  key: 'network', label: 'Network',
                  render: (v) => <strong style={{ color: '#111827' }}>{v || '—'}</strong>,
                },
                {
                  key: 'type_erreur', label: 'Type',
                  render: (v) => v ? <TypeErreurBadge label={v} showIcon={false} /> : <span style={{ color: '#9ca3af' }}>—</span>,
                },
                {
                  key: 'severity', label: 'Severity',
                  render: (v) => v ? <SeverityBadge severity={v} /> : <span style={{ color: '#9ca3af' }}>—</span>,
                },
                {
                  key: 'message', label: 'Message',
                  render: (v) => (
                    <div style={{ maxWidth: 260, fontSize: '0.78rem', lineHeight: 1.4, color: '#374151' }}>
                      {v ? (v.length > 80 ? `${v.substring(0, 80)}...` : v) : '—'}
                    </div>
                  ),
                },
                {
                  key: 'server_time', label: 'Time',
                  render: (v) => (
                    <span style={{ fontSize: '0.75rem', color: '#6b7280', fontFamily: 'monospace' }}>
                      {v ? new Date(v).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '—'}
                    </span>
                  ),
                },
              ]}
              rows={loading ? [] : alerts}
            />

            {loading && (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '40px 0', color: '#9ca3af', gap: 8 }}>
                <RefreshCw size={16} style={{ animation: 'spin 1s linear infinite' }} />
                Loading today's alerts...
              </div>
            )}
          </div>
        </div>

        {/* RIGHT – RCA terminal + report */}
        <div style={{
          flex: '0 0 43%',
          display: 'flex',
          flexDirection: 'column',
          gap: 0,
          position: 'sticky',
          top: 20,
          maxHeight: 'calc(100vh - 120px)',
        }}>
          <div style={{
            background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10,
            flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden',
            height: '100%',
          }}>
            {/* Panel header */}
            <div style={{
              padding: '12px 16px', borderBottom: '1px solid #e5e7eb',
              background: '#0f172a', display: 'flex', alignItems: 'center', gap: 8,
              borderTopLeftRadius: 10, borderTopRightRadius: 10,
            }}>
              <Terminal size={14} style={{ color: '#60a5fa' }} />
              <span style={{ fontWeight: 700, fontSize: '0.82rem', color: '#e5e7eb', fontFamily: 'monospace' }}>
                IA assistant
              </span>
              {running && (
                <span style={{
                  marginLeft: 'auto', fontSize: '0.7rem', color: '#4ade80',
                  display: 'flex', alignItems: 'center', gap: 4,
                }}>
                  <span style={{ width: 7, height: 7, borderRadius: '50%', background: '#4ade80', display: 'inline-block', animation: 'pulse-dot 1.5s infinite' }} />
                  Running…
                </span>
              )}
              {!running && consoleLines.length > 0 && (
                <span style={{ marginLeft: 'auto', fontSize: '0.7rem', color: '#9ca3af' }}>
                  {consoleLines.length} lines
                </span>
              )}
            </div>

            {/* Console output */}
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', padding: '12px 14px', background: '#0f172a', minHeight: 0 }}>
              <ConsolePane lines={consoleLines} running={running} report={report} />
            </div>

            {/* Footer buttons */}
            <div style={{
              padding: '14px 16px', borderTop: '1px solid #e5e7eb',
              background: '#f9fafb', display: 'flex', gap: 10, justifyContent: 'flex-end',
            }}>
              <button
                onClick={handleCancel}
                disabled={!selectedAlert && !running && consoleLines.length === 0}
                style={{
                  padding: '8px 16px', borderRadius: 6, border: '1px solid #e5e7eb',
                  background: !selectedAlert && !running && consoleLines.length === 0 ? '#f3f4f6' : '#fff',
                  color: !selectedAlert && !running && consoleLines.length === 0 ? '#9ca3af' : '#374151',
                  cursor: !selectedAlert && !running && consoleLines.length === 0 ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem', fontWeight: 600,
                }}
              >
                Cancel
              </button>
              <button
                onClick={handleConfirm}
                disabled={!report || confirmLoading}
                style={{
                  padding: '8px 18px', borderRadius: 6, border: 'none',
                  background: confirmStatus === 'success' ? '#059669'
                    : confirmStatus === 'error' ? '#dc2626'
                      : !report || confirmLoading ? '#d1d5db'
                        : '#10b981',
                  color: '#fff',
                  cursor: !report || confirmLoading ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem', fontWeight: 600,
                  display: 'flex', alignItems: 'center', gap: 6,
                  transition: 'background 0.3s',
                }}
              >
                {confirmLoading ? (
                  <><RefreshCw size={13} style={{ animation: 'spin 1s linear infinite' }} /> Saving…</>
                ) : confirmStatus === 'success' ? (
                  '✅ Saved to MongoDB!'
                ) : confirmStatus === 'error' ? (
                  '❌ Save Failed'
                ) : (
                  '✓ Confirm Report'
                )}
              </button>
            </div>
          </div>
        </div>
      </div>

      <style>{`
        @keyframes spin       { to { transform: rotate(360deg); } }
        @keyframes pulse-dot  { 0%,100%{opacity:1} 50%{opacity:.3} }
        @keyframes blink      { 0%,100%{opacity:1} 50%{opacity:0} }
      `}</style>
    </div>
  );
}
