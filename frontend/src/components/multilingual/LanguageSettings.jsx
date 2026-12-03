const SPOKEN_LANGUAGES = [
  { code: 'auto', label: 'Automatic Language Detection (Recommended for Mixed Languages)' },
  { code: 'te', label: 'Telugu (తెలుగు)' },
  { code: 'hi', label: 'Hindi (हिन्दी)' },
  { code: 'en', label: 'English' },
  { code: 'ta', label: 'Tamil (தமிழ்)' },
  { code: 'kn', label: 'Kannada (ಕನ್ನಡ)' },
  { code: 'ml', label: 'Malayalam (മലയാളം)' },
  { code: 'bn', label: 'Bengali (বাংলা)' },
  { code: 'mr', label: 'Marathi (मराठी)' },
  { code: 'gu', label: 'Gujarati (ગુજરાતી)' },
  { code: 'es', label: 'Spanish (Español)' },
  { code: 'fr', label: 'French (Français)' },
  { code: 'de', label: 'German (Deutsch)' },
];

export const TARGET_TRANSLATION_LANGUAGES = [
  { code: 'en', label: 'English' },
  { code: 'te', label: 'Telugu (తెలుగు)' },
  { code: 'hi', label: 'Hindi (हिन्दी)' },
  { code: 'ta', label: 'Tamil (தமிழ்)' },
  { code: 'kn', label: 'Kannada (ಕನ್ನಡ)' },
  { code: 'ml', label: 'Malayalam (മലയാളം)' },
  { code: 'bn', label: 'Bengali (বাংলা)' },
  { code: 'mr', label: 'Marathi (मराठी)' },
  { code: 'gu', label: 'Gujarati (ગુજરાતી)' },
  { code: 'es', label: 'Spanish' },
  { code: 'fr', label: 'French' },
  { code: 'de', label: 'German' },
  { code: 'ja', label: 'Japanese' },
];

export default function LanguageSettings({
  title,
  onTitleChange,
  languageMode,
  onLanguageModeChange,
  targetLanguage,
  onTargetLanguageChange,
  autoTranslate,
  onAutoTranslateChange,
}) {
  return (
    <div className="mva-stack" style={{ gap: '12px' }}>
      <div className="form-field">
        <label htmlFor="mva-title-input">Conversation Title (Optional)</label>
        <input
          id="mva-title-input"
          type="text"
          value={title}
          onChange={(e) => onTitleChange(e.target.value)}
          placeholder="e.g., Multilingual Project Call (Telugu + Hindi + English)"
          className="form-control"
          maxLength={255}
        />
      </div>

      <div className="form-grid">
        <div className="form-field">
          <label htmlFor="mva-language-mode">Spoken Language Detection</label>
          <select
            id="mva-language-mode"
            value={languageMode}
            onChange={(e) => onLanguageModeChange(e.target.value)}
            className="form-control"
          >
            {SPOKEN_LANGUAGES.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.label}
              </option>
            ))}
          </select>
        </div>

        <div className="form-field">
          <label htmlFor="mva-target-lang">Target Translation Language</label>
          <select
            id="mva-target-lang"
            value={targetLanguage}
            onChange={(e) => onTargetLanguageChange(e.target.value)}
            className="form-control"
          >
            {TARGET_TRANSLATION_LANGUAGES.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <label className="mva-checkbox-row" htmlFor="mva-auto-translate">
        <input
          id="mva-auto-translate"
          type="checkbox"
          checked={autoTranslate}
          onChange={(e) => onAutoTranslateChange(e.target.checked)}
        />
        <span>
          <strong>Enable segment-by-segment translation</strong> (Original native speech is always
          preserved separately alongside each speaker&apos;s translation.)
        </span>
      </label>
    </div>
  );
}
