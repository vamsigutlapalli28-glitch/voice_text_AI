import { Suspense, lazy, useEffect, useState } from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import {
  AudioLines,
  Cloud,
  FileAudio,
  History,
  Home,
  LayoutDashboard,
  LogOut,
  Mic,
  Settings,
  ShieldCheck,
  Stethoscope,
  User,
  Users,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import { fetchHealth } from '../services/api.js';

const Scene3DBackground = lazy(() => import('./3d/Scene3DBackground.jsx'));

const SIDEBAR_LINKS = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/consultations', label: 'Consultations', icon: Stethoscope, doctorOnly: true },
  { to: '/patient-portal', label: 'Patient Portal', icon: ShieldCheck },
  { to: '/assistant', label: 'Voice Assistant', icon: Users },
  { to: '/transcribe', label: 'Audio-to-Text', icon: FileAudio },
  { to: '/live', label: 'Live Microphone', icon: Mic },
  { to: '/history', label: 'History', icon: History },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export default function DashboardLayout({ title, subtitle, actions, children }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(false);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((data) => {
        if (active) {
          setHealth(data);
          setHealthError(false);
        }
      })
      .catch(() => {
        if (active) {
          setHealth(null);
          setHealthError(true);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="workspace-shell">
      <Suspense fallback={null}>
        <Scene3DBackground />
      </Suspense>
      <aside className="workspace-sidebar" aria-label="Workspace navigation">
        <div className="workspace-sidebar-top">
          <Link to="/" className="navbar-brand">
            <span className="navbar-logo-badge" aria-hidden="true">
              <AudioLines size={20} />
            </span>
            <span>VoiceText AI</span>
          </Link>

          <nav className="workspace-nav">
            {SIDEBAR_LINKS.filter((item) => !(item.doctorOnly && user?.role === 'patient')).map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `workspace-nav-link ${isActive ? 'active' : ''}`
                  }
                >
                  <Icon size={18} />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </nav>
        </div>

        <div className="workspace-sidebar-footer">
          {user && (
            <div className="user-pill-card">
              <div className="user-pill-row">
                <User size={15} className="accent-icon" />
                <span className="user-pill-name">{user.name}</span>
              </div>
              <span className="user-pill-email">{user.email}</span>
            </div>
          )}

          <div className="backend-status-card">
            <div className="backend-status-row">
              <Cloud size={15} />
              <span>
                {health
                  ? 'Backend Online'
                  : healthError
                    ? 'Backend Offline'
                    : 'Checking API...'}
              </span>
            </div>
            {health && (
              <p className="backend-status-meta">
                Transcribe: <code>{health.default_model}</code>
                <br />
                Text AI: <code>{health.text_model || 'gemini-3.8-flash'}</code>
                <br />
                Gemini Key: {health.gemini_configured ? 'Configured' : 'Not Configured'}
              </p>
            )}
          </div>

          <div className="sidebar-footer-actions">
            <Link to="/" className="workspace-back-link">
              <Home size={16} />
              <span>Home</span>
            </Link>
            <button type="button" className="workspace-back-link workspace-logout-btn" onClick={handleLogout}>
              <LogOut size={16} />
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      </aside>

      <div className="workspace-main">
        <header className="workspace-header">
          <div>
            <h1 className="workspace-title">{title}</h1>
            {subtitle && <p className="workspace-subtitle">{subtitle}</p>}
          </div>
          {actions && <div className="workspace-header-actions">{actions}</div>}
        </header>

        <div className="workspace-content">{children}</div>
      </div>
    </div>
  );
}
