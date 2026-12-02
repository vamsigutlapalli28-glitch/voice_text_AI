import { Link } from 'react-router-dom';
import { AudioLines, Cloud, Lock, ShieldCheck } from 'lucide-react';

export default function Footer() {
  const year = new Date().getFullYear();

  return (
    <footer className="footer">
      <div className="container">
        <div className="footer-grid">
          <div className="footer-brand-col">
            <Link to="/" className="navbar-brand">
              <span className="navbar-logo-badge" aria-hidden="true">
                <AudioLines size={20} />
              </span>
              <span>VoiceText AI</span>
            </Link>
            <p className="footer-tagline">
              Accurate, intelligent and multilingual online AI speech-to-text platform built to
              turn meetings, interviews, and voice notes into actionable text.
            </p>
            <div className="footer-trust-pills">
              <span className="trust-pill">
                <Cloud size={14} /> Online AI Only
              </span>
              <span className="trust-pill">
                <Lock size={14} /> Backend Key Isolation
              </span>
              <span className="trust-pill">
                <ShieldCheck size={14} /> Auto Temp Cleanup
              </span>
            </div>
          </div>

          <div className="footer-col">
            <h3 className="footer-heading">Platform</h3>
            <ul className="footer-list">
              <li>
                <a href="/#features">Main Features</a>
              </li>
              <li>
                <a href="/#demo">Workflow Preview</a>
              </li>
              <li>
                <a href="/#languages">Supported Languages</a>
              </li>
              <li>
                <a href="/#how-it-works">How It Works</a>
              </li>
            </ul>
          </div>

          <div className="footer-col">
            <h3 className="footer-heading">Workspace</h3>
            <ul className="footer-list">
              <li>
                <Link to="/dashboard">User Dashboard</Link>
              </li>
              <li>
                <Link to="/transcribe">Audio Upload</Link>
              </li>
              <li>
                <Link to="/live">Live Microphone</Link>
              </li>
              <li>
                <Link to="/history">Transcript History</Link>
              </li>
            </ul>
          </div>

          <div className="footer-col">
            <h3 className="footer-heading">Account &amp; Help</h3>
            <ul className="footer-list">
              <li>
                <Link to="/login">Sign In</Link>
              </li>
              <li>
                <Link to="/register">Create Account</Link>
              </li>
              <li>
                <a href="/#why-voicetext">Why VoiceText AI</a>
              </li>
              <li>
                <a href="/#faq">FAQ</a>
              </li>
            </ul>
          </div>
        </div>

        <div className="footer-bottom">
          <p>&copy; {year} VoiceText AI. All rights reserved.</p>
          <p className="footer-note">
            Powered exclusively by online AI transcription APIs. No local speech models used.
          </p>
        </div>
      </div>
    </footer>
  );
}
