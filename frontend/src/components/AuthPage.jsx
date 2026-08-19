import React, { useState } from 'react';
import logoImg from '../assets/zembra.png';
import { apiLogin, apiRegister, apiGoogleLogin } from '../api';
import './AuthPage.css';

export default function AuthPage({ onAuthSuccess }) {
  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  // Simulated Google Auth Modal state
  const [showGoogleModal, setShowGoogleModal] = useState(false);
  const [googleEmail, setGoogleEmail] = useState('kaoula@zembratech.com');
  const [googleName, setGoogleName] = useState('Kaoula');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    if (!email || !password) {
      setError('Please fill in all fields.');
      setLoading(false);
      return;
    }

    if (!isLogin && password !== confirmPassword) {
      setError('Passwords do not match.');
      setLoading(false);
      return;
    }

    try {
      if (isLogin) {
        const data = await apiLogin(email, password);
        if (data.status === 'success') {
          onAuthSuccess(data.user, data.token);
        }
      } else {
        const data = await apiRegister(email, password);
        if (data.status === 'success') {
          // Auto login after sign up
          const loginData = await apiLogin(email, password);
          if (loginData.status === 'success') {
            onAuthSuccess(loginData.user, loginData.token);
          }
        }
      }
    } catch (err) {
      setError(err.message || 'Authentication failed. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    setShowGoogleModal(false);

    try {
      const data = await apiGoogleLogin(googleEmail, googleName);
      if (data.status === 'success') {
        onAuthSuccess(data.user, data.token);
      }
    } catch (err) {
      setError(err.message || 'Google Authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-container">
      {/* Animated 3D Floating Orbs */}
      <div className="floating-blob blob-blue-1"></div>
      <div className="floating-blob blob-blue-2"></div>
      <div className="floating-blob blob-blue-3"></div>

      {/* Main Glassmorphism Auth Card */}
      <div className="auth-card">
        <div className="auth-logo-section">
          <img src={logoImg} alt="Zembra Logo" className="auth-logo-img" />
          <h2 className="auth-logo-text">Zembra<span>Monitor</span></h2>
        </div>

        <h1 className="auth-title">
          {isLogin ? 'Login in to your account' : 'Create your admin account'}
        </h1>

        {error && <div className="auth-error-message">{error}</div>}

        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <input
              type="email"
              placeholder="Email / Username"
              className="auth-input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="form-group">
            <input
              type="password"
              placeholder="Password"
              className="auth-input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          {!isLogin && (
            <div className="form-group animate-slide-down">
              <input
                type="password"
                placeholder="Confirm Password"
                className="auth-input"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                required={!isLogin}
              />
            </div>
          )}

          <button type="submit" className="auth-submit-btn" disabled={loading}>
            {loading ? 'Please wait...' : 'Continue'}
          </button>
        </form>

        <div className="auth-divider">
          <span>or</span>
        </div>

        {/* Mock Google Login button */}
        <button
          type="button"
          onClick={() => setShowGoogleModal(true)}
          className="google-signin-btn"
          disabled={loading}
        >
          <svg className="google-icon" viewBox="0 0 24 24" width="18" height="18">
            <path
              fill="#4285F4"
              d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
            />
            <path
              fill="#34A853"
              d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
            />
            <path
              fill="#FBBC05"
              d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
            />
            <path
              fill="#EA4335"
              d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
            />
          </svg>
          <span>Continue with Google</span>
        </button>

        <div className="auth-toggle">
          {isLogin ? (
            <p>
              Don't have an account?{' '}
              <span onClick={() => { setIsLogin(false); setError(''); }}>Sign Up</span>
            </p>
          ) : (
            <p>
              Already have an account?{' '}
              <span onClick={() => { setIsLogin(true); setError(''); }}>Sign In</span>
            </p>
          )}
        </div>
      </div>

      {/* Simulated Google Authentication popup modal */}
      {showGoogleModal && (
        <div className="google-modal-overlay">
          <div className="google-modal-card">
            <div className="google-modal-header">
              <svg viewBox="0 0 24 24" width="24" height="24">
                <path
                  fill="#4285F4"
                  d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                />
                <path
                  fill="#34A853"
                  d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                />
                <path
                  fill="#EA4335"
                  d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                />
              </svg>
              <h3>Sign in with Google</h3>
            </div>
            <p className="google-modal-desc">
              Choose or enter an email to authenticate with Google.
            </p>
            <form onSubmit={handleGoogleSubmit} className="google-modal-form">
              <div className="google-modal-field">
                <label>Name</label>
                <input
                  type="text"
                  className="google-modal-input"
                  value={googleName}
                  onChange={(e) => setGoogleName(e.target.value)}
                  required
                />
              </div>
              <div className="google-modal-field">
                <label>Email Address</label>
                <input
                  type="email"
                  className="google-modal-input"
                  value={googleEmail}
                  onChange={(e) => setGoogleEmail(e.target.value)}
                  required
                />
              </div>
              <div className="google-modal-actions">
                <button
                  type="button"
                  onClick={() => setShowGoogleModal(false)}
                  className="google-modal-cancel"
                >
                  Cancel
                </button>
                <button type="submit" className="google-modal-confirm">
                  Next
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
