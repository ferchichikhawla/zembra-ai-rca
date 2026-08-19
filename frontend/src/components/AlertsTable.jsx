import React from 'react';
import { ChevronLeft, ChevronRight, Inbox } from 'lucide-react';
import { SeverityBadge, HttpCodeBadge, TypeErreurBadge, CATEGORY_DESCRIPTIONS } from './Badges';

const PAGE_SIZE = 25;

function SkeletonRow() {
  return (
    <tr>
      {Array.from({ length: 9 }).map((_, i) => (
        <td key={i}>
          <div className="skeleton-text-line" style={{ width: `${Math.floor(Math.random() * 40) + 50}%` }} />
        </td>
      ))}
    </tr>
  );
}

const PERIODS = [
  { key: 'day',   label: 'Today' },
  { key: 'week',  label: 'Last 7 days' },
  { key: 'month', label: 'This month' },
  { key: 'year',  label: 'This year' },
];

export default function AlertsTable({
  data, total, loading, page, setPage, onRowClick,
  activePeriod, onPeriodChange, onShowAll, dateRange,
}) {
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="content-panel" style={{ flex: 1 }}>
      {/* Tabs / Toolbar Header */}
      <div className="panel-tabs-header">
        <div className="panel-tabs">
          <button
            className={`panel-tab${!activePeriod || activePeriod === 'all' ? ' active' : ''}`}
            onClick={onShowAll}
          >
            All Raw Alerts
          </button>
        </div>
        <div className="panel-toolbar">
          <div className="time-filters">
            {PERIODS.map(({ key, label }) => (
              <button
                key={key}
                className={`time-filter-btn${activePeriod === key ? ' active' : ''}`}
                onClick={() => onPeriodChange(key)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="date-picker-box">
            <span>
              {dateRange?.dateFrom && dateRange?.dateTo
                ? `${dateRange.dateFrom} ~ ${dateRange.dateTo}`
                : 'All time'}
            </span>
          </div>
        </div>
      </div>

      {/* Table Container */}
      <div className="table-container">
        <table className="corporate-table" id="alerts-table">
          <thead>
            <tr>
              <th>Network</th>
              <th>Type</th>
              <th>Source File</th>
              <th>Severity</th>
              <th>HTTP</th>
              <th>Exc. Code</th>
              <th>Exception Type</th>
              <th style={{ textAlign: 'center' }}>Occurrences</th>
              <th>Server Time</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
            ) : data.length === 0 ? (
              <tr>
                <td colSpan={9}>
                  <div className="empty-table-state">
                    <Inbox size={32} />
                    <p>No alerts match your filter criteria.</p>
                  </div>
                </td>
              </tr>
            ) : (
              data.map((alert) => (
                <tr
                  key={alert.id}
                  id={`alert-row-${alert.id}`}
                  onClick={() => onRowClick(alert)}
                >
                  <td className="td-network">{alert.network || '—'}</td>
                  <td title={alert.type_erreur ? CATEGORY_DESCRIPTIONS[alert.type_erreur] || alert.type_erreur : undefined}>
                    <TypeErreurBadge label={alert.type_erreur} showIcon={false} />
                  </td>
                  <td className="td-file" title={alert.source_file}>
                    {alert.source_file || '—'}
                  </td>
                  <td><SeverityBadge severity={alert.severity} /></td>
                  <td><HttpCodeBadge code={alert.http_code} /></td>
                  <td>
                    <code style={{ color: 'var(--text-light)', fontSize: '0.78rem' }}>
                      {alert.exception_code ?? '—'}
                    </code>
                  </td>
                  <td className="td-file" title={alert.exception_type}>
                    {alert.exception_type || '—'}
                  </td>
                  <td style={{ textAlign: 'center', fontWeight: 600, color: 'var(--text-medium)' }}>
                    {alert.occurrence || 1}
                  </td>
                  <td style={{ fontSize: '0.78rem', color: 'var(--text-light)', whiteSpace: 'nowrap' }}>
                    {alert.server_time
                      ? new Date(alert.server_time).toLocaleString()
                      : '—'}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Corporate Pagination */}
      <div className="table-footer-pagination">
        <span className="pagination-info-text">
          Showing {(page - 1) * PAGE_SIZE + 1} - {Math.min(page * PAGE_SIZE, total)} of {total.toLocaleString()} alerts
        </span>
        <button
          id="btn-prev-page"
          className="pagination-btn"
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          disabled={page === 1 || loading}
        >
          <ChevronLeft size={14} />
        </button>
        <span style={{ fontSize: '0.85rem', padding: '0 8px', color: 'var(--text-title)', fontWeight: 500 }}>
          {page}
        </span>
        <button
          id="btn-next-page"
          className="pagination-btn"
          onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
          disabled={page === totalPages || loading}
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}
