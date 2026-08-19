import React from 'react';
import { X } from 'lucide-react';
import { SeverityBadge, HttpCodeBadge, TypeErreurBadge, CATEGORY_DESCRIPTIONS } from './Badges';

export default function AlertDrawer({ alert, onClose }) {
  if (!alert) return null;

  const fields = [
    { key: 'network',        label: 'Network' },
    { key: 'type_erreur',    label: 'Type' },
    { key: 'server_time',    label: 'Server Time' },
    { key: 'source_file',    label: 'Source File', mono: true },
    { key: 'exception_type', label: 'Exception Type', mono: true },
    { key: 'exception_code', label: 'Exception Code', mono: true },
    { key: 'occurrence',     label: 'Occurrences' },
    { key: 'alert_source',   label: 'Alert Source' },
    { key: 'created_at',     label: 'Created At' },
    { key: 'updated_at',     label: 'Updated At' },
  ];

  return (
    <>
      <div className="drawer-slider-overlay" onClick={onClose} />
      <aside className="drawer-slider" role="dialog" aria-modal="true" aria-label="Alert Detail">
        <div className="drawer-slider-header">
          <div>
            <div className="drawer-slider-title-text">{alert.network || 'Unknown Network'}</div>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-light)', marginTop: 3 }}>
              {alert.server_time
                ? new Date(alert.server_time).toLocaleString()
                : alert.created_at
                  ? new Date(alert.created_at).toLocaleString()
                  : '—'}
            </div>
          </div>
          <button className="drawer-slider-close-btn" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="drawer-slider-body">
          {/* Badges severity + http */}
          <div className="drawer-badge-row">
            <SeverityBadge severity={alert.severity} />
            <HttpCodeBadge code={alert.http_code} />
          </div>

          {/* Details */}
          <div className="meta-info-block">
            <div className="meta-info-block-label">Metadata Details</div>
            <div className="meta-info-grid">
              {fields.map(({ key, label, mono }) => {
                const val = alert[key];
                if (val === undefined || val === null || val === '') return null;
                return (
                  <div className="meta-info-box-item" key={key}>
                    <div className="meta-info-box-key">{label}</div>
                    <div className={`meta-info-box-val${mono ? ' mono-type' : ''}`}>
                      {key === 'type_erreur' ? (
                        <TypeErreurBadge label={val} showIcon={false} />
                      ) : (
                        String(val)
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Raw Message */}
          {alert.message && (
            <div className="meta-info-block">
              <div className="meta-info-block-label">Raw Alert Message</div>
              <div className="drawer-raw-msg-box">{alert.message}</div>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
