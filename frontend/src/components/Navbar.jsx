import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AudioLines, LogOut, Menu, Mic, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';

const NAV_ITEMS = [
  { label: 'Features', href: '/#features' },
  { label: 'Demo', href: '/#demo' },
  { label: 'Languages', href: '/#languages' },
  { label: 'How It Works', href: '/#how-it-works' },
  { label: 'FAQ', href: '/#faq' },
];

export default function Navbar() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { isAuthenticated, user, logout } = useAuth();

  const closeMenu = () => setMobileOpen(false);

  const handleLogout = async () => {
    closeMenu();
    await logout();
    navigate('/', { replace: true });
  };

  return (
    <header className="navbar">
      <div className="container navbar-inner">
        <Link to="/" className="navbar-brand" onClick={closeMenu}>
          <span className="navbar-logo-badge" aria-hidden="true">
            <AudioLines size={20} />
          </span>
          <span>VoiceText AI</span>
        </Link>

        <nav className="navbar-links" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => (
            <a key={item.href} href={item.href} className="navbar-link">
              {item.label}
            </a>
          ))}
          <Link
            to="/dashboard"
            className={`navbar-link ${location.pathname === '/dashboard' ? 'active' : ''}`}
          >
            Dashboard
          </Link>
        </nav>

        <div className="navbar-actions">
          {isAuthenticated ? (
            <>
              <span className="navbar-user-chip">{user?.name}</span>
              <Link to="/dashboard" className="btn btn-primary btn-sm">
                <Mic size={16} />
                Open Studio
              </Link>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleLogout}>
                <LogOut size={15} />
                Sign Out
              </button>
            </>
          ) : (
            <>
              <Link to="/login" className="btn btn-secondary btn-sm">
                Sign In
              </Link>
              <Link to="/register" className="btn btn-primary btn-sm">
                <Mic size={16} />
                Start Transcribing
              </Link>
            </>
          )}
        </div>

        <button
          type="button"
          className="navbar-toggle"
          aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={mobileOpen}
          onClick={() => setMobileOpen((prev) => !prev)}
        >
          {mobileOpen ? <X size={22} /> : <Menu size={22} />}
        </button>
      </div>

      {mobileOpen && (
        <div className="navbar-mobile-drawer" role="dialog" aria-label="Mobile navigation">
          <div className="container navbar-mobile-inner">
            {NAV_ITEMS.map((item) => (
              <a
                key={item.href}
                href={item.href}
                className="navbar-mobile-link"
                onClick={closeMenu}
              >
                {item.label}
              </a>
            ))}
            <Link to="/dashboard" className="navbar-mobile-link" onClick={closeMenu}>
              Dashboard
            </Link>
            <div className="navbar-mobile-actions">
              {isAuthenticated ? (
                <>
                  <Link to="/dashboard" className="btn btn-primary" onClick={closeMenu}>
                    <Mic size={16} />
                    Open Studio
                  </Link>
                  <button type="button" className="btn btn-secondary" onClick={handleLogout}>
                    <LogOut size={16} />
                    Sign Out
                  </button>
                </>
              ) : (
                <>
                  <Link to="/login" className="btn btn-secondary" onClick={closeMenu}>
                    Sign In
                  </Link>
                  <Link to="/register" className="btn btn-primary" onClick={closeMenu}>
                    <Mic size={16} />
                    Start Transcribing
                  </Link>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </header>
  );
}
