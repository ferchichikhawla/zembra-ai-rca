import { useState, useEffect, useRef } from 'react';
import { fetchRawAlerts, fetchStats } from './api';

// ─── useRawAlerts ─────────────────────────────────────────────────────────────
export function useRawAlerts({
  severity, search, page, limit = 25,
  dateFrom = '', dateTo = '',
  refreshKey = 0,
}) {
  const [data, setData]       = useState([]);
  const [total, setTotal]     = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);

    const skip = (page - 1) * limit;
    fetchRawAlerts({ skip, limit, severity, search, dateFrom, dateTo })
      .then(result => {
        if (!alive) return;
        if (Array.isArray(result)) {
          setData(result);
          setTotal(result.length);
        } else {
          setData(result.items ?? result.alerts ?? []);
          setTotal(result.total ?? result.count ?? 0);
        }
      })
      .catch(err => { if (alive) setError(err.message); })
      .finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey, severity, search, page, limit, dateFrom, dateTo]);

  return { data, total, loading, error };
}

// ─── useStats ─────────────────────────────────────────────────────────────────
export function useStats({ refreshKey = 0 } = {}) {
  const [stats, setStats]     = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    fetchStats()
      .then(r  => { if (alive) setStats(r); })
      .catch(e => { if (alive) setError(e.message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey]);

  return { stats, loading, error };
}

// ─── useAlertStream ───────────────────────────────────────────────────────────
// Connects to SSE for toast notifications.
// Also polls every POLL_MS ms as a reliable fallback for table refresh.
const POLL_MS = 5000;

export function useAlertStream(onNewAlert) {
  const [connected, setConnected] = useState(false);
  const esRef       = useRef(null);
  const retryRef    = useRef(null);
  const pollRef     = useRef(null);
  const callbackRef = useRef(onNewAlert);
  callbackRef.current = onNewAlert;

  // Polling fallback — fires every POLL_MS regardless of SSE
  useEffect(() => {
    pollRef.current = setInterval(() => {
      // Trigger a silent refresh without alert data (no toast)
      callbackRef.current(null);
    }, POLL_MS);
    return () => clearInterval(pollRef.current);
  }, []);

  // SSE for real-time toast notification
  useEffect(() => {
    const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

    function connect() {
      esRef.current?.close();
      const es = new EventSource(`${BASE_URL}/api/events`);
      esRef.current = es;

      es.onopen = () => {
        setConnected(true);
        clearTimeout(retryRef.current);
      };

      es.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data);
          if (msg.type === 'new_alert' && msg.data) {
            // SSE received — immediate refresh + toast
            clearInterval(pollRef.current);
            callbackRef.current(msg.data);
            // Reset poll timer after SSE refresh
            pollRef.current = setInterval(() => {
              callbackRef.current(null);
            }, POLL_MS);
          }
        } catch { /* ignore heartbeats */ }
      };

      es.onerror = () => {
        setConnected(false);
        es.close();
        esRef.current = null;
        retryRef.current = setTimeout(connect, 5000);
      };
    }

    connect();
    return () => {
      clearTimeout(retryRef.current);
      esRef.current?.close();
    };
  }, []); // eslint-disable-line

  return { connected };
}
