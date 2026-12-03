import { useState } from 'react';
import { Edit3, Globe, Languages, Loader2, Play } from 'lucide-react';
import TranscriptEditor from './TranscriptEditor.jsx';

const SEGMENT_LANGUAGES = [
  { code: 'en', label: 'English' },
  { code: 'te', label: 'Telugu (తెలుగు)' },
  { code: 'hi', label: 'Hindi (हिन्दी)' },
  { code: 'ta', label: 'Tamil (தமிழ்)' },
  { code: 'kn', label: 'Kannada (ಕನ್ನಡ)' },
  { code: 'ml', label: 'Malayalam (മലയാളം)' },
  { code: 'bn', label: 'Bengali (বাংলা)' },
  { code: 'mr', label: 'Marathi (मराठी)' },
  { code: 'gu', label: 'Gujarati (ગુજરાતી)' },
  { code: 'pa', label: 'Punjabi' },
  { code: 'ur', label: 'Urdu' },
  { code: 'es', label: 'Spanish' },
  { code: 'fr', label: 'French' },
  { code: 'de', label: 'German' },
  { code: 'ja', label: 'Japanese' },
];

function formatTimeRange(start, end) {
  if (start == null && end == null) return 'No timestamp';
  const s = start != null ? `${start.toFixed(1)}s` : '?';
  const e = end != null ? `${end.toFixed(1)}s` : '?';
  return `${s} - ${e}`;
}

function getSegmentTranslation(segment, targetLanguage) {
  const translations = segment.translations || [];
  const exact = translations.find((t) => t.target_language === targetLanguage);
  return exact || translations[0] || null;
}

export default function SpeakerTranscript({
  segments = [],
  speakers = [],
  targetLanguage = 'en',
  activeSegmentId = null,
  onPlaySegment,
  onSaveSegmentText,
  onChangeSegmentSpeaker,
  onChangeSegmentLanguage,
  onRetranslateSegment,
}) {
  const [editingSegmentId, setEditingSegmentId] = useState(null);
  const [busySegmentId, setBusySegmentId] = useState(null);
  const [translatingSegmentId, setTranslatingSegmentId] = useState(null);
  const [segmentError, setSegmentError] = useState('');

  if (!segments.length) {
    return (
      <section className="card mva-card" aria-label="Conversation transcript workspace">
        <div className="empty-state">
          <Globe size={32} className="empty-state-icon" />
          <h3>Chronological Multi-Speaker Transcript</h3>
          <p>
            Upload or record an audio conversation and start processing to inspect speaker-separated
            original transcriptions, timestamps, and individual translations here.
          </p>
        </div>
      </section>
    );
  }

  const handleSaveText = async (segmentId, nextText) => {
    setBusySegmentId(segmentId);
    setSegmentError('');
    try {
      await onSaveSegmentText(segmentId, nextText);
      setEditingSegmentId(null);
    } catch (err) {
      setSegmentError(err?.message || 'Unable to save segment edit.');
    } finally {
      setBusySegmentId(null);
    }
  };

  const handleSpeakerChange = async (segmentId, nextSpeakerId) => {
    setBusySegmentId(segmentId);
    setSegmentError('');
    try {
      await onChangeSegmentSpeaker(segmentId, Number(nextSpeakerId));
    } catch (err) {
      setSegmentError(err?.message || 'Unable to reassign segment speaker.');
    } finally {
      setBusySegmentId(null);
    }
  };

  const handleLanguageChange = async (segmentId, nextLang) => {
    setBusySegmentId(segmentId);
    setSegmentError('');
    try {
      await onChangeSegmentLanguage(segmentId, nextLang);
    } catch (err) {
      setSegmentError(err?.message || 'Unable to update segment language.');
    } finally {
      setBusySegmentId(null);
    }
  };

  const handleRetranslate = async (segmentId) => {
    setTranslatingSegmentId(segmentId);
    setSegmentError('');
    try {
      await onRetranslateSegment(segmentId, targetLanguage);
    } catch (err) {
      setSegmentError(err?.message || 'Unable to translate segment.');
    } finally {
      setTranslatingSegmentId(null);
    }
  };

  return (
    <section className="card mva-card" aria-label="Chronological multi-speaker transcript">
      <div className="panel-header">
        <div className="panel-title-group">
          <Globe size={18} className="accent-icon" />
          <h2>Speaker-Separated Conversation ({segments.length} turns)</h2>
        </div>
      </div>

      {segmentError && (
        <div className="alert-error" role="alert">
          <span>{segmentError}</span>
        </div>
      )}

      <div className="mva-transcript-stream">
        {segments.map((seg) => {
          const isActive = seg.id === activeSegmentId;
          const isEditing = editingSegmentId === seg.id;
          const isBusy = busySegmentId === seg.id;
          const isTranslating = translatingSegmentId === seg.id;
          const tr = getSegmentTranslation(seg, targetLanguage);

          return (
            <article
              key={seg.id}
              className={`mva-segment-card ${isActive ? 'playing' : ''}`}
              style={{ borderLeftColor: seg.speaker_color || '#8b5cf6' }}
              data-segment-id={seg.id}
            >
              <div className="mva-segment-topbar">
                <div className="mva-segment-badges">
                  <span
                    className="mva-speaker-dot"
                    style={{ backgroundColor: seg.speaker_color || '#8b5cf6' }}
                    aria-hidden="true"
                  />
                  <strong>#{seg.sequence_number} {seg.speaker_display_name}</strong>

                  <button
                    type="button"
                    className="mva-timestamp-btn"
                    onClick={() => onPlaySegment(seg)}
                    aria-label={`Play segment ${seg.sequence_number} from ${seg.speaker_display_name}`}
                  >
                    <Play size={11} />
                    {formatTimeRange(seg.start_time, seg.end_time)}
                  </button>

                  {seg.detected_language_name && (
                    <span className="result-pill">
                      {seg.detected_language_name} ({seg.detected_language})
                    </span>
                  )}
                </div>

                <div className="mva-segment-controls">
                  <select
                    aria-label={`Assign speaker for turn ${seg.sequence_number}`}
                    className="mva-mini-select"
                    value={seg.speaker_id}
                    disabled={isBusy}
                    onChange={(e) => handleSpeakerChange(seg.id, e.target.value)}
                  >
                    {speakers.map((spk) => (
                      <option key={spk.id} value={spk.id}>
                        {spk.display_name}
                      </option>
                    ))}
                  </select>

                  <select
                    aria-label={`Correct language for turn ${seg.sequence_number}`}
                    className="mva-mini-select"
                    value={seg.detected_language || ''}
                    disabled={isBusy}
                    onChange={(e) => {
                      if (e.target.value) handleLanguageChange(seg.id, e.target.value);
                    }}
                  >
                    <option value="">Detect Language...</option>
                    {SEGMENT_LANGUAGES.map((lang) => (
                      <option key={lang.code} value={lang.code}>
                        {lang.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="mva-segment-columns">
                <div className="mva-speech-box">
                  <div className="mva-speech-box-label">
                    <span>
                      Original Speech
                      {seg.detected_language_name ? ` • ${seg.detected_language_name}` : ''}
                    </span>
                    {!isEditing && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setEditingSegmentId(seg.id)}
                        aria-label={`Edit original text for turn ${seg.sequence_number}`}
                      >
                        <Edit3 size={12} />
                        Edit
                      </button>
                    )}
                  </div>

                  {isEditing ? (
                    <TranscriptEditor
                      initialText={seg.original_text}
                      saving={isBusy}
                      onSave={(text) => handleSaveText(seg.id, text)}
                      onCancel={() => setEditingSegmentId(null)}
                    />
                  ) : (
                    <p className="mva-speech-text">{seg.original_text}</p>
                  )}
                </div>

                <div className="mva-speech-box">
                  <div className="mva-speech-box-label">
                    <span>Translation ({tr?.target_language_name || targetLanguage})</span>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={isTranslating}
                      onClick={() => handleRetranslate(seg.id)}
                      aria-label={`Translate turn ${seg.sequence_number}`}
                    >
                      {isTranslating ? (
                        <Loader2 size={12} className="spin" />
                      ) : (
                        <Languages size={12} />
                      )}
                      {tr ? 'Retranslate' : 'Translate'}
                    </button>
                  </div>

                  <p className="mva-speech-text">
                    {tr
                      ? tr.translated_text
                      : 'Not translated yet. Click Translate or use Translate All Segments.'}
                  </p>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
