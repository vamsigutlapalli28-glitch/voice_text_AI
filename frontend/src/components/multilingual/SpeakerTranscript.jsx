import { useState } from 'react';
import { AlertTriangle, Edit3, Globe, Languages, Loader2, Play, Sparkles } from 'lucide-react';
import SpeakerAvatar3D from '../3d/SpeakerAvatar3D.jsx';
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

const VIEW_MODES = [
  { id: 'all', label: 'Show All Three' },
  { id: 'original', label: 'Original Script' },
  { id: 'romanized', label: 'Romanized Script' },
  { id: 'translated', label: 'English Translation' },
];

function formatClockToken(sec) {
  if (sec == null || !Number.isFinite(Number(sec))) return '?:??';
  const total = Math.max(0, Math.floor(Number(sec)));
  const hours = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${String(hours).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function formatTimeRange(start, end) {
  if (start == null && end == null) return 'No timestamp';
  return `${formatClockToken(start)} – ${formatClockToken(end)}`;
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
  diarizationStatus = 'diarized',
  speakerAttributionMissing = false,
  romanizingAll = false,
  onPlaySegment,
  onSaveSegmentText,
  onChangeSegmentSpeaker,
  onChangeSegmentLanguage,
  onRetranslateSegment,
  onRomanizeSegment,
  onRomanizeAll,
}) {
  const [viewMode, setViewMode] = useState('all');
  const [editingSegmentId, setEditingSegmentId] = useState(null);
  const [busySegmentId, setBusySegmentId] = useState(null);
  const [translatingSegmentId, setTranslatingSegmentId] = useState(null);
  const [romanizingSegmentId, setRomanizingSegmentId] = useState(null);
  const [segmentError, setSegmentError] = useState('');

  if (!segments.length) {
    return (
      <section className="card mva-card" aria-label="Conversation transcript workspace">
        <div className="empty-state">
          <Globe size={32} className="empty-state-icon" />
          <h3>Chronological Multi-Speaker Transcript</h3>
          <p>
            Upload or record an audio conversation and start processing to inspect speaker-separated
            original transcriptions, Romanized scripts, timestamps, and per-speaker translations here.
          </p>
        </div>
      </section>
    );
  }

  const showOriginal = viewMode === 'all' || viewMode === 'original';
  const showRomanized = viewMode === 'all' || viewMode === 'romanized';
  const showTranslated = viewMode === 'all' || viewMode === 'translated';
  const visibleColumnCount = [showOriginal, showRomanized, showTranslated].filter(Boolean).length;
  const colClass = `mva-segment-columns cols-${visibleColumnCount}`;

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

  const handleRomanize = async (segmentId, langCode) => {
    if (!onRomanizeSegment) return;
    setRomanizingSegmentId(segmentId);
    setSegmentError('');
    try {
      await onRomanizeSegment(segmentId, langCode);
    } catch (err) {
      setSegmentError(err?.message || 'Unable to Romanize segment.');
    } finally {
      setRomanizingSegmentId(null);
    }
  };

  const translationHeaderLabel =
    targetLanguage && targetLanguage !== 'en'
      ? `Translation (${targetLanguage.toUpperCase()})`
      : 'English Translation';

  return (
    <section className="card mva-card" aria-label="Chronological multi-speaker transcript">
      <div className="panel-header">
        <div className="panel-title-group">
          <Globe size={18} className="accent-icon" />
          <h2>Speaker-Separated Conversation ({segments.length} turns)</h2>
        </div>

        <div className="mva-view-tabs" role="tablist" aria-label="Transcript script view">
          {VIEW_MODES.map((mode) => {
            const label =
              mode.id === 'translated' ? translationHeaderLabel : mode.label;
            return (
              <button
                key={mode.id}
                type="button"
                role="tab"
                aria-selected={viewMode === mode.id}
                className={`btn btn-sm ${viewMode === mode.id ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setViewMode(mode.id)}
              >
                {label}
              </button>
            );
          })}

          {onRomanizeAll && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={romanizingAll}
              onClick={onRomanizeAll}
            >
              {romanizingAll ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Sparkles size={13} />
              )}
              Romanize All Segments
            </button>
          )}
        </div>
      </div>

      {(speakerAttributionMissing || diarizationStatus === 'unattributed') && (
        <div className="mva-banner-warning" role="status">
          <AlertTriangle size={16} />
          <span>
            Speaker attribution was missing from this model response; segments are marked{' '}
            <strong>Unattributed</strong> rather than guessing speaker identities. You can
            reassign speaker labels per turn below.
          </span>
        </div>
      )}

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
          const isRomanizing = romanizingSegmentId === seg.id;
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
                  <SpeakerAvatar3D
                    label={seg.speaker_display_name}
                    color={seg.speaker_color || '#8b5cf6'}
                    index={seg.sequence_number - 1}
                    size="md"
                    active={isActive}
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

              <div className={colClass}>
                {showOriginal && (
                  <div className="mva-speech-box">
                    <div className="mva-speech-box-label">
                      <span>
                        {seg.speaker_display_name} — Original Script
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
                )}

                {showRomanized && (
                  <div className="mva-speech-box">
                    <div className="mva-speech-box-label">
                      <span>{seg.speaker_display_name} — Romanized Script</span>
                      {onRomanizeSegment && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={isRomanizing || romanizingAll}
                          onClick={() => handleRomanize(seg.id, seg.detected_language)}
                          aria-label={`Romanize turn ${seg.sequence_number}`}
                        >
                          {isRomanizing ? (
                            <Loader2 size={12} className="spin" />
                          ) : (
                            <Sparkles size={12} />
                          )}
                          {seg.romanized_text ? 'Re-romanize' : 'Romanize'}
                        </button>
                      )}
                    </div>

                    <p className="mva-speech-text">
                      {seg.romanized_text ||
                        'Not Romanized yet. Click Romanize or Romanize All Segments.'}
                    </p>
                  </div>
                )}

                {showTranslated && (
                  <div className="mva-speech-box">
                    <div className="mva-speech-box-label">
                      <span>
                        {seg.speaker_display_name} —{' '}
                        {tr?.target_language_name || targetLanguage === 'en'
                          ? `${tr?.target_language_name || 'English'} Translation`
                          : `Translation (${targetLanguage})`}
                      </span>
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
                )}
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
