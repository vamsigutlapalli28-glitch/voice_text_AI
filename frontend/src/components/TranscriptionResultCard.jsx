import { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Download,
  FileAudio,
  Globe,
  Languages,
  Loader2,
  Search,
  Sparkles,
  Tags,
  Type,
  Wand2,
} from 'lucide-react';
import ScriptOutputPanel from './ScriptOutputPanel.jsx';
import SpeakerAvatar3D, { resolveSpeakerColor } from './3d/SpeakerAvatar3D.jsx';
import { INDIAN_CODES_SET, INDIAN_SCRIPT_LANGUAGES } from '../constants/languages.js';
import {
  analyzeTranscript,
  exportTranscriptDocument,
  extractApiErrorMessage,
  translateTranscript,
  transliterateText,
} from '../services/api.js';

function formatSpeakerTag(speaker) {
  const raw = String(speaker || '').trim();
  if (!raw) return '';
  if (/^speaker\b/i.test(raw) || /^unattributed$/i.test(raw)) return raw;
  const spkMatch = raw.match(/^spk[_-]?(\d+)$/i);
  if (spkMatch) return `Speaker ${spkMatch[1]}`;
  if (/^\d+$/.test(raw)) return `Speaker ${raw}`;
  return raw;
}

const TRANSLATE_TARGETS = [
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

const OUTPUT_MODES = [
  { id: 'original', label: 'Original Script' },
  { id: 'romanized', label: 'Romanized Script' },
  { id: 'translation', label: 'English Translation' },
  { id: 'all', label: 'Show All Three' },
];

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export default function TranscriptionResultCard({
  result,
  initialOutputMode = 'original',
  emptyTitle = 'Ready for online speech recognition',
  emptyDescription = 'Submit an audio recording to view the actual online AI transcript, Romanized script, English translation, and segment metadata here.',
}) {
  const [outputMode, setOutputMode] = useState(initialOutputMode);
  const [searchQuery, setSearchQuery] = useState('');

  const [originalText, setOriginalText] = useState('');
  const [romanizedText, setRomanizedText] = useState('');
  const [romanLangCode, setRomanLangCode] = useState('te');
  const [transliterating, setTransliterating] = useState(false);

  const [targetLanguage, setTargetLanguage] = useState('en');
  const [translating, setTranslating] = useState(false);
  const [translatedText, setTranslatedText] = useState('');
  const [translatedLabel, setTranslatedLabel] = useState('English');

  const [analyzing, setAnalyzing] = useState(false);
  const [summary, setSummary] = useState('');
  const [keywords, setKeywords] = useState([]);
  const [exportingFormat, setExportingFormat] = useState('');
  const [toolError, setToolError] = useState('');

  useEffect(() => {
    setOriginalText(result?.transcript_text || '');
    setRomanizedText(result?.romanized_text || '');
    setTranslatedText(result?.translated_text || '');
    setTranslatedLabel(result?.translated_language || 'English');
    setOutputMode(result?.preferred_output_mode || initialOutputMode || 'original');
    setSearchQuery('');
    setSummary(result?.summary_text || '');
    setKeywords(result?.keywords || []);
    setToolError('');

    const detected = (result?.detected_language || '').toLowerCase();
    if (INDIAN_CODES_SET.has(detected)) {
      setRomanLangCode(detected);
    }
  }, [result, initialOutputMode]);

  const matchCount = useMemo(() => {
    const q = searchQuery.trim();
    if (!q || !originalText) return 0;
    const matches = originalText.match(new RegExp(escapeRegExp(q), 'gi'));
    return matches ? matches.length : 0;
  }, [originalText, searchQuery]);

  const filenameStem = (result?.filename || 'transcript').replace(/\.[^/.]+$/, '');

  const handleExportAll = async (format) => {
    if (!originalText || !result) return;
    setToolError('');
    setExportingFormat(format);
    try {
      await exportTranscriptDocument({
        format,
        filename: result.filename || 'transcript',
        transcript_text: originalText,
        detected_language: result.detected_language,
        detected_language_name: result.detected_language_name,
        selected_model: result.selected_model,
        audio_duration: result.audio_duration_seconds,
        summary_text: summary || null,
        keywords,
        romanized_text: romanizedText || null,
        translated_text: translatedText || null,
        translated_language: translatedLabel || null,
        segments: result.segments || [],
      });
    } catch (err) {
      setToolError(extractApiErrorMessage(err));
    } finally {
      setExportingFormat('');
    }
  };

  const handleTransliterate = async (langOverride = null) => {
    if (!originalText) return;
    setToolError('');
    setTransliterating(true);
    try {
      const data = await transliterateText({
        text: originalText,
        language: langOverride || romanLangCode,
        transcriptionId: result?.id || null,
      });
      setRomanizedText(data.romanized_text);
    } catch (err) {
      setToolError(extractApiErrorMessage(err));
    } finally {
      setTransliterating(false);
    }
  };

  const handleTranslate = async (langOverride = null) => {
    if (!originalText) return;
    setToolError('');
    setTranslating(true);
    try {
      const data = await translateTranscript({
        text: originalText,
        sourceLanguage: result?.detected_language || 'auto',
        targetLanguage: langOverride || targetLanguage,
        transcriptionId: result?.id || null,
      });
      setTranslatedText(data.translated_text);
      setTranslatedLabel(data.target_language_name || data.target_language);
    } catch (err) {
      setToolError(extractApiErrorMessage(err));
    } finally {
      setTranslating(false);
    }
  };

  const handleAnalyze = async ({ punctuation = false, summarize = true } = {}) => {
    if (!originalText) return;
    setToolError('');
    setAnalyzing(true);
    try {
      const data = await analyzeTranscript({
        text: originalText,
        transcriptionId: result?.id || null,
        includePunctuation: punctuation,
        includeSummary: summarize,
        includeKeywords: summarize,
      });
      if (punctuation && data.formatted_text) {
        setOriginalText(data.formatted_text);
      }
      if (summarize && data.summary) {
        setSummary(data.summary);
      }
      if (summarize && data.keywords?.length) {
        setKeywords(data.keywords);
      }
    } catch (err) {
      setToolError(extractApiErrorMessage(err));
    } finally {
      setAnalyzing(false);
    }
  };

  const showOriginal = outputMode === 'original' || outputMode === 'all';
  const showRomanized = outputMode === 'romanized' || outputMode === 'all';
  const showTranslation = outputMode === 'translation' || outputMode === 'all';

  return (
    <section className="card transcription-panel result-panel" aria-label="Transcription result">
      <div className="panel-header">
        <div className="panel-title-group">
          <Globe size={18} className="accent-icon" />
          <h2>Transcription Result</h2>
        </div>

        {result && (
          <div className="result-actions">
            {['txt', 'pdf', 'docx'].map((fmt) => (
              <button
                key={fmt}
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={Boolean(exportingFormat)}
                onClick={() => handleExportAll(fmt)}
              >
                <Download size={14} />
                {exportingFormat === fmt ? '...' : `Export ${fmt.toUpperCase()}`}
              </button>
            ))}
          </div>
        )}
      </div>

      {!result ? (
        <div className="empty-state">
          <FileAudio size={34} className="empty-state-icon" />
          <h3>{emptyTitle}</h3>
          <p>{emptyDescription}</p>
        </div>
      ) : (
        <div className="result-body">
          <div className="result-meta-pills">
            <span className="result-pill">
              Language:{' '}
              <strong>
                {result.detected_language_name || result.detected_language || 'Auto'}
              </strong>{' '}
              ({result.language_source})
            </span>
            <span className="result-pill">Model: {result.selected_model}</span>
            <span className="result-pill">
              Mode:{' '}
              {result.transcription_mode === 'online_microphone_batch'
                ? 'Microphone Batch'
                : 'Audio Upload Batch'}
            </span>
            {result.audio_duration_seconds != null && (
              <span className="result-pill">Duration: {result.audio_duration_seconds}s</span>
            )}
            {result.confidence != null && (
              <span className="result-pill">
                Confidence: {Math.round(result.confidence * 100)}%
              </span>
            )}
          </div>

          {/* Output Mode Selector */}
          <div className="output-mode-tabs" role="tablist" aria-label="Transcript output mode">
            {OUTPUT_MODES.map((mode) => (
              <button
                key={mode.id}
                type="button"
                role="tab"
                aria-selected={outputMode === mode.id}
                className={`output-mode-tab ${outputMode === mode.id ? 'active' : ''}`}
                onClick={() => setOutputMode(mode.id)}
              >
                {mode.label}
              </button>
            ))}
          </div>

          {/* Search Within Transcript */}
          <div className="inline-search-row">
            <div className="filter-search-wrap inline-search-input-wrap">
              <Search size={15} className="filter-search-icon" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search inside transcript..."
                className="form-control filter-search-input"
                aria-label="Search within transcript"
              />
            </div>
            {searchQuery.trim() && (
              <span className="search-match-badge">
                {matchCount} {matchCount === 1 ? 'match' : 'matches'}
              </span>
            )}
          </div>

          {toolError && (
            <div className="alert-error" role="alert">
              <AlertCircle size={17} />
              <span>{toolError}</span>
            </div>
          )}

          {/* Output 1: Original Native Script */}
          {showOriginal && (
            <ScriptOutputPanel
              title="Original Script"
              badge={result.detected_language_name || result.detected_language || 'Native'}
              text={originalText}
              onChangeText={setOriginalText}
              searchQuery={searchQuery}
              filenameStem={filenameStem}
              fileSuffix="original"
            />
          )}

          {/* Output 2: Romanized Indian Script (Phonetic Transliteration — No Meaning Translation) */}
          {showRomanized && (
            <ScriptOutputPanel
              title="Romanized Script"
              badge="Latin Phonetic • No Translation"
              text={romanizedText}
              onChangeText={setRomanizedText}
              searchQuery={searchQuery}
              filenameStem={filenameStem}
              fileSuffix="romanized"
              emptyPlaceholder="Select the Indian language and click Romanize to convert native script into readable Latin letters without translating the meaning."
              actionNode={
                <div className="inline-tool-pair">
                  <select
                    value={romanLangCode}
                    onChange={(e) => setRomanLangCode(e.target.value)}
                    className="form-control compact-select"
                    aria-label="Indian language for Romanization"
                  >
                    {INDIAN_SCRIPT_LANGUAGES.map((lang) => (
                      <option key={lang.code} value={lang.code}>
                        {lang.name} ({lang.nativeName})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={transliterating}
                    onClick={() => handleTransliterate()}
                  >
                    {transliterating ? <Loader2 size={14} className="spin" /> : <Type size={14} />}
                    {transliterating ? 'Romanizing...' : romanizedText ? 'Re-Romanize' : 'Romanize'}
                  </button>
                </div>
              }
            />
          )}

          {/* Output 3: Optional English / Target Meaning Translation */}
          {showTranslation && (
            <ScriptOutputPanel
              title="English Translation"
              badge={`Meaning • ${translatedLabel}`}
              text={translatedText}
              onChangeText={setTranslatedText}
              searchQuery={searchQuery}
              filenameStem={filenameStem}
              fileSuffix="translation"
              emptyPlaceholder="Click Translate to convert the meaning of the transcript into English or another selected language."
              actionNode={
                <div className="inline-tool-pair">
                  <select
                    value={targetLanguage}
                    onChange={(e) => setTargetLanguage(e.target.value)}
                    className="form-control compact-select"
                    aria-label="Target translation language"
                  >
                    {TRANSLATE_TARGETS.map((opt) => (
                      <option key={opt.code} value={opt.code}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={translating}
                    onClick={() => handleTranslate()}
                  >
                    {translating ? <Loader2 size={14} className="spin" /> : <Languages size={14} />}
                    {translating ? 'Translating...' : translatedText ? 'Re-Translate' : 'Translate'}
                  </button>
                </div>
              }
            />
          )}

          {/* AI Post-Processing Controls */}
          <div className="ai-tools-panel">
            <div className="ai-tools-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={analyzing}
                onClick={() => handleAnalyze({ punctuation: true, summarize: false })}
              >
                {analyzing ? <Loader2 size={14} className="spin" /> : <Wand2 size={14} />}
                Format Punctuation
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={analyzing}
                onClick={() => handleAnalyze({ punctuation: false, summarize: true })}
              >
                {analyzing ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
                Summarize &amp; Keywords
              </button>
            </div>
          </div>

          {(summary || keywords.length > 0) && (
            <div className="insight-box">
              {summary && (
                <div>
                  <h3>Summary</h3>
                  <p>{summary}</p>
                </div>
              )}
              {keywords.length > 0 && (
                <div className="keywords-wrap">
                  <span className="keywords-label">
                    <Tags size={14} /> Keywords:
                  </span>
                  <div className="keyword-chips">
                    {keywords.map((kw) => (
                      <span key={kw} className="keyword-chip">
                        {kw}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {result.segments?.length > 0 && (
            <div className="segments-section">
              <h3>
                {result.supports_diarization
                  ? 'Speaker Dialogue & Timestamps'
                  : 'Timestamped Segments'}
              </h3>
              <div className="segments-list">
                {result.segments.map((seg, idx) => {
                  const speakerLabel = formatSpeakerTag(seg.speaker);
                  const speakerColor = resolveSpeakerColor(speakerLabel, idx);
                  return (
                    <div
                      key={seg.id ?? idx}
                      className="segment-row"
                      style={{ borderLeft: `3px solid ${speakerColor}` }}
                    >
                      <div className="segment-row-header">
                        {speakerLabel && (
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                            <SpeakerAvatar3D
                              label={speakerLabel}
                              color={speakerColor}
                              index={idx}
                              size="sm"
                            />
                            <strong className="segment-speaker">{speakerLabel}</strong>
                          </span>
                        )}
                        <span className="segment-time">
                          {seg.start != null && seg.end != null
                            ? `${seg.start.toFixed(1)}s – ${seg.end.toFixed(1)}s`
                            : `#${idx + 1}`}
                        </span>
                      </div>
                      <p className="segment-text">{seg.text}</p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <p className="result-disclaimer">{result.disclaimer}</p>
        </div>
      )}
    </section>
  );
}
