import { Suspense, lazy, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, AudioLines, Loader2, LogIn } from 'lucide-react';
import Navbar from '../components/Navbar.jsx';
import Footer from '../components/Footer.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { extractApiErrorMessage } from '../services/api.js';

const Scene3DBackground = lazy(() => import('../components/3d/Scene3DBackground.jsx'));

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectTo = location.state?.from?.pathname || '/dashboard';

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (submitting) return;
    setError('');
    if (!email.trim() || !password) {
      setError('Please enter both your email and password.');
      return;
    }
    setSubmitting(true);
    try {
      await login({ email: email.trim(), password });
      navigate(redirectTo, { replace: true });
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="app-shell">
      <Suspense fallback={null}>
        <Scene3DBackground />
      </Suspense>
      <Navbar />
      <main className="container auth-main">
        <Tilt3DCard as="section" className="auth-card" intensity={4} aria-label="Sign in form">
          <div className="auth-header">
            <span className="navbar-logo-badge" aria-hidden="true">
              <AudioLines size={20} />
            </span>
            <h1>Sign In to VoiceText AI</h1>
            <p>Access your dashboard, audio transcription tools, and saved transcript history.</p>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            <div className="form-field">
              <label htmlFor="login-email">Email Address</label>
              <input
                id="login-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="form-control"
              />
            </div>

            <div className="form-field">
              <label htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                className="form-control"
              />
            </div>

            {error && (
              <div className="alert-error" role="alert">
                <AlertCircle size={18} />
                <span>{error}</span>
              </div>
            )}

            <button type="submit" className="btn btn-primary btn-full" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 size={18} className="spin" />
                  Signing In...
                </>
              ) : (
                <>
                  <LogIn size={18} />
                  Sign In
                </>
              )}
            </button>
          </form>

          <p className="auth-footer-link">
            Don&apos;t have an account? <Link to="/register">Create one</Link>
          </p>
        </Tilt3DCard>
      </main>
      <Footer />
    </div>
  );
}
