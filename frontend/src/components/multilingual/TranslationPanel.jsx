import { useState } from 'react';
import { Languages, Loader2 } from 'lucide-react';
import { TARGET_TRANSLATION_LANGUAGES } from './LanguageSettings.jsx';

export default function TranslationPanel({
  conversation,
  onTranslateAll,
  translatingAll = false,
}) {
  const [targetLang, setTargetLang] = useState(conversation?.target_language || 'en');
  const [force, setForce] = useState(false);

  if (!conversation || !conversation.segments?.length) return null;

  return (
    <section className="card mva-card" aria-label="Conversation translation controls">
      <div className="panel-header">
        <div className="panel-title-group">
          <Languages size={18} className="accent-icon" />
          <h2>Translate Entire Conversation</h2>
        </div>
      </div>

      <div className="mva-export-row">
        <select
          aria-label="Conversation translation target language"
          value={targetLang}
          onChange={(e) => setTargetLang(e.target.value)}
          className="form-control"
          style={{ maxWidth: '240px' }}
        >
          {TARGET_TRANSLATION_LANGUAGES.map((lang) => (
            <option key={lang.code} value={lang.code}>
              {lang.label}
            </option>
          ))}
        </select>

        <label className="mva-checkbox-row" style={{ padding: '7px 12px' }}>
          <input
            type="checkbox"
            checked={force}
            onChange={(e) => setForce(e.target.checked)}
          />
          <span>Overwrite existing translations</span>
        </label>

        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={translatingAll}
          onClick={() => onTranslateAll(conversation.id, { targetLanguage: targetLang, force })}
        >
          {translatingAll ? <Loader2 size={14} className="spin" /> : <Languages size={14} />}
          {translatingAll ? 'Translating Segments...' : 'Translate All Segments'}
        </button>
      </div>
    </section>
  );
}
