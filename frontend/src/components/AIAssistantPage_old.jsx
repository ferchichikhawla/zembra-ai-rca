import React, { useState, useEffect } from 'react';
import { RefreshCw, Search, FileText, Calendar } from 'lucide-react';
import { TypeErreurBadge, SeverityBadge } from './Badges';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

/* ── Data Table ─────────────────────────────────────────────── */
function Table({ columns, rows, empty = 'No alerts found' }) {
  if (!rows || rows.length === 0) return (
    <div style={{ textAlign: 'center', padding: '40px 0', color: '#9ca3af', fontSize: '0.85rem' }}>
      <div style={{ fontSize: '2rem', marginBottom: 8 }}>📋</div>
      {empty}
    </div>
  );

  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.82rem' }}>
        <thead>
          <tr style={{ background: '#f9fafb' }}>
            {columns.map(c => (
              <th key={c.key} style={{
                padding: '10px 12px', textAlign: c.align || 'left',
                color: '#6b7280', fontWeight: 600, fontSize: '0.72rem',
                textTransform: 'uppercase', letterSpacing: '0.05em',
                borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap'
              }}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={row.id || i} style={{
              borderBottom: '1px solid #f3f4f6',
              background: i % 2 === 0 ? '#fff' : '#fafbfc'
            }}
              onMouseEnter={e => e.currentTarget.style.background = '#f0f9ff'}
              onMouseLeave={e => e.currentTarget.style.background = i % 2 === 0 ? '#fff' : '#fafbfc'}
            >
              {columns.map(c => (
                <td key={c.key} style={{
                  padding: '12px', color: '#374151',
                  textAlign: c.align || 'left', verticalAlign: 'top'
                }}>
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

/* ── IA Assistant Page ──────────────────────────────────────── */
export default function AIAssistantPage() {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [selectedAlert, setSelectedAlert] = useState(null);  // Selected alert for RCA
  const [rcaReport, setRcaReport] = useState(null);  // RCA report data
  const [rcaLoading, setRcaLoading] = useState(false);  // RCA loading state
  const [rcaProgress, setRcaProgress] = useState('');  // Progress message

  const PAGE_SIZE = 25;

  const loadTodayAlerts = () => {
    setLoading(true);
    setError(null);

    // Get today's date in YYYY-MM-DD format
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
      .then(r => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(data => {
        setAlerts(data.items || []);
        setTotal(data.total || 0);
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  };

  const handleSearch = () => {
    setPage(1);
    loadTodayAlerts();
  };

  const handleRCAReport = async (alert) => {
    setSelectedAlert(alert);
    setRcaReport(null);
    setRcaLoading(true);
    setRcaProgress('Starting RCA Analysis...');

    try {
      const progressSteps = [
        'Starting RCA Analysis...',
        'Classifying alert...',
        'Searching similar cases...',
        'Running analysis pipeline...',
        'Analyzing root cause with AI...',
        'Generating final report...'
      ];

      let stepIndex = 0;
      const progressInterval = setInterval(() => {
        if (stepIndex < progressSteps.length) {
          setRcaProgress(progressSteps[stepIndex]);
          stepIndex++;
        }
      }, 5000);

      const response = await fetch(`${BASE_URL}/api/rca-report`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          message: alert.message
        })
      });

      clearInterval(progressInterval);

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || `HTTP ${response.status}`);
      }

      const result = await response.json();
      if (result.status === 'success' && result.report) {
        setRcaReport(result.report);
        setRcaProgress('');
      } else {
        throw new Error('Invalid response format');
      }

    } catch (error) {
      console.error('RCA Report Error:', error);
      setRcaProgress('');
      alert(`Error generating RCA report: ${error.message}`);
    } finally {
      setRcaLoading(false);
    }
  };

  useEffect(() => {
    loadTodayAlerts();
  }, [page]);

  const filteredTotal = total;
  const startIndex = (page - 1) * PAGE_SIZE + 1;
  const endIndex = Math.min(page * PAGE_SIZE, filteredTotal);
  const totalPages = Math.ceil(filteredTotal / PAGE_SIZE);

  return (
    <div style={{
      background: '#f9fafb', minHeight: '100%',
      padding: '24px 28px', fontFamily: 'inherit',
      display: 'flex', flexDirection: 'column', gap: 20
    }}>

      {/* ── Header ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 800, color: '#111827' }}>
            IA Assistant
          </h1>
          <p style={{ margin: '3px 0 0', fontSize: '0.75rem', color: '#9ca3af' }}>
            Today's alerts • Root cause analysis • Automated insights
          </p>
        </div>
        <button onClick={loadTodayAlerts}
          style={{
            display: 'flex', alignItems: 'center', gap: 6,
            padding: '7px 16px', borderRadius: 6,
            border: '1px solid #e5e7eb', background: '#fff',
            color: '#374151', fontSize: '0.78rem', cursor: 'pointer', fontWeight: 500
          }}>
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      {/* ── Search & Filters Bar ── */}
      <div style={{
        background: '#fff', border: '1px solid #e5e7eb', borderRadius: 8,
        padding: '16px 20px', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap'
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
            onKeyPress={(e) => e.key === 'Enter' && handleSearch()}
            style={{
              width: '100%', paddingLeft: 36, paddingRight: 12, paddingTop: 8, paddingBottom: 8,
              border: '1px solid #e5e7eb', borderRadius: 6, fontSize: '0.8rem',
              color: '#374151', outline: 'none', boxSizing: 'border-box'
            }}
          />
        </div>

        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          style={{
            padding: '8px 12px', border: '1px solid #e5e7eb', borderRadius: 6,
            fontSize: '0.78rem', color: '#374151', background: '#fff', cursor: 'pointer'
          }}
        >
          <option value="">All Severities</option>
          <option value="major">Major</option>
          <option value="minor">Minor</option>
        </select>

        <button onClick={handleSearch}
          style={{
            padding: '8px 16px', borderRadius: 6, border: 'none',
            background: '#3b82f6', color: '#fff', cursor: 'pointer',
            fontSize: '0.78rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6
          }}>
          <Search size={12} /> Search
        </button>
      </div>

      {/* ── Results Summary ── */}
      {!loading && (
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          fontSize: '0.8rem', color: '#6b7280'
        }}>
          <span>
            Showing {filteredTotal > 0 ? startIndex : 0}–{endIndex} of {filteredTotal} alerts
          </span>
          {filteredTotal > PAGE_SIZE && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <button
                onClick={() => setPage(p => Math.max(1, p - 1))}
                disabled={page === 1}
                style={{
                  width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb',
                  background: '#fff', cursor: page === 1 ? 'not-allowed' : 'pointer',
                  color: page === 1 ? '#d1d5db' : '#374151', fontSize: '0.85rem',
                  display: 'flex', alignItems: 'center', justifyContent: 'center'
                }}>‹</button>

              <span style={{ fontSize: '0.82rem', fontWeight: 600, color: '#111827', minWidth: 20, textAlign: 'center' }}>
                {page}
              </span>

              <button
                onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                disabled={page === totalPages}
                style={{
                  width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb',
                  background: '#fff', cursor: page === totalPages ? 'not-allowed' : 'pointer',
                  color: page === totalPages ? '#d1d5db' : '#374151', fontSize: '0.85rem',
                  display: 'flex', alignItems: 'center', justifyContent: 'center'
                }}>›</button>
            </div>
          )}
        </div>
      )}

      {/* ── Error State ── */}
      {error && (
        <div style={{
          background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8,
          padding: '12px 16px', color: '#dc2626', fontSize: '0.82rem'
        }}>
          ⚠ Error loading alerts: {error}
        </div>
      )}

      {/* ── Main Table ── */}
      <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden' }}>
        <Table
          empty="No alerts found for today"
          columns={[
            {
              key: 'network',
              label: 'Network',
              render: (v) => <strong style={{ color: '#111827' }}>{v || '—'}</strong>
            },
            {
              key: 'type_erreur',
              label: 'Type',
              render: (v) => v ? <TypeErreurBadge label={v} showIcon={false} /> : <span style={{ color: '#9ca3af' }}>—</span>
            },
            {
              key: 'severity',
              label: 'Severity',
              render: (v) => v ? <SeverityBadge severity={v} /> : <span style={{ color: '#9ca3af' }}>—</span>
            },
            {
              key: 'message',
              label: 'Message',
              render: (v) => (
                <div style={{ maxWidth: 320, fontSize: '0.78rem', lineHeight: 1.4, color: '#374151' }}>
                  {v ? (v.length > 120 ? `${v.substring(0, 120)}...` : v) : '—'}
                </div>
              )
            },
            {
              key: 'server_time',
              label: 'Time',
              render: (v) => (
                <span style={{ fontSize: '0.75rem', color: '#6b7280', fontFamily: 'monospace' }}>
                  {v ? new Date(v).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '—'}
                </span>
              )
            },
            {
              key: 'actions',
              label: 'Actions',
              align: 'center',
              render: (_, row) => (
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4 }}>
                  <button
                    onClick={() => handleRCAReport(row)}
                    data-alert-id={row.id}
                    style={{
                      padding: '6px 12px', borderRadius: 4, border: 'none',
                      background: '#8b5cf6', color: '#fff', cursor: 'pointer',
                      fontSize: '0.72rem', fontWeight: 600, display: 'flex',
                      alignItems: 'center', gap: 4, whiteSpace: 'nowrap'
                    }}
                  >
                    <FileText size={11} /> PDF Report
                  </button>
                  {rcaProgress[row.id] && (
                    <div style={{
                      fontSize: '0.65rem',
                      color: '#8b5cf6',
                      fontWeight: 500,
                      marginTop: 2,
                      display: 'flex',
                      alignItems: 'center',
                      gap: 4
                    }}>
                      <div style={{
                        width: 8,
                        height: 8,
                        borderRadius: '50%',
                        background: '#8b5cf6',
                        animation: 'pulse 1.5s ease-in-out infinite'
                      }}></div>
                      {rcaProgress[row.id]}
                    </div>
                  )}
                </div>
              )
            },
          ]}
          rows={loading ? [] : alerts}
        />

        {/* Loading State */}
        {loading && (
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            padding: '40px 0', color: '#9ca3af', gap: 8
          }}>
            <RefreshCw size={16} style={{ animation: 'spin 1s linear infinite' }} />
            Loading today's alerts...
          </div>
        )}
      </div>

      <style>{`
        @keyframes spin { to { transform: rotate(360deg); } }
        @keyframes slideIn { 
          from { transform: translateX(100%); opacity: 0; }
          to { transform: translateX(0); opacity: 1; }
        }
        @keyframes slideOut { 
          from { transform: translateX(0); opacity: 1; }
          to { transform: translateX(100%); opacity: 0; }
        }
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.3; }
        }
      `}</style>
    </div>
  );
}