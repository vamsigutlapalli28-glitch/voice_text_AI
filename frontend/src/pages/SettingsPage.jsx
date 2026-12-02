import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Loader2, LogOut, Save, Settings } from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import { buildSpeechLanguageOptions } from '../constants/languages.js';
import { useAuth } from '../context/AuthContext.jsx';
import { extractApiErrorMessage, fetchSupportedLanguages } from '../services/api.js';

export default function SettingsPage() {
  const { user, updateProfile, logout } = useAuth();
  const navigate = useNavigate();

  const [languages, setLanguages] = useState([]);
  const [name, setName] = useState(user?.name || '');
  const [preferredLanguage, setPreferredLanguage] = useState(user?.preferred_language || 'auto');
  const [themePreference, setThemePreference] = useState(user?.theme_preference || 'dark-navy');
  const [defaultModel, setDefaultModel] = useState(user?.default_model || 'gpt-transcribe');

  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (user) {
      setName(user.name || '');
      setPreferredLanguage(user.preferred_language || 'auto');
      setThemePreference(user.theme_preference || 'dark-navy');
      setDefaultModel(user.default_model || 'gpt-transcribe');
    }
  }, [user]);

  useEffect(() => {
    fetchSupportedLanguages()
      .then((data) => {
        if (data?.languages) setLanguages(data.languages);
      })
      .catch(() => {});
  }, []);

  const languageOptions = useMemo(() => buildSpeechLanguageOptions(languages), [languages]);

  const handleSave = async (event) => {
    event.preventDefault();
    setSaving(true);
    setSavedNotice('');
    setError('');

    try {
      await updateProfile({
        name,
        preferred_language: preferredLanguage,
        theme_preference: themePreference,
        default_model: defaultModel,
      });
      setSavedNotice('Settings saved successfully.');
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  return (
    <DashboardLayout
      title="Settings"
      subtitle="Manage your profile, preferred language, theme, and transcription defaults."
    >
      <div className="settings-grid">
        <form className="card panel-card settings-form" onSubmit={handleSave}>
          <div className="panel-header">
            <div className="panel-title-group">
              <Settings size={18} className="accent-icon" />
              <h2>Profile &amp; Transcription Preferences</h2>
            </div>
          </div>

          <div className="form-field">
            <label htmlFor="settings-name">Full Name</label>
            <input
              id="settings-name"
              type="text"
              required
              minLength={2}
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="form-control"
            />
          </div>

          <div className="form-field">
            <label htmlFor="settings-email">Account Email</label>
            <input
              id="settings-email"
              type="email"
              disabled
              value={user?.email || ''}
              className="form-control"
            />
          </div>

          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="settings-language">Preferred Language</label>
              <select
                id="settings-language"
                value={preferredLanguage}
                onChange={(e) => setPreferredLanguage(e.target.value)}
                className="form-control"
              >
                {languageOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-field">
              <label htmlFor="settings-model">Default Transcription Model</label>
              <select
                id="settings-model"
                value={defaultModel}
                onChange={(e) => setDefaultModel(e.target.value)}
                className="form-control"
              >
                <option value="gpt-transcribe">gpt-transcribe (Recommended)</option>
                <option value="gpt-4o-transcribe">gpt-4o-transcribe</option>
                <option value="gpt-4o-mini-transcribe">gpt-4o-mini-transcribe</option>
                <option value="whisper-1">whisper-1 (Verbose Timestamps)</option>
                <option value="gpt-4o-transcribe-diarize">gpt-4o-transcribe-diarize</option>
              </select>
            </div>
          </div>

          <div className="form-field">
            <label htmlFor="settings-theme">Theme Preference</label>
            <select
              id="settings-theme"
              value={themePreference}
              onChange={(e) => setThemePreference(e.target.value)}
              className="form-control"
            >
              <option value="dark-navy">Dark Navy (Default)</option>
              <option value="midnight-indigo">Midnight Indigo</option>
            </select>
          </div>

          {error && (
            <div className="alert-error" role="alert">
              <AlertCircle size={18} />
              <span>{error}</span>
            </div>
          )}

          {savedNotice && (
            <div className="alert-success" role="status">
              <CheckCircle2 size={18} />
              <span>{savedNotice}</span>
            </div>
          )}

          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? (
              <>
                <Loader2 size={16} className="spin" />
                Saving...
              </>
            ) : (
              <>
                <Save size={16} />
                Save Preferences
              </>
            )}
          </button>
        </form>

        <section className="card panel-card account-panel" aria-label="Account session">
          <h2>Account Session</h2>
          <p className="account-note">
            Member since:{' '}
            {user?.created_at ? new Date(user.created_at).toLocaleDateString() : 'Active'}
          </p>
          <p className="account-note">
            Signing out invalidates your current JWT on the backend so it cannot be reused.
          </p>
          <button type="button" className="btn btn-danger" onClick={handleLogout}>
            <LogOut size={16} />
            Sign Out
          </button>
        </section>
      </div>
    </DashboardLayout>
  );
}
