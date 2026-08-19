const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

async function apiFetch(path, options = {}) {
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

/**
 * Fetch raw alerts with optional filters and pagination.
 */
export async function fetchRawAlerts({ skip = 0, limit = 25, severity = '', search = '', dateFrom = '', dateTo = '' } = {}) {
  const qs = new URLSearchParams({ limit, offset: skip });
  if (severity) qs.append('severity', severity);
  if (search)   qs.append('search', search);
  if (dateFrom) qs.append('date_from', dateFrom);
  if (dateTo)   qs.append('date_to', dateTo);
  return apiFetch(`/api/raw-alerts?${qs}`);
}

/**
 * Fetch a single alert by id.
 */
export async function fetchAlert(id) {
  return apiFetch(`/api/raw-alerts/${id}`);
}

/**
 * Fetch summary statistics.
 */
export async function fetchStats() {
  return apiFetch('/api/raw-alerts/stats');
}

/**
 * Register a new administrator.
 */
export async function apiRegister(username, password) {
  return apiFetch('/api/auth/register', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  });
}

/**
 * Log in an administrator.
 */
export async function apiLogin(username, password) {
  return apiFetch('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  });
}

/**
 * Log in an administrator with Google.
 */
export async function apiGoogleLogin(email, name = '') {
  return apiFetch('/api/auth/google-login', {
    method: 'POST',
    body: JSON.stringify({ email, name }),
  });
}
