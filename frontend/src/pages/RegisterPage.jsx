import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, AudioLines, CheckCircle2, Loader2, UserPlus } from 'lucide-react';
import Navbar from '../components/Navbar.jsx';
import Footer from '../components/Footer.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { extractApiErrorMessage } from '../services/api.js';

const Scene3DBackground = lazy(() => import('../components/3d/Scene3DBackground.jsx'));

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const redirectTimerRef = useRef(null);

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('doctor');
  const [specialty, setSpecialty] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  useEffect(() => {
    return () => {
      if (redirectTimerRef.current) {
        clearTimeout(redirectTimerRef.current);
      }
    };
  }, []);

  const validateForm = () => {
    const trimmedName = name.trim();
    const trimmedEmail = email.trim();

    if (trimmedName.length < 2) {
      return 'Please enter your full name (at least 2 characters).';
    }
    if (!EMAIL_PATTERN.test(trimmedEmail)) {
      return 'Please enter a valid email address.';
    }
    if (password.length < 8) {
      return 'Password must be at least 8 characters long.';
    }
    if (password !== confirmPassword) {
      return 'Passwords do not match.';
    }
    return '';
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (submitting) return;

    setError('');
    setSuccessMessage('');

    const validationError = validateForm();
    if (validationError) {
      setError(validationError);
      return;
    }

    setSubmitting(true);
    try {
      await register({
        name: name.trim(),
        email: email.trim(),
        password,
        role,
        specialty: role === 'doctor' ? specialty.trim() || null : null,
      });
      setSuccessMessage('Account created successfully! Redirecting to your dashboard...');
      redirectTimerRef.current = setTimeout(() => {
        navigate('/dashboard', { replace: true });
      }, 600);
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
        <Tilt3DCard as="section" className="auth-card" intensity={4} aria-label="Create account form">
          <div className="auth-header">
            <span className="navbar-logo-badge" aria-hidden="true">
              <AudioLines size={20} />
            </span>
            <h1>Create Your VoiceText AI Account</h1>
            <p>Start transcribing multilingual speech and managing your saved transcripts.</p>
          </div>

          <form className="auth-form" onSubmit={handleSubmit} noValidate>
            <div className="form-field">
              <label htmlFor="reg-name">Full Name</label>
              <input
                id="reg-name"
                type="text"
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Asha Rao"
                className="form-control"
              />
            </div>

            <div className="form-field">
              <label htmlFor="reg-email">Email Address</label>
              <input
                id="reg-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="form-control"
              />
            </div>

            <div className="form-field">
              <label htmlFor="reg-role">Account Role</label>
              <select
                id="reg-role"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="form-control"
              >
                <option value="doctor">Doctor / Clinician</option>
                <option value="patient">Patient (Portal Access)</option>
              </select>
            </div>

            {role === 'doctor' && (
              <div className="form-field">
                <label htmlFor="reg-specialty">Medical Specialty (Optional)</label>
                <input
                  id="reg-specialty"
                  type="text"
                  value={specialty}
                  onChange={(e) => setSpecialty(e.target.value)}
                  placeholder="e.g. General Medicine, Pediatrics"
                  className="form-control"
                />
              </div>
            )}

            <div className="form-field">
              <label htmlFor="reg-password">Password (min 8 characters)</label>
              <input
                id="reg-password"
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Create a strong password"
                className="form-control"
              />
            </div>

            <div className="form-field">
              <label htmlFor="reg-confirm">Confirm Password</label>
              <input
                id="reg-confirm"
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Repeat your password"
                className="form-control"
              />
            </div>

            {error && (
              <div className="alert-error" role="alert">
                <AlertCircle size={18} />
                <span>{error}</span>
              </div>
            )}

            {successMessage && (
              <div className="alert-success" role="status">
                <CheckCircle2 size={18} />
                <span>{successMessage}</span>
              </div>
            )}

            <button type="submit" className="btn btn-primary btn-full" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 size={18} className="spin" />
                  Creating Account...
                </>
              ) : (
                <>
                  <UserPlus size={18} />
                  Create Account
                </>
              )}
            </button>
          </form>

          <p className="auth-footer-link">
            Already have an account? <Link to="/login">Sign in</Link>
          </p>
        </Tilt3DCard>
      </main>
      <Footer />
    </div>
  );
}
