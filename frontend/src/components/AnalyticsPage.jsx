import React, { useState, useEffect } from 'react';
import { RefreshCw, TrendingUp, AlertTriangle, Shield, Wrench, Zap } from 'lucide-react';
import { TypeErreurBadge, SeverityBadge, HttpCodeBadge } from './Badges';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

const TYPE_COLOR = {
  'Crawl Timeout':  '#f97316',
  'Anti-Bot Block': '#8b5cf6',
  'Token Failure':  '#eab308',
  'Target Error':   '#3b82f6',
  'Parser Error':   '#ef4444',
  'Infra Failure':  '#6b7280',
};

const TYPE_BG = {
  'Crawl Timeout':  '#fff7ed',
  'Anti-Bot Block': '#f5f3ff',
  'Token Failure':  '#fefce8',
  'Target Error':   '#eff6ff',
  'Parser Error':   '#fef2f2',
  'Infra Failure':  '#f9fafb',
};

/* ── Horizontal Bar Chart ───────────────────────────────────── */
function HBarChart({ data }) {
  if (!data || data.length === 0) return null;
  const max = Math.max(...data.map(d => d.value), 1);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {data.map((d, i) => {
        const pct = (d.value / max) * 100;
        const color = TYPE_COLOR[d.label] || '#8b5cf6';
        return (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{ width: 108, fontSize: '0.75rem', color: '#374151', fontWeight: 500, textAlign: 'right', flexShrink: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{d.label}</div>
            <div style={{ flex: 1, height: 22, background: '#f3f4f6', borderRadius: 4, overflow: 'hidden', position: 'relative' }}>
              <div style={{ width: `${pct}%`, height: '100%', background: color, borderRadius: 4, transition: 'width 0.6s ease', minWidth: pct > 0 ? 4 : 0 }} />
            </div>
            <div style={{ width: 52, fontSize: '0.75rem', fontWeight: 700, color, textAlign: 'right', flexShrink: 0 }}>{d.value.toLocaleString()}</div>
          </div>
        );
      })}
    </div>
  );
}

/* ── Donut Chart ────────────────────────────────────────────── */
function Donut({ slices, size = 130, stroke = 20 }) {
  const cx = size / 2, cy = size / 2, r = (size - stroke) / 2;
  const total = slices.reduce((s, sl) => s + sl.value, 0) || 1;
  const circ = 2 * Math.PI * r;
  let offset = 0;
  const rendered = slices.map(sl => {
    const dash = (sl.value / total) * circ;
    const gap = circ - dash;
    const s = { ...sl, dash, gap, offset };
    offset += dash;
    return s;
  });
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
      <circle cx={cx} cy={cy} r={r} fill="none" stroke="#f3f4f6" strokeWidth={stroke} />
      {rendered.map((s, i) => (
        <circle key={i} cx={cx} cy={cy} r={r} fill="none"
          stroke={TYPE_COLOR[s.label] || '#8b5cf6'}
          strokeWidth={stroke}
          strokeDasharray={`${s.dash} ${s.gap}`}
          strokeDashoffset={-s.offset}
          transform={`rotate(-90 ${cx} ${cy})`}
        />
      ))}
      <text x={cx} y={cy - 5} textAnchor="middle" fill="#111827" fontSize="16" fontWeight="800">{total >= 1000 ? `${(total/1000).toFixed(1)}k` : total}</text>
      <text x={cx} y={cy + 13} textAnchor="middle" fill="#9ca3af" fontSize="10">alerts</text>
    </svg>
  );
}

/* ── KPI Card ───────────────────────────────────────────────── */
function KpiCard({ icon: Icon, iconColor, iconBg, label, value, sub, trend }) {
  return (
    <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '16px 20px', display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ background: iconBg, borderRadius: 8, width: 36, height: 36, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <Icon size={16} color={iconColor} />
        </div>
        {trend !== undefined && (
          <span style={{ fontSize: '0.7rem', padding: '2px 7px', borderRadius: 10, background: trend >= 0 ? '#fef2f2' : '#f0fdf4', color: trend >= 0 ? '#ef4444' : '#16a34a', fontWeight: 600 }}>
            {trend >= 0 ? '▲' : '▼'} {Math.abs(trend)}%
          </span>
        )}
      </div>
      <div>
        <div style={{ fontSize: '1.75rem', fontWeight: 800, color: '#111827', lineHeight: 1 }}>{value}</div>
        <div style={{ fontSize: '0.75rem', color: '#6b7280', marginTop: 4, fontWeight: 500 }}>{label}</div>
      </div>
      {sub && <div style={{ fontSize: '0.71rem', color: '#9ca3af', borderTop: '1px solid #f3f4f6', paddingTop: 8 }}>{sub}</div>}
    </div>
  );
}

/* ── Section Card ───────────────────────────────────────────── */
function Card({ title, subtitle, children, action }) {
  return (
    <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid #f3f4f6' }}>
        <div>
          <div style={{ fontSize: '0.82rem', fontWeight: 700, color: '#111827' }}>{title}</div>
          {subtitle && <div style={{ fontSize: '0.72rem', color: '#9ca3af', marginTop: 2 }}>{subtitle}</div>}
        </div>
        {action}
      </div>
      <div style={{ padding: '16px 20px' }}>{children}</div>
    </div>
  );
}

/* ── Data Table ─────────────────────────────────────────────── */
function Table({ columns, rows, empty = 'No data available' }) {
  if (!rows || rows.length === 0) return (
    <div style={{ textAlign: 'center', padding: '28px 0', color: '#9ca3af', fontSize: '0.82rem' }}>
      <div style={{ fontSize: '1.5rem', marginBottom: 6 }}>✓</div>
      {empty}
    </div>
  );
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.81rem' }}>
        <thead>
          <tr style={{ background: '#f9fafb' }}>
            {columns.map(c => (
              <th key={c.key} style={{ padding: '9px 14px', textAlign: c.align || 'left', color: '#6b7280', fontWeight: 600, fontSize: '0.71rem', textTransform: 'uppercase', letterSpacing: '0.06em', borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap' }}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} style={{ borderBottom: '1px solid #f3f4f6' }}
              onMouseEnter={e => e.currentTarget.style.background = '#fafafa'}
              onMouseLeave={e => e.currentTarget.style.background = 'transparent'}
            >
              {columns.map(c => (
                <td key={c.key} style={{ padding: '10px 14px', color: '#374151', textAlign: c.align || 'left', verticalAlign: 'middle' }}>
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

/* ── Tab Button ─────────────────────────────────────────────── */
function TabBtn({ active, onClick, icon: Icon, label, count }) {
  return (
    <button onClick={onClick} style={{
      display: 'flex', alignItems: 'center', gap: 6,
      padding: '9px 16px', border: 'none', background: 'none', cursor: 'pointer',
      fontSize: '0.78rem', fontWeight: active ? 700 : 500,
      color: active ? '#8b5cf6' : '#6b7280',
      borderBottom: active ? '2px solid #8b5cf6' : '2px solid transparent',
      whiteSpace: 'nowrap', marginBottom: -1, transition: 'color 0.15s',
    }}>
      {Icon && <Icon size={13} />}
      {label}
      {count !== undefined && (
        <span style={{ fontSize: '0.68rem', padding: '1px 6px', borderRadius: 8, background: active ? '#ede9fe' : '#f3f4f6', color: active ? '#7c3aed' : '#9ca3af', fontWeight: 700 }}>{count}</span>
      )}
    </button>
  );
}

/* ══════════════════════════════════════════════════════════════
   ANALYTICS PAGE
══════════════════════════════════════════════════════════════ */
export default function AnalyticsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [ts, setTs] = useState(null);
  const [tab, setTab] = useState('causes');

  // Immediate Action state
  const [actionPage, setActionPage]       = useState(1);
  const [networkFilter, setNetworkFilter] = useState('');
  const [selectedNetwork, setSelectedNetwork] = useState(null);
  const [networkAlerts, setNetworkAlerts]     = useState([]);
  const [networkLoading, setNetworkLoading]   = useState(false);
  const ACTION_PAGE_SIZE = 25;

  const load = () => {
    setLoading(true); setError(null);
    fetch(`${BASE_URL}/api/analytics`)
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(d => { setData(d); setTs(new Date()); })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  };

  // Load latest alerts for a network
  const openNetwork = (network) => {
    setSelectedNetwork(network);
    setNetworkLoading(true);
    setNetworkAlerts([]);
    const qs = new URLSearchParams({ limit: 10, offset: 0, network });
    fetch(`${BASE_URL}/api/raw-alerts?${qs}`)
      .then(r => r.json())
      .then(d => setNetworkAlerts(d.items || []))
      .catch(() => setNetworkAlerts([]))
      .finally(() => setNetworkLoading(false));
  };

  const closeNetwork = () => setSelectedNetwork(null);

  useEffect(() => { load(); }, []);
  // Reset page when filter changes
  useEffect(() => { setActionPage(1); }, [networkFilter]);

  if (loading) return (
    <div style={{ background: '#f9fafb', minHeight: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 12, color: '#9ca3af' }}>
      <RefreshCw size={22} style={{ animation: 'spin 1s linear infinite', color: '#8b5cf6' }} />
      <span style={{ fontSize: '0.85rem' }}>Loading analytics…</span>
    </div>
  );

  if (error) return (
    <div style={{ background: '#f9fafb', padding: 40, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
      <AlertTriangle size={32} color="#ef4444" />
      <div style={{ color: '#374151', fontWeight: 600 }}>Failed to load analytics</div>
      <div style={{ color: '#9ca3af', fontSize: '0.82rem' }}>{error}</div>
      <button onClick={load} style={{ padding: '8px 20px', borderRadius: 6, border: 'none', background: '#8b5cf6', color: '#fff', cursor: 'pointer', fontSize: '0.82rem', fontWeight: 600 }}>Retry</button>
    </div>
  );

  const {
    summary = {},
    immediate_action = [], failure_causes = [],
    unstable_networks = [], needs_maintenance = [],
    antibot_networks = [],
  } = data;

  const totalOccurrences = failure_causes.reduce((s, f) => s + f.occurrences, 0);
  const totalAlerts = summary.total_alerts || 0;
  const majorRate = totalAlerts > 0 ? ((summary.total_major / totalAlerts) * 100).toFixed(1) : 0;

  /* Chart data */
  const hbarData = failure_causes.map(f => ({ label: f.type, value: f.occurrences }));
  const donutSlices = failure_causes.map(f => ({ label: f.type, value: f.count }));

  /* Immediate Action — filter + paginate client-side */
  const filteredAction = networkFilter
    ? immediate_action.filter(r => r.network.toLowerCase().includes(networkFilter.toLowerCase()))
    : immediate_action;
  const actionTotalPages = Math.ceil(filteredAction.length / ACTION_PAGE_SIZE);
  const actionPageData   = filteredAction.slice((actionPage - 1) * ACTION_PAGE_SIZE, actionPage * ACTION_PAGE_SIZE);
  const actionStart      = (actionPage - 1) * ACTION_PAGE_SIZE + 1;
  const actionEnd        = Math.min(actionPage * ACTION_PAGE_SIZE, filteredAction.length);

  const TABS = [
    { key: 'causes',      label: 'Failure Causes',    icon: TrendingUp    },
    { key: 'action',      label: 'Immediate Action',  icon: Zap           },
    { key: 'unstable',    label: 'Unstable Networks', icon: AlertTriangle },
    { key: 'maintenance', label: 'Needs Maintenance (by visitors)', icon: Wrench        },
    { key: 'antibot',     label: 'Anti-Bot',          icon: Shield        },
  ];

  return (
    <div style={{ background: '#f9fafb', minHeight: '100%', padding: '24px 28px', fontFamily: 'inherit', display: 'flex', flexDirection: 'column', gap: 20 }}>

      {/* ── Header ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 800, color: '#111827' }}>Scraper Analytics</h1>
          <p style={{ margin: '3px 0 0', fontSize: '0.75rem', color: '#9ca3af' }}>
            Operational intelligence · {ts ? `Updated ${ts.toLocaleTimeString()}` : ''}
          </p>
        </div>
        <button onClick={load} style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '7px 16px', borderRadius: 6, border: '1px solid #e5e7eb', background: '#fff', color: '#374151', fontSize: '0.78rem', cursor: 'pointer', fontWeight: 500 }}>
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      {/* ── KPI Row ── */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14 }}>
        <KpiCard icon={TrendingUp} iconColor="#8b5cf6" iconBg="#f5f3ff"
          label="Total Alerts" value={totalAlerts.toLocaleString()}
          sub={`${summary.total_networks || 0} networks monitored`}
        />
        <KpiCard icon={Zap} iconColor="#ef4444" iconBg="#fef2f2"
          label="Major Severity" value={(summary.total_major || 0).toLocaleString()}
          sub={`${majorRate}% of total alerts`} trend={parseFloat(majorRate)}
        />
        <KpiCard icon={Shield} iconColor="#7c3aed" iconBg="#ede9fe"
          label="Unstable Networks" value={unstable_networks.length}
          sub="multiple failure types"
        />
        <KpiCard icon={Shield} iconColor="#f97316" iconBg="#fff7ed"
          label="Total Occurrences" value={totalOccurrences.toLocaleString()}
          sub="across all failure types"
        />
      </div>

      {/* ── Charts Row ── */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 320px', gap: 14 }}>
        <Card title="Failure Occurrences by Type" subtitle="Total occurrences aggregated per failure category">
          {hbarData.length > 0
            ? <HBarChart data={hbarData} />
            : <div style={{ height: 80, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#9ca3af', fontSize: '0.82rem' }}>No failure data recorded</div>
          }
        </Card>
        <Card title="Alert Distribution" subtitle="By failure type">
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16 }}>
            {donutSlices.length > 0
              ? <Donut slices={donutSlices} size={130} stroke={20} />
              : <div style={{ height: 80, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#9ca3af', fontSize: '0.82rem' }}>No data</div>
            }
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, width: '100%' }}>
              {failure_causes.map(f => {
                const pct = totalAlerts > 0 ? ((f.count / totalAlerts) * 100).toFixed(1) : 0;
                return (
                  <div key={f.type} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '5px 8px', borderRadius: 6, background: TYPE_BG[f.type] || '#f9fafb' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                      <span style={{ width: 8, height: 8, borderRadius: '50%', background: TYPE_COLOR[f.type] || '#8b5cf6', flexShrink: 0 }} />
                      <span style={{ fontSize: '0.73rem', color: '#374151', fontWeight: 500 }}>{f.type}</span>
                    </div>
                    <span style={{ fontSize: '0.72rem', color: '#6b7280', fontWeight: 600 }}>{pct}%</span>
                  </div>
                );
              })}
            </div>
          </div>
        </Card>
      </div>

      {/* ── Tabs + Table ── */}
      <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden' }}>

        {/* Tab bar */}
        <div style={{ display: 'flex', borderBottom: '1px solid #e5e7eb', background: '#f9fafb', overflowX: 'auto', paddingLeft: 4 }}>
          {TABS.map(t => (
            <TabBtn key={t.key} active={tab === t.key} onClick={() => setTab(t.key)} icon={t.icon} label={t.label} />
          ))}
        </div>

        {/* ── Immediate Action tab ── */}
        {tab === 'action' && (
          <div>
            {/* Filter bar */}
            <div style={{ padding: '12px 16px', borderBottom: '1px solid #f3f4f6', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
              <div style={{ position: 'relative', flex: 1, maxWidth: 280 }}>
                <svg style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: '#9ca3af' }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>
                <input
                  type="text"
                  placeholder="Filter by network…"
                  value={networkFilter}
                  onChange={e => setNetworkFilter(e.target.value)}
                  style={{ width: '100%', paddingLeft: 32, paddingRight: 10, paddingTop: 7, paddingBottom: 7, border: '1px solid #e5e7eb', borderRadius: 6, fontSize: '0.78rem', color: '#374151', outline: 'none', boxSizing: 'border-box' }}
                />
                {networkFilter && (
                  <button onClick={() => setNetworkFilter('')} style={{ position: 'absolute', right: 8, top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af', fontSize: 14, lineHeight: 1 }}>×</button>
                )}
              </div>
              <span style={{ fontSize: '0.75rem', color: '#9ca3af', whiteSpace: 'nowrap' }}>
                {filteredAction.length} network{filteredAction.length !== 1 ? 's' : ''}
              </span>
            </div>

            {/* Table */}
            <Table
              empty="No major severity alerts — all networks healthy"
              columns={[
                { key: 'network', label: 'Network', render: (v) => (
                  <button onClick={() => openNetwork(v)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#111827', fontWeight: 700, fontSize: '0.81rem', padding: 0, textAlign: 'left', textDecoration: 'underline', textDecorationColor: '#e5e7eb' }}>
                    {v}
                  </button>
                )},
                { key: 'total', label: 'Alerts', align: 'right', render: v => v.toLocaleString() },
                { key: 'main_issue', label: 'Main Issue', render: v => v && v !== '—' ? <TypeErreurBadge label={v} showIcon={false} /> : <span style={{ color: '#9ca3af' }}>—</span> },
                { key: 'last_failure', label: 'Last Failure', render: (v, row) => {
                  const isRecent = row.last_failure_raw && (Date.now() - new Date(row.last_failure_raw).getTime()) < 86400000;
                  return (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                      {isRecent && <span style={{ width: 7, height: 7, borderRadius: '50%', background: '#ef4444', flexShrink: 0, boxShadow: '0 0 0 2px rgba(239,68,68,0.25)' }} />}
                      <span style={{ fontSize: '0.78rem', color: isRecent ? '#ef4444' : '#6b7280', fontWeight: isRecent ? 600 : 400 }}>{v}</span>
                    </div>
                  );
                }},
              ]}
              rows={actionPageData}
            />

            {/* Pagination */}
            {filteredAction.length > ACTION_PAGE_SIZE && (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 16px', borderTop: '1px solid #f3f4f6' }}>
                <span style={{ fontSize: '0.78rem', color: '#6b7280' }}>
                  Showing {actionStart}–{actionEnd} of {filteredAction.length} alerts
                </span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <button onClick={() => setActionPage(p => Math.max(1, p - 1))} disabled={actionPage === 1}
                    style={{ width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb', background: '#fff', cursor: actionPage === 1 ? 'not-allowed' : 'pointer', color: actionPage === 1 ? '#d1d5db' : '#374151', fontSize: '0.85rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>‹</button>
                  <span style={{ fontSize: '0.82rem', fontWeight: 700, color: '#111827', minWidth: 20, textAlign: 'center' }}>{actionPage}</span>
                  <button onClick={() => setActionPage(p => Math.min(actionTotalPages, p + 1))} disabled={actionPage === actionTotalPages}
                    style={{ width: 32, height: 32, borderRadius: 6, border: '1px solid #e5e7eb', background: '#fff', cursor: actionPage === actionTotalPages ? 'not-allowed' : 'pointer', color: actionPage === actionTotalPages ? '#d1d5db' : '#374151', fontSize: '0.85rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>›</button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Other tabs */}
        {tab === 'causes' && (
          <Table
            empty="No classified failure data"
            columns={[
              { key: 'type', label: 'Failure Type', render: v => (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ width: 10, height: 10, borderRadius: '50%', background: TYPE_COLOR[v] || '#8b5cf6', flexShrink: 0 }} />
                  <TypeErreurBadge label={v} showIcon={false} />
                </div>
              )},
              { key: 'count', label: 'Alert Count', align: 'right', render: v => <strong style={{ color: '#111827' }}>{v.toLocaleString()}</strong> },
              { key: 'occurrences', label: 'Occurrences', align: 'right', render: v => <span style={{ color: '#8b5cf6', fontWeight: 700 }}>{v.toLocaleString()}</span> },
              { key: 'pct', label: '% of Total', align: 'right', render: (_, row) => {
                const total = failure_causes.reduce((s, f) => s + f.count, 0) || 1;
                const pct = ((row.count / total) * 100).toFixed(1);
                return (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, justifyContent: 'flex-end' }}>
                    <span style={{ fontSize: '0.78rem', color: '#374151', fontWeight: 600, minWidth: 36 }}>{pct}%</span>
                    <div style={{ width: 70, height: 6, borderRadius: 3, background: '#f3f4f6' }}>
                      <div style={{ height: '100%', borderRadius: 3, width: `${pct}%`, background: TYPE_COLOR[row.type] || '#8b5cf6' }} />
                    </div>
                  </div>
                );
              }},
            ]}
            rows={failure_causes}
          />
        )}
        {tab === 'unstable' && (
          <Table
            empty="No unstable networks detected"
            columns={[
              { key: 'network', label: 'Network', render: v => <strong>{v}</strong> },
              { key: 'type_variety', label: 'Failure Types', align: 'center', render: v => (
                <span style={{ padding: '3px 10px', borderRadius: 4, background: '#fef3c7', color: '#92400e', fontWeight: 700, fontSize: '0.78rem' }}>{v} types</span>
              )},
              { key: 'total', label: 'Alerts', align: 'right', render: v => v.toLocaleString() },
              { key: 'occurrences', label: 'Occurrences', align: 'right', render: v => <span style={{ color: '#f59e0b', fontWeight: 700 }}>{v.toLocaleString()}</span> },
            ]}
            rows={unstable_networks}
          />
        )}
        {tab === 'maintenance' && (
          <Table
            empty="✓ No parser errors — scraper code is healthy"
            columns={[
              { key: 'network', label: 'Network', render: v => <strong style={{ color: '#ef4444' }}>{v}</strong> },
              { key: 'visitor_count', label: 'Visitors', align: 'right', render: v => <span style={{ color: '#3b82f6', fontWeight: 700 }}>{(v || 0).toLocaleString()}</span> },
              { key: 'active_jobs', label: 'Jobs', align: 'right', render: v => <span style={{ color: '#10b981', fontSize: '0.8rem' }}>{(v || 0).toLocaleString()}</span> },
              { key: 'count', label: 'Bugs', align: 'right', render: v => <span style={{ color: '#ef4444', fontWeight: 700 }}>{v}</span> },
              { key: 'last_failure', label: 'Last Failure', render: v => <span style={{ fontSize: '0.75rem', color: '#6b7280' }}>{v || '—'}</span> },
              { key: 'exception_type', label: 'Exception', render: v => <code style={{ fontSize: '0.7rem', color: '#6b7280', background: '#f3f4f6', padding: '2px 6px', borderRadius: 3 }}>{v}</code> },
            ]}
            rows={needs_maintenance}
          />
        )}
        {tab === 'antibot' && (
          <Table
            empty="No anti-bot blocks detected"
            columns={[
              { key: 'network', label: 'Website', render: v => <strong>{v}</strong> },
              { key: 'http_code', label: 'HTTP Code', render: v => <HttpCodeBadge code={v} /> },
              { key: 'count', label: 'Blocks', align: 'right', render: v => <span style={{ color: '#8b5cf6', fontWeight: 700 }}>{v}</span> },
              { key: 'occurrences', label: 'Occurrences', align: 'right', render: v => <span style={{ color: '#8b5cf6', fontWeight: 700 }}>{v.toLocaleString()}</span> },
            ]}
            rows={antibot_networks}
          />
        )}
      </div>

      {/* ── Network Detail Drawer ── */}
      {selectedNetwork && (
        <>
          {/* Backdrop */}
          <div onClick={closeNetwork} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.25)', zIndex: 1000 }} />
          {/* Panel */}
          <div style={{ position: 'fixed', top: 0, right: 0, bottom: 0, width: 480, background: '#fff', zIndex: 1001, boxShadow: '-4px 0 24px rgba(0,0,0,0.12)', display: 'flex', flexDirection: 'column' }}>
            {/* Drawer header */}
            <div style={{ padding: '18px 20px', borderBottom: '1px solid #e5e7eb', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontSize: '0.95rem', fontWeight: 800, color: '#111827' }}>{selectedNetwork}</div>
                <div style={{ fontSize: '0.72rem', color: '#9ca3af', marginTop: 2 }}>Last 10 alerts · most recent first</div>
              </div>
              <button onClick={closeNetwork} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#6b7280', fontSize: 20, lineHeight: 1, padding: 4 }}>×</button>
            </div>
            {/* Drawer content */}
            <div style={{ flex: 1, overflowY: 'auto', padding: '12px 0' }}>
              {networkLoading ? (
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 40, color: '#9ca3af', gap: 8 }}>
                  <RefreshCw size={14} style={{ animation: 'spin 1s linear infinite' }} /> Loading…
                </div>
              ) : networkAlerts.length === 0 ? (
                <div style={{ textAlign: 'center', padding: 40, color: '#9ca3af', fontSize: '0.82rem' }}>No alerts found</div>
              ) : networkAlerts.map((a, i) => (
                <div key={a.id} style={{ padding: '12px 20px', borderBottom: '1px solid #f3f4f6' }}>
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8, marginBottom: 6 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      {a.type_erreur && <TypeErreurBadge label={a.type_erreur} showIcon={false} />}
                      {a.severity && <SeverityBadge severity={a.severity} />}
                    </div>
                    <span style={{ fontSize: '0.71rem', color: '#9ca3af', flexShrink: 0 }}>
                      {a.created_at ? new Date(a.created_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'}
                    </span>
                  </div>
                  <p style={{ margin: 0, fontSize: '0.78rem', color: '#374151', lineHeight: 1.5 }}>{a.message || '—'}</p>
                  {a.exception_type && (
                    <code style={{ display: 'inline-block', marginTop: 5, fontSize: '0.71rem', color: '#6b7280', background: '#f3f4f6', padding: '1px 6px', borderRadius: 3 }}>{a.exception_type}</code>
                  )}
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  );
}
