import React, { useState, useEffect, useCallback } from 'react';
import {
  CheckCircle2, XCircle, RefreshCw, Cpu, AlertTriangle,
  ClipboardList, Zap, Info, MessageSquare, Tag, Shield,
} from 'lucide-react';

const BASE_URL = 'http://localhost:8000';

const ALL_LABELS = [
  'Crawl Timeout',
  'Anti-Bot Block',
  'Token Failure',
  'Target Error',
  'Parser Error',
  'Infra Failure',
];

const LABEL_COLORS = {
  'Crawl Timeout': { bg: '#fef9c3', color: '#854d0e' },
  'Anti-Bot Block': { bg: '#fee2e2', color: '#991b1b' },
  'Token Failure': { bg: '#fce7f3', color: '#9d174d' },
  'Target Error': { bg: '#ffedd5', color: '#9a3412' },
  'Parser Error': { bg: '#ede9fe', color: '#5b21b6' },
  'Infra Failure': { bg: '#e0f2fe', color: '#075985' },
};

/* ── Confidence tier badge ── */
function TierBadge({ tier, confidence }) {
  const cfg = {
    high: { bg: '#dcfce7', color: '#166534', label: '🟢 HIGH' },
    medium: { bg: '#fef9c3', color: '#854d0e', label: '🟡 MEDIUM' },
    low: { bg: '#fee2e2', color: '#991b1b', label: '🔴 LOW' },
  }[tier] || { bg: '#f3f4f6', color: '#6b7280', label: '—' };

  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      padding: '3px 10px', borderRadius: 20,
      background: cfg.bg, color: cfg.color,
      fontSize: '0.72rem', fontWeight: 700, letterSpacing: '0.02em',
    }}>
      {cfg.label} &nbsp;{confidence != null ? `${confidence}%` : ''}
    </span>
  );
}

/* ── Label pill ── */
function LabelPill({ label }) {
  const cfg = LABEL_COLORS[label] || { bg: '#f3f4f6', color: '#374151' };
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      padding: '3px 10px', borderRadius: 20,
      background: cfg.bg, color: cfg.color,
      fontSize: '0.72rem', fontWeight: 700,
    }}>
      <Tag size={11} /> {label}
    </span>
  );
}

/* ── Retrain status bar ── */
function RetrainBar({ status, onRetrain }) {
  const isRunning = status?.running;
  const lastResult = status?.last_result;
  const lastRun = status?.last_run;
  const [logsOpen, setLogsOpen] = useState(false);

  return (
    <div style={{
      background: 'linear-gradient(135deg, #1e1b4b 0%, #312e81 100%)',
      borderRadius: 12, padding: '18px 24px',
      display: 'flex', alignItems: 'center', justifyContent: 'space-between',
      gap: 16, color: '#e0e7ff', flexWrap: 'wrap',
      boxShadow: '0 4px 20px rgba(99,102,241,0.25)',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
        <div style={{
          width: 42, height: 42, borderRadius: 10,
          background: 'rgba(165,180,252,0.15)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <Cpu size={22} style={{ color: '#a5b4fc' }} />
        </div>
        <div>
          <div style={{ fontWeight: 800, fontSize: '1rem' }}>Retrain Model</div>
          <div style={{ fontSize: '0.75rem', color: '#a5b4fc', marginTop: 2 }}>
            {isRunning
              ? ' Entraînement en cours… Quelques minutes nécessaires.'
              : lastRun
                ? `Dernier run : ${new Date(lastRun).toLocaleString()} — ${lastResult?.success ? '✅ Succès' : '❌ Échec'}`
                : 'Aucune session d\'entraînement pour l\'instant.'}
          </div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        {lastResult && !isRunning && (
          <div style={{ position: 'relative' }}>
            <button
              onClick={() => setLogsOpen(!logsOpen)}
              style={{
                background: 'rgba(165,180,252,0.15)', border: '1px solid rgba(165,180,252,0.3)',
                color: '#a5b4fc', fontSize: '0.75rem', borderRadius: 6, padding: '5px 10px',
                cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 5,
              }}
            >
              <Info size={13} /> Logs
            </button>
            {logsOpen && (
              <pre style={{
                position: 'absolute', right: 0, bottom: '110%', zIndex: 200,
                width: 480, maxHeight: 220, overflowY: 'auto',
                background: '#0f0f1a', color: '#86efac',
                fontSize: '0.65rem', padding: 12, borderRadius: 8,
                whiteSpace: 'pre-wrap', wordBreak: 'break-all',
                boxShadow: '0 8px 30px rgba(0,0,0,0.5)',
              }}>
                {lastResult.stdout || lastResult.stderr || lastResult.error || '(no output)'}
              </pre>
            )}
          </div>
        )}

        <button
          onClick={onRetrain}
          disabled={isRunning}
          style={{
            display: 'flex', alignItems: 'center', gap: 8,
            padding: '9px 22px', borderRadius: 8, border: 'none',
            background: isRunning ? '#4338ca' : '#6366f1',
            color: '#fff', fontWeight: 700, fontSize: '0.85rem',
            cursor: isRunning ? 'not-allowed' : 'pointer',
            opacity: isRunning ? 0.7 : 1, transition: 'all 0.2s',
            boxShadow: isRunning ? 'none' : '0 2px 8px rgba(99,102,241,0.4)',
          }}
        >
          {isRunning
            ? <><RefreshCw size={14} style={{ animation: 'spin 1s linear infinite' }} />&nbsp;Entraînement…</>
            : <><Zap size={14} />&nbsp;Ré-entraîner</>}
        </button>
      </div>
    </div>
  );
}

/* ── Single alert card ── */
function AlertCard({ alert, onConfirm, onReject }) {
  const [selectedLabel, setSelectedLabel] = useState(alert.label);
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [rejecting, setRejecting] = useState(false);

  const handleConfirm = async () => {
    setConfirming(true);
    try { await onConfirm(alert.index, selectedLabel); }
    finally { setConfirming(false); }
  };

  const handleReject = async () => {
    setRejecting(true);
    try { await onReject(alert.index); }
    finally { setRejecting(false); }
  };

  const isLabelChanged = selectedLabel !== alert.label;

  // Raw message = message original de l'alerte
  const rawText = alert.raw_message || alert.message || '';
  const preview = rawText.slice(0, 240);
  const hasMore = rawText.length > 240;

  return (
    <div style={{
      background: '#fff', borderRadius: 12,
      border: `1px solid ${isLabelChanged ? '#fbbf24' : '#e5e7eb'}`,
      padding: '18px 22px',
      display: 'flex', flexDirection: 'column', gap: 14,
      boxShadow: isLabelChanged ? '0 0 0 2px rgba(251,191,36,0.2)' : '0 1px 4px rgba(0,0,0,0.05)',
      transition: 'box-shadow 0.2s, border-color 0.2s',
    }}>

      {/* ── Row 1: Confidence tier + source ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <TierBadge tier={alert.tier} confidence={alert.confidence} />
        <span style={{
          padding: '3px 10px', borderRadius: 20,
          background: '#eff6ff', color: '#1d4ed8',
          fontSize: '0.72rem', fontWeight: 700,
        }}>
          via {alert.source?.toUpperCase()}
        </span>
      </div>

      {/* ── Row 2: SBERT Prediction block ── */}
      <div style={{
        background: '#f8fafc', borderRadius: 8, padding: '10px 14px',
        borderLeft: '3px solid #6366f1',
        display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Shield size={13} style={{ color: '#6366f1', flexShrink: 0 }} />
          <span style={{ fontSize: '0.72rem', color: '#6b7280', fontWeight: 700 }}>
            SBERT prédit :
          </span>
          <LabelPill label={alert.label} />
        </div>
        {alert.exception && alert.exception !== 'Error' && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <span style={{ fontSize: '0.72rem', color: '#9ca3af' }}>Exception :</span>
            <span style={{
              fontFamily: 'monospace', fontSize: '0.72rem',
              background: '#f3f4f6', color: '#374151',
              padding: '2px 8px', borderRadius: 6,
            }}>
              {alert.exception}
            </span>
          </div>
        )}
      </div>

      {/* ── Row 3: Raw message ── */}
      <div>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 5,
          marginBottom: 6, color: '#9ca3af', fontSize: '0.72rem', fontWeight: 700,
        }}>
          <MessageSquare size={12} /> MESSAGE ORIGINAL
        </div>
        <div style={{
          background: '#0f172a', borderRadius: 8,
          padding: '10px 14px', fontFamily: 'monospace',
          fontSize: '0.75rem', color: '#94a3b8',
          lineHeight: 1.6, whiteSpace: 'pre-wrap', wordBreak: 'break-all',
        }}>
          {rawText}
        </div>
      </div>

      {/* ── Row 4: Label correction + action buttons ── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 10,
        flexWrap: 'wrap', paddingTop: 4,
        borderTop: '1px solid #f3f4f6',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1, minWidth: 260, flexWrap: 'wrap' }}>
          <span style={{ fontSize: '0.75rem', color: '#374151', fontWeight: 700 }}>
            Corriger le label :
          </span>
          <select
            value={selectedLabel}
            onChange={e => setSelectedLabel(e.target.value)}
            style={{
              padding: '6px 12px', borderRadius: 7,
              border: isLabelChanged ? '2px solid #f59e0b' : '1px solid #d1d5db',
              fontSize: '0.8rem', color: '#111827', background: '#fff',
              cursor: 'pointer', fontWeight: isLabelChanged ? 700 : 500,
              outline: 'none',
            }}
          >
            {ALL_LABELS.map(l => (
              <option key={l} value={l}>{l}</option>
            ))}
          </select>
          {isLabelChanged && (
            <span style={{
              fontSize: '0.7rem', color: '#f59e0b', fontWeight: 700,
              background: '#fffbeb', padding: '2px 8px', borderRadius: 20,
            }}>✎ Modifié</span>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8 }}>
          <button
            onClick={handleConfirm}
            disabled={confirming || rejecting}
            title={isLabelChanged ? `Confirmer avec le label corrigé : ${selectedLabel}` : 'Valider la prédiction IA'}
            style={{
              display: 'flex', alignItems: 'center', gap: 6,
              padding: '8px 18px', borderRadius: 7, border: 'none',
              background: isLabelChanged ? '#f59e0b' : '#10b981',
              color: '#fff', fontWeight: 700, fontSize: '0.8rem',
              cursor: confirming ? 'not-allowed' : 'pointer',
              opacity: confirming ? 0.6 : 1, transition: 'all 0.15s',
              boxShadow: `0 2px 6px ${isLabelChanged ? 'rgba(245,158,11,0.3)' : 'rgba(16,185,129,0.3)'}`,
            }}
          >
            {confirming
              ? <RefreshCw size={12} style={{ animation: 'spin 1s linear infinite' }} />
              : <CheckCircle2 size={14} />}
            {' '}{isLabelChanged ? 'Corriger & Valider' : 'Valider'}
          </button>

          <button
            onClick={handleReject}
            disabled={confirming || rejecting}
            title="Rejeter — supprimer de la liste en attente"
            style={{
              display: 'flex', alignItems: 'center', gap: 6,
              padding: '8px 16px', borderRadius: 7,
              border: '1px solid #fecaca', background: '#fff',
              color: '#ef4444', fontWeight: 600, fontSize: '0.8rem',
              cursor: rejecting ? 'not-allowed' : 'pointer',
              opacity: rejecting ? 0.6 : 1, transition: 'all 0.15s',
            }}
          >
            {rejecting
              ? <RefreshCw size={12} style={{ animation: 'spin 1s linear infinite' }} />
              : <XCircle size={14} />}
            {' '}Rejeter
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── Main Page ── */
export default function ModerationPage() {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retrainStatus, setRetrainStatus] = useState({ running: false, last_run: null, last_result: null });
  const [toast, setToast] = useState(null);
  const [filterTier, setFilterTier] = useState('all');
  const [confirmedCount, setConfirmedCount] = useState(0);

  const showToast = (msg, type = 'success') => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 4000);
  };

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${BASE_URL}/api/pending-alerts`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setAlerts(data.items || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadRetrainStatus = useCallback(async () => {
    try {
      const res = await fetch(`${BASE_URL}/api/retrain/status`);
      if (res.ok) setRetrainStatus(await res.json());
    } catch (_) { }
  }, []);

  useEffect(() => {
    loadAlerts();
    loadRetrainStatus();
  }, [loadAlerts, loadRetrainStatus]);

  // Poll retrain status every 5s while running
  useEffect(() => {
    if (!retrainStatus.running) return;
    const iv = setInterval(loadRetrainStatus, 5000);
    return () => clearInterval(iv);
  }, [retrainStatus.running, loadRetrainStatus]);

  const handleConfirm = async (index, finalLabel) => {
    try {
      const res = await fetch(`${BASE_URL}/api/pending-alerts/confirm`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ index, final_label: finalLabel }),
      });
      if (!res.ok) { const e = await res.json(); throw new Error(e.detail || 'Erreur'); }
      setAlerts(prev => prev.filter(a => a.index !== index));
      setConfirmedCount(c => c + 1);
      showToast(`✅ Label "${finalLabel}" validé et ajouté au dataset.`);
    } catch (e) {
      showToast(`❌ Erreur : ${e.message}`, 'error');
    }
  };

  const handleReject = async (index) => {
    try {
      const res = await fetch(`${BASE_URL}/api/pending-alerts/${index}`, { method: 'DELETE' });
      if (!res.ok) { const e = await res.json(); throw new Error(e.detail || 'Erreur'); }
      setAlerts(prev => prev.filter(a => a.index !== index));
      showToast('🗑️ Alerte rejetée et supprimée.');
    } catch (e) {
      showToast(`❌ Erreur : ${e.message}`, 'error');
    }
  };

  const handleRetrain = async () => {
    try {
      const res = await fetch(`${BASE_URL}/api/retrain`, { method: 'POST' });
      if (!res.ok) { const e = await res.json(); throw new Error(e.detail || 'Échec'); }
      setRetrainStatus(s => ({ ...s, running: true }));
      setConfirmedCount(0);
      showToast('🚀 Ré-entraînement lancé en arrière-plan !');
    } catch (e) {
      showToast(` ${e.message}`, 'error');
    }
  };

  const filteredAlerts = filterTier === 'all' ? alerts : alerts.filter(a => a.tier === filterTier);
  const tierCounts = {
    all: alerts.length,
    high: alerts.filter(a => a.tier === 'high').length,
    medium: alerts.filter(a => a.tier === 'medium').length,
    low: alerts.filter(a => a.tier === 'low').length,
  };

  return (
    <div style={{
      background: '#f8fafc', minHeight: '100%',
      padding: '28px 32px', fontFamily: 'inherit',
      display: 'flex', flexDirection: 'column', gap: 20,
      position: 'relative',
    }}>
      {/* Toast notification */}
      {toast && (
        <div style={{
          position: 'fixed', top: 24, right: 24, zIndex: 9999,
          padding: '13px 22px', borderRadius: 10,
          background: toast.type === 'error' ? '#fee2e2' : '#dcfce7',
          color: toast.type === 'error' ? '#991b1b' : '#166534',
          fontWeight: 600, fontSize: '0.85rem',
          boxShadow: '0 6px 24px rgba(0,0,0,0.15)',
          animation: 'slideIn 0.3s ease', maxWidth: 440,
        }}>
          {toast.msg}
        </div>
      )}

      {/* ── Header ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '1.5rem', fontWeight: 800, color: '#111827', display: 'flex', alignItems: 'center', gap: 10 }}>
            Modération des Alertes
          </h1>
          <p style={{ margin: '5px 0 0', color: '#6b7280', fontSize: '0.85rem' }}>
            Alertes en attente de validation
          </p>
        </div>
        <button onClick={loadAlerts} style={{
          display: 'flex', alignItems: 'center', gap: 6,
          padding: '8px 16px', borderRadius: 8, border: '1px solid #e5e7eb',
          background: '#fff', color: '#374151', fontSize: '0.8rem',
          cursor: 'pointer', fontWeight: 600,
        }}>
          <RefreshCw size={13} /> Rafraîchir
        </button>
      </div>

      {/* ── Retrain bar ── */}
      <RetrainBar status={retrainStatus} onRetrain={handleRetrain} />

      {/* ── Confirmed count banner ── */}
      {confirmedCount > 0 && (
        <div style={{
          background: 'linear-gradient(90deg, #ecfdf5, #d1fae5)',
          border: '1px solid #6ee7b7', borderRadius: 10,
          padding: '12px 20px', display: 'flex', alignItems: 'center', gap: 12,
          color: '#065f46', fontSize: '0.85rem', fontWeight: 600, flexWrap: 'wrap',
        }}>
          <CheckCircle2 size={18} />
          <span>
            <strong>{confirmedCount}</strong> alerte{confirmedCount > 1 ? 's' : ''} validée{confirmedCount > 1 ? 's' : ''} cette session.
            {' '}
            {confirmedCount >= 5
              ? '✨ Vous pouvez ré-entraîner le modèle maintenant.'
              : `Validez encore ${5 - confirmedCount} alerte${5 - confirmedCount > 1 ? 's' : ''} avant de ré-entraîner.`}
          </span>
          {confirmedCount >= 5 && !retrainStatus.running && (
            <button onClick={handleRetrain} style={{
              marginLeft: 'auto', padding: '7px 16px', borderRadius: 7, border: 'none',
              background: '#059669', color: '#fff', fontWeight: 700, fontSize: '0.8rem',
              cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 6,
              boxShadow: '0 2px 8px rgba(5,150,105,0.3)',
            }}>
              <Zap size={13} /> Ré-entraîner maintenant
            </button>
          )}
        </div>
      )}

      {/* ── Filter tabs ── */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {[
          { key: 'all', label: 'Toutes', color: '#6b7280' },
          { key: 'low', label: '🔴 Faible < 40%', color: '#dc2626' },
          { key: 'medium', label: '🟡 Moyenne 40–70%', color: '#d97706' },
          { key: 'high', label: '🟢 Haute ≥ 70%', color: '#059669' },
        ].map(({ key, label, color }) => (
          <button key={key} onClick={() => setFilterTier(key)} style={{
            padding: '6px 16px', borderRadius: 20,
            border: filterTier === key ? `2px solid ${color}` : '1px solid #e5e7eb',
            background: filterTier === key ? `${color}18` : '#fff',
            color: filterTier === key ? color : '#6b7280',
            fontSize: '0.78rem', fontWeight: 600, cursor: 'pointer',
            transition: 'all 0.15s',
          }}>
            {label}{' '}
            <span style={{
              marginLeft: 4, padding: '1px 7px', borderRadius: 10,
              background: filterTier === key ? color : '#e5e7eb',
              color: filterTier === key ? '#fff' : '#374151',
              fontSize: '0.68rem', fontWeight: 700,
            }}>
              {tierCounts[key]}
            </span>
          </button>
        ))}
      </div>

      {/* ── Content ── */}
      {loading ? (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '60px 0', color: '#9ca3af', gap: 10 }}>
          <RefreshCw size={20} style={{ animation: 'spin 1s linear infinite' }} />
          Chargement des alertes en attente…
        </div>
      ) : error ? (
        <div style={{
          background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 10,
          padding: '16px 20px', color: '#dc2626', fontSize: '0.85rem',
          display: 'flex', alignItems: 'center', gap: 10,
        }}>
          <AlertTriangle size={18} /> Erreur : {error}
        </div>
      ) : filteredAlerts.length === 0 ? (
        <div style={{
          background: '#fff', border: '1px solid #e5e7eb', borderRadius: 12,
          padding: '60px 20px', textAlign: 'center', color: '#9ca3af',
        }}>
          <CheckCircle2 size={48} style={{ color: '#10b981', marginBottom: 14 }} />
          <div style={{ fontWeight: 800, fontSize: '1.1rem', color: '#374151', marginBottom: 6 }}>
            {filterTier === 'all' ? 'Aucune alerte en attente !' : `Aucune alerte de confiance "${filterTier}".`}
          </div>
          <div style={{ fontSize: '0.82rem' }}>
            {filterTier === 'all' && 'Toutes les prédictions sont validées. 🎉'}
          </div>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ fontSize: '0.78rem', color: '#9ca3af', fontWeight: 500, padding: '0 2px' }}>
            {filteredAlerts.length} alerte{filteredAlerts.length > 1 ? 's' : ''} à valider
          </div>
          {filteredAlerts.map(alert => (
            <AlertCard key={alert.index} alert={alert} onConfirm={handleConfirm} onReject={handleReject} />
          ))}
        </div>
      )}

      <style>{`
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes slideIn { from { opacity: 0; transform: translateX(20px); } to { opacity: 1; transform: translateX(0); } }
      `}</style>
    </div>
  );
}
