import { Link } from 'react-router-dom';
import { ArrowLeft, Layers } from 'lucide-react';
import Navbar from '../components/Navbar.jsx';
import Footer from '../components/Footer.jsx';

export default function WorkspacePlaceholder({ title, description, levelLabel }) {
  return (
    <div className="app-shell">
      <Navbar />
      <main className="container placeholder-main">
        <section className="card placeholder-card">
          <span className="hero-badge">
            <Layers size={14} />
            <span>{levelLabel}</span>
          </span>
          <h1 className="placeholder-title">{title}</h1>
          <p className="placeholder-description">{description}</p>
          <div className="hero-actions">
            <Link to="/" className="btn btn-primary">
              <ArrowLeft size={16} />
              Back to Landing Page
            </Link>
          </div>
        </section>
      </main>
      <Footer />
    </div>
  );
}
