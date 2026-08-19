import React, { useState, useCallback, useEffect, useRef } from 'react';
import logoImg from './assets/zembra.png';
import {
  Menu,
  Search,
  HelpCircle,
  Bell,
  LayoutGrid,
  FileText,
  List,
  User,
  CheckCircle2,
  AlertTriangle,
  Settings,
  RefreshCw,
  FileBox,
  BarChart2,
  ClipboardCheck,
} from 'lucide-react';
import MetricsGrid from './components/MetricsGrid';
import AlertsTable from './components/AlertsTable';
import AlertDrawer from './components/AlertDrawer';
import AnalyticsPage from './components/AnalyticsPage';
import AIAssistantPage from './components/AIAssistantPage';
import ModerationPage from './components/ModerationPage';
import AuthPage from './components/AuthPage';
import { useRawAlerts, useStats, useAlertStream } from './hooks';

const DEBOUNCE_MS = 300;

// ── Date helpers ─────────────────────────────────────────────
function getPeriodRange(period) {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const fmt = (d) =>
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const today = fmt(now);

  if (period === 'day') {
    // Aujourd'hui seulement
    return { dateFrom: today, dateTo: today };
  }
  if (period === 'week') {
    // Derniers 7 jours glissants
    const start = new Date(now);
    start.setDate(now.getDate() - 6);
    return { dateFrom: fmt(start), dateTo: today };
  }
  if (period === 'month') {
    // Mois courant : 1er jour → dernier jour
    const start = new Date(now.getFullYear(), now.getMonth(), 1);
    const end = new Date(now.getFullYear(), now.getMonth() + 1, 0);
    return { dateFrom: fmt(start), dateTo: fmt(end) };
  }
  if (period === 'year') {
    // Année courante : 01-01 → 12-31
    return {
      dateFrom: `${now.getFullYear()}-01-01`,
      dateTo: `${now.getFullYear()}-12-31`,
    };
  }
  // 'all' — aucun filtre date
  return { dateFrom: '', dateTo: '' };
}

export default function App() {
  const [user, setUser] = useState(() => {
    try {
      const stored = localStorage.getItem('zembra_admin_user');
      return stored ? JSON.parse(stored) : null;
    } catch {
      return null;
    }
  });

  const handleAuthSuccess = (userData, token) => {
    localStorage.setItem('zembra_admin_user', JSON.stringify(userData));
    localStorage.setItem('zembra_admin_token', token);
    setUser(userData);
  };

  const handleLogout = (e) => {
    if (e) e.preventDefault();
    localStorage.removeItem('zembra_admin_user');
    localStorage.removeItem('zembra_admin_token');
    setUser(null);
  };

  const [page, setPage] = useState(1);
  const [severity, setSeverity] = useState('');
  const [rawSearch, setRawSearch] = useState('');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(null);
  const [activePeriod, setActivePeriod] = useState('year');
  const [dateRange, setDateRange] = useState(() => getPeriodRange('year'));
  const [newAlertToast, setNewAlertToast] = useState(null);
  const [activePage, setActivePage] = useState('dashboard'); // 'dashboard' | 'analytics'

  // These keys are incremented to force re-fetch in the hooks
  const [alertsKey, setAlertsKey] = useState(0);
  const [statsKey, setStatsKey] = useState(0);

  // Pending alerts count for bell badge
  const [pendingCount, setPendingCount] = useState(0);
  const fetchPendingCount = useCallback(async () => {
    try {
      const res = await fetch('http://localhost:8000/api/pending-alerts');
      if (res.ok) {
        const data = await res.json();
        setPendingCount(data.total ?? 0);
      }
    } catch (_) {}
  }, []);

  useEffect(() => {
    fetchPendingCount();
    // Refresh every 30 seconds
    const iv = setInterval(fetchPendingCount, 30000);
    return () => clearInterval(iv);
  }, [fetchPendingCount]);

  // Debounce search input
  useEffect(() => {
    const t = setTimeout(() => {
      setSearch(rawSearch);
      setPage(1);
    }, DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [rawSearch]);

  const handleSeverityChange = (e) => {
    setSeverity(e.target.value);
    setPage(1);
  };

  const handlePeriod = useCallback((period) => {
    setActivePeriod(period);
    setDateRange(getPeriodRange(period));
    setPage(1);
  }, []);

  const handleShowAll = useCallback(() => {
    setActivePeriod('all');
    setDateRange({ dateFrom: '', dateTo: '' });
    setPage(1);
  }, []);

  const { data, total, loading, error } = useRawAlerts({
    severity,
    search,
    page,
    dateFrom: dateRange.dateFrom,
    dateTo: dateRange.dateTo,
    refreshKey: alertsKey,
  });
  const { stats, loading: statsLoading } = useStats({ refreshKey: statsKey });

  const handleRefresh = useCallback(() => {
    setAlertsKey(k => k + 1);
    setStatsKey(k => k + 1);
  }, []);

  // SSE handler — setAlertsKey/setStatsKey are always stable React setState functions
  const handleNewAlert = useCallback((alertData) => {
    // Always refresh table and stats (called by SSE and by poll)
    setAlertsKey(k => k + 1);
    setStatsKey(k => k + 1);
    // Only show toast when SSE sends real alert data (not null from poll)
    if (!alertData) return;
    const isUpdate = alertData?.event_type === 'update';
    setNewAlertToast({
      network: alertData?.network || 'Unknown',
      severity: alertData?.severity || '',
      id: alertData?.id,
      occurrence: alertData?.occurrence,
      isUpdate,
    });
    setTimeout(() => setNewAlertToast(null), 4000);
  }, []);

  const { connected: sseConnected } = useAlertStream(handleNewAlert);

  // Extract network rankings from statistics endpoint
  const networkRankings = React.useMemo(() => {
    if (!stats?.networks) return [];
    return Object.entries(stats.networks)
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 7); // Display top 7 networks like the mockup ranking
  }, [stats]);

  if (!user) {
    return <AuthPage onAuthSuccess={handleAuthSuccess} />;
  }

  return (
    <div className="app-layout">
      {/* ─── LEFT SIDEBAR ────────────────────────────────────────── */}
      <aside className="sidebar">
        {/* ── Logo ── */}
        <div className="sidebar-logo">
          <img src={logoImg} alt="Zembra Logo" className="sidebar-logo-img" />
          <div className="sidebar-logo-text">Zembra<span>Monitor</span></div>
        </div>

        {/* ── Nav links ── */}
        <nav className="sidebar-menu">
          <a
            href="#"
            className={`sidebar-item${activePage === 'dashboard' ? ' active' : ''}`}
            onClick={e => { e.preventDefault(); setActivePage('dashboard'); }}
          >
            <LayoutGrid size={18} />
            <span>Dashboard</span>
          </a>
          <a
            href="#"
            className={`sidebar-item${activePage === 'analytics' ? ' active' : ''}`}
            onClick={e => { e.preventDefault(); setActivePage('analytics'); }}
          >
            <BarChart2 size={18} />
            <span>Analytics</span>
          </a>
          <a
            href="#"
            className={`sidebar-item${activePage === 'ai-assistant' ? ' active' : ''}`}
            onClick={e => { e.preventDefault(); setActivePage('ai-assistant'); }}
          >
            <FileText size={18} />
            <span>IA Assistant</span>
          </a>
          <a
            href="#"
            className={`sidebar-item${activePage === 'moderation' ? ' active' : ''}`}
            onClick={e => { e.preventDefault(); setActivePage('moderation'); }}
            style={{ position: 'relative' }}
          >
            <ClipboardCheck size={18} />
            <span>Moderation</span>
          </a>
        </nav>

        {/* ── Bottom: user info + logout ── */}
        <div className="sidebar-bottom">
          <div className="sidebar-user-info">
            <img
              src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&w=100&q=80"
              alt="avatar"
              className="sidebar-user-avatar"
            />
            <div className="sidebar-user-details">
              <span className="sidebar-user-name">{user.name || user.username.split('@')[0]}</span>
              <span className="sidebar-user-role">Administrator</span>
            </div>
          </div>
          <a href="#" className="sidebar-logout-btn" onClick={handleLogout}>
            <Settings size={16} />
            <span>Log Out</span>
          </a>
        </div>
      </aside>

      {/* ─── MAIN CONTENT WINDOW ─────────────────────────────────── */}
      <div className="main-window">
        {/* Header */}
        <header className="header">
          <div className="header-right">
            <div className="header-actions">
              {/* SSE live indicator */}
              <span
                title={sseConnected ? 'Live — real-time updates active' : 'Connecting to live stream…'}
                style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: '0.75rem', color: sseConnected ? 'var(--accent-green, #22c55e)' : 'var(--text-light)' }}
              >
                <span style={{
                  width: 8, height: 8, borderRadius: '50%',
                  background: sseConnected ? 'var(--accent-green, #22c55e)' : '#aaa',
                  boxShadow: sseConnected ? '0 0 0 2px rgba(34,197,94,0.25)' : 'none',
                  display: 'inline-block',
                  animation: sseConnected ? 'pulse-dot 2s infinite' : 'none',
                }} />
                {sseConnected ? 'Live' : 'Offline'}
              </span>
              <button
                className="header-action-btn"
                aria-label="Alertes en attente de modération"
                onClick={() => setActivePage('moderation')}
                title={`${pendingCount} alerte${pendingCount !== 1 ? 's' : ''} en attente de validation`}
              >
                <Bell size={18} />
                {pendingCount > 0 && (
                  <span className="badge-dot" style={{
                    background: '#ef4444',
                    animation: 'pulse-dot 2s infinite',
                  }}>
                    {pendingCount}
                  </span>
                )}
              </button>
            </div>
            <div className="user-profile">
              <img
                className="user-avatar"
                src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&w=100&q=80"
                alt="Profile Avatar"
              />
              <span className="user-name">{user.name || user.username.split('@')[0]}</span>
            </div>
          </div>
        </header>

        {/* Page Content */}
        <main className="dashboard-container">
          <div style={{ display: activePage === 'analytics' ? 'block' : 'none' }}>
            <AnalyticsPage />
          </div>
          <div style={{ display: activePage === 'ai-assistant' ? 'block' : 'none' }}>
            <AIAssistantPage />
          </div>
          <div style={{ display: activePage === 'moderation' ? 'block' : 'none' }}>
            <ModerationPage />
          </div>
          <div style={{ display: (activePage === 'dashboard' || (!['analytics', 'ai-assistant', 'moderation'].includes(activePage))) ? 'block' : 'none' }}>
            {/* Card Metrics Grid */}
            <MetricsGrid stats={stats} loading={statsLoading} />

            {error && (
              <div className="error-bar-alert">
                <span>⚠ Failed to retrieve active database records: {error}</span>
                <button
                  onClick={handleRefresh}
                  style={{
                    background: 'none',
                    border: 'none',
                    color: 'inherit',
                    textDecoration: 'underline',
                    cursor: 'pointer',
                    marginLeft: 'auto',
                    fontWeight: 600,
                  }}
                >
                  Retry
                </button>
              </div>
            )}

            {/* Bottom Table & Ranking Layout */}
            <div className="bottom-section">
              {/* Alerts Table with tabs & filters */}
              <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                {/* Search filter bar matching Datepicker position */}
                <div className="content-panel" style={{ marginBottom: 16 }}>
                  <div className="table-search-row">
                    <div className="search-wrapper-input">
                      <Search size={16} className="search-icon" />
                      <input
                        id="input-search"
                        className="search-input-field"
                        type="text"
                        placeholder="Search network, file name, exception keyword..."
                        value={rawSearch}
                        onChange={(e) => setRawSearch(e.target.value)}
                      />
                    </div>
                    <select
                      id="select-severity"
                      className="select-filter-dropdown"
                      value={severity}
                      onChange={handleSeverityChange}
                    >
                      <option value="">All Severities</option>
                      <option value="major">Major </option>
                      <option value="minor">Minor</option>
                    </select>
                  </div>
                </div>

                <AlertsTable
                  data={data}
                  total={total}
                  loading={loading}
                  page={page}
                  setPage={setPage}
                  onRowClick={setSelected}
                  activePeriod={activePeriod}
                  onPeriodChange={handlePeriod}
                  onShowAll={handleShowAll}
                  dateRange={dateRange}
                />
              </div>

              {/* Network ranking column on the right side */}
              <div className="content-panel ranking-panel">
                <h3 className="ranking-title">Network ranking</h3>
                <ul className="ranking-list">
                  {statsLoading ? (
                    Array.from({ length: 6 }).map((_, i) => (
                      <li key={i} className="ranking-row">
                        <div className="ranking-item-left" style={{ width: '100%' }}>
                          <div className="skeleton-text-line" style={{ width: '80%' }} />
                        </div>
                      </li>
                    ))
                  ) : networkRankings.length === 0 ? (
                    <li style={{ color: 'var(--text-light)', fontSize: '0.85rem', textAlign: 'center', padding: '16px 0' }}>
                      No alerts recorded
                    </li>
                  ) : (
                    networkRankings.map((net, idx) => (
                      <li key={net.name} className="ranking-row">
                        <div className="ranking-item-left">
                          <span className={`ranking-number ${idx >= 3 ? 'ranking-number-light' : ''}`}>
                            {idx + 1}
                          </span>
                          <span className="ranking-name" title={net.name}>
                            {net.name}
                          </span>
                        </div>
                        <span className="ranking-value">{net.count.toLocaleString()}</span>
                      </li>
                    ))
                  )}
                </ul>
              </div>
            </div>
          </div>
        </main>

        {/* Side slide Drawer Details */}
        <AlertDrawer alert={selected} onClose={() => setSelected(null)} />

        {/* New alert toast notification */}
        {newAlertToast && (
          <div style={{
            position: 'fixed', bottom: 24, right: 24, zIndex: 9999,
            background: '#1e293b', color: '#f8fafc',
            borderLeft: `4px solid ${newAlertToast.severity === 'major' ? '#ef4444' : newAlertToast.severity === 'minor' ? '#3b82f6' : '#f59e0b'}`,
            borderRadius: 8, padding: '12px 18px', boxShadow: '0 8px 24px rgba(0,0,0,0.3)',
            display: 'flex', alignItems: 'center', gap: 10, minWidth: 260,
            animation: 'slideInToast 0.3s ease',
          }}>
            <span style={{ fontSize: 18 }}>{newAlertToast.isUpdate ? '🔄' : '🔔'}</span>
            <div>
              <div style={{ fontWeight: 600, fontSize: '0.85rem' }}>
                {newAlertToast.isUpdate ? 'Occurrence updated' : 'New alert received'}
              </div>
              <div style={{ fontSize: '0.78rem', color: '#94a3b8', marginTop: 2 }}>
                {newAlertToast.network} · ID #{newAlertToast.id}
                {newAlertToast.isUpdate && newAlertToast.occurrence &&
                  ` · #${newAlertToast.occurrence} occurrences`}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
