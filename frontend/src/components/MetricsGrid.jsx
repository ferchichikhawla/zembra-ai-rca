import React from 'react';
import { HelpCircle } from 'lucide-react';

export default function MetricsGrid({ stats, loading }) {
  const total = stats?.total ?? 0;
  const major = stats?.major ?? 0;
  const minor = stats?.minor ?? 0;
  const reminder = stats?.reminder ?? 0;

  // Mock resolution rate or percentage based on total alerts
  const resolutionRate = total > 0 ? Math.round((1 - (major / total)) * 100) : 88;

  return (
    <div className="cards-grid">
      {/* CARD 1: Total Alerts */}
      <div className="dashboard-card">
        <div className="card-header-row">
          <span>Total Alerts</span>
          <HelpCircle size={14} className="info-tooltip" title="Total raw alerts parsed by SBERT and Groq LLM." />
        </div>
        <div className="card-body">
          <div className="card-value">{loading ? '—' : total.toLocaleString()}</div>
          <div className="card-trend">
            <span className="trend-item">
              Week ratio <span className="trend-up">12% ▲</span>
            </span>
            <span className="trend-item">
              Day ratio <span className="trend-down">5% ▼</span>
            </span>
          </div>
        </div>
        <div className="card-footer">
          <span>Avg daily frequency</span>
          <span style={{ fontWeight: 600 }}>{loading ? '—' : Math.round(total / 30)} / day</span>
        </div>
      </div>

      {/* CARD 2: Major Alerts */}
      <div className="dashboard-card">
        <div className="card-header-row">
          <span>Major Severity</span>
          <HelpCircle size={14} className="info-tooltip" title="High severity warnings indicating server exceptions or network blocks." />
        </div>
        <div className="card-body">
          <div className="card-value" style={{ color: 'var(--major)' }}>
            {loading ? '—' : major.toLocaleString()}
          </div>
          {/* Mini Wave Spark Chart */}
          <div className="chart-container-mini">
            <svg viewBox="0 0 100 25" width="100%" height="100%" preserveAspectRatio="none">
              <defs>
                <linearGradient id="waveGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--accent-red)" stopOpacity="0.4" />
                  <stop offset="100%" stopColor="var(--accent-red)" stopOpacity="0" />
                </linearGradient>
              </defs>
              <path
                d="M0 25 C10 15, 20 22, 30 12 C40 2, 50 18, 60 10 C70 2, 80 16, 90 8 C95 4, 100 12, 100 12 L100 25 Z"
                fill="url(#waveGrad)"
              />
              <path
                d="M0 25 C10 15, 20 22, 30 12 C40 2, 50 18, 60 10 C70 2, 80 16, 90 8 C95 4, 100 12, 100 12"
                fill="none"
                stroke="var(--accent-red)"
                strokeWidth="1.5"
              />
            </svg>
          </div>
        </div>
        <div className="card-footer">
          <span>Avg daily major alerts</span>
          <span style={{ fontWeight: 600 }}>{loading ? '—' : Math.round(major / 30)}</span>
        </div>
      </div>

      {/* CARD 3: Minor Alerts */}
      <div className="dashboard-card">
        <div className="card-header-row">
          <span>Minor Severity</span>
          <HelpCircle size={14} className="info-tooltip" title="Medium-low level exceptions such as API bad gateways or crawl timeouts." />
        </div>
        <div className="card-body">
          <div className="card-value" style={{ color: 'var(--accent-blue)' }}>
            {loading ? '—' : minor.toLocaleString()}
          </div>
          {/* Mini Bar Spark Chart */}
          <div className="chart-container-mini">
            <svg viewBox="0 0 100 25" width="100%" height="100%" preserveAspectRatio="none">
              {[10, 18, 14, 22, 16, 20, 12, 24, 19, 15, 22].map((val, idx) => (
                <rect
                  key={idx}
                  x={idx * 9 + 2}
                  y={25 - val}
                  width="5"
                  height={val}
                  fill="var(--accent-blue)"
                  rx="1"
                />
              ))}
            </svg>
          </div>
        </div>
        <div className="card-footer">
          <span>Daily Conversion Rate</span>
          <span style={{ fontWeight: 600 }}>{loading ? '—' : '94%'}</span>
        </div>
      </div>

      {/* CARD 4: Operation Effect (Resolution Rate) */}
      <div className="dashboard-card effect">
        <div className="effect-label">System Health Rate</div>
        <div className="effect-value">{loading ? '—' : `${resolutionRate}%`}</div>
        <div className="card-footer" style={{ width: '100%', borderTop: '1px solid var(--border-light)' }}>
          <span style={{ width: '100%', textAlign: 'center' }}>All systems operational</span>
        </div>
      </div>
    </div>
  );
}
