import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  Copy,
  Download,
  Eye,
  FileAudio,
  History,
  Loader2,
  MessageSquareText,
  Search,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import SpeakerAvatar3D, { resolveSpeakerColor } from '../components/3d/SpeakerAvatar3D.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import ConversationExport from '../components/multilingual/ConversationExport.jsx';
import SpeakerSummary from '../components/multilingual/SpeakerSummary.jsx';
import SpeakerTranscript from '../components/multilingual/SpeakerTranscript.jsx';
import {
  deleteMultilingualConversation,
  deleteTranscription,
  exportMultilingualConversation,
  exportSavedTranscription,
  extractApiErrorMessage,
  fetchMultilingualConversationDetail,
  fetchMultilingualConversations,
  fetchSupportedLanguages,
  fetchTranscriptions,
  romanizeConversationSegment,
  romanizeMultilingualConversation,
  translateConversationSegment,
  updateConversationSegment,
  updateConversationSegmentLanguage,
  updateConversationSpeaker,
} from '../services/api.js';

function highlightText(text, query) {
  const trimmed = (query || '').trim();
  if (!trimmed) return text;
  const escaped = trimmed.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const parts = text.split(new RegExp(`(${escaped})`, 'gi'));
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark key={idx} className="search-highlight">
        {part}
      </mark>
    ) : (
      <Fragment key={idx}>{part}</Fragment>
    )
  );
}

function formatClockRange(start, end, fallbackIdx) {
  if (start == null && end == null) return `#${fallbackIdx + 1}`;
  const fmt = (val) => {
    if (val == null || !Number.isFinite(Number(val))) return '?:??';
    const total = Math.max(0, Math.floor(Number(val)));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };
  return `${fmt(start)} – ${fmt(end)}`;
}

export default function HistoryPage() {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [conversations, setConversations] = useState([]);
  const [languages, setLanguages] = useState([]);

  const [search, setSearch] = useState('');
  const [language, setLanguage] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedItem, setSelectedItem] = useState(null);
  const [selectedConversation, setSelectedConversation] = useState(null);
  const [romanizingModal, setRomanizingModal] = useState(false);
  const [modalSearch, setModalSearch] = useState('');
  const [copiedId, setCopiedId] = useState(null);

  const handleSavedExport = async (item, format) => {
    setError('');
    try {
      await exportSavedTranscription(item.id, format, item.filename);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  useEffect(() => {
    fetchSupportedLanguages()
      .then((data) => {
        if (data?.languages) setLanguages(data.languages);
      })
      .catch(() => {});
  }, []);

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [data, convData] = await Promise.all([
        fetchTranscriptions({
          search,
          language,
          dateFrom,
          dateTo,
          limit: 50,
          offset: 0,
        }),
        fetchMultilingualConversations().catch(() => ({ items: [] })),
      ]);
      setItems(data.items || []);
      setTotal(data.total || 0);
      setConversations(convData?.items || []);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [search, language, dateFrom, dateTo]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const filteredConversations = useMemo(() => {
    const q = search.trim().toLowerCase();
    return conversations.filter((conv) => {
      if (q) {
        const matchesTitle = (conv.title || '').toLowerCase().includes(q);
        const matchesFile = (conv.source_filename || '').toLowerCase().includes(q);
        if (!matchesTitle && !matchesFile) return false;
      }
      if (language && language !== 'all') {
        const langMatch =
          (conv.language_mode || '').toLowerCase() === language.toLowerCase() ||
          (conv.target_language || '').toLowerCase() === language.toLowerCase();
        if (!langMatch) return false;
      }
      if (dateFrom && conv.created_at) {
        if (new Date(conv.created_at) < new Date(`${dateFrom}T00:00:00`)) return false;
      }
      if (dateTo && conv.created_at) {
        if (new Date(conv.created_at) > new Date(`${dateTo}T23:59:59`)) return false;
      }
      return true;
    });
  }, [conversations, search, language, dateFrom, dateTo]);

  const handleOpenConversation = async (convId) => {
    setError('');
    try {
      const detail = await fetchMultilingualConversationDetail(convId);
      setSelectedConversation(detail);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const handleDeleteConversation = async (convId) => {
    setError('');
    try {
      await deleteMultilingualConversation(convId);
      if (selectedConversation?.id === convId) {
        setSelectedConversation(null);
      }
      await loadHistory();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const handleDelete = async (id) => {
    setError('');
    try {
      await deleteTranscription(id);
      if (selectedItem?.id === id) {
        setSelectedItem(null);
      }
      await loadHistory();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const handleCopy = async (item) => {
    try {
      await navigator.clipboard.writeText(item.transcript_text);
      setCopiedId(item.id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      setError('Unable to copy to clipboard.');
    }
  };

  const refreshModalConversation = async (convId) => {
    const detail = await fetchMultilingualConversationDetail(convId);
    setSelectedConversation(detail);
  };

  return (
    <DashboardLayout
      title="Transcription History"
      subtitle="Search, filter, inspect, download, or delete your saved speaker-separated conversations and transcripts."
      actions={
        <>
          <Link to="/live" className="btn btn-primary btn-sm">
            Live Microphone
          </Link>
          <Link to="/transcribe" className="btn btn-secondary btn-sm">
            New Transcription
          </Link>
        </>
      }
    >
      {/* Filters Bar */}
      <section className="card filter-bar" aria-label="Filter transcripts">
        <div className="filter-search-wrap">
          <Search size={16} className="filter-search-icon" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by filename, conversation, or text..."
            className="form-control filter-search-input"
            aria-label="Search transcripts"
          />
        </div>

        <select
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          className="form-control filter-select"
          aria-label="Filter by language"
        >
          <option value="all">All Languages</option>
          {languages.map((lang) => (
            <option key={lang.code} value={lang.code}>
              {lang.name} ({lang.code})
            </option>
          ))}
        </select>

        <input
          type="date"
          value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)}
          className="form-control filter-date"
          aria-label="From date"
        />

        <input
          type="date"
          value={dateTo}
          onChange={(e) => setDateTo(e.target.value)}
          className="form-control filter-date"
          aria-label="To date"
        />
      </section>

      {error && (
        <div className="alert-error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* Multi-Speaker Conversations History */}
      {filteredConversations.length > 0 && (
        <section className="card panel-card" aria-label="Saved speaker-separated conversations">
          <div className="panel-header">
            <div className="panel-title-group">
              <MessageSquareText size={18} className="accent-icon" />
              <h2>Multi-Speaker Conversations ({filteredConversations.length})</h2>
            </div>
          </div>

          <div className="history-list">
            {filteredConversations.map((conv) => (
              <Tilt3DCard as="article" key={conv.id} className="history-item" intensity={3}>
                <div className="history-item-main">
                  <div className="activity-item-top">
                    <span className="activity-filename">{conv.title}</span>
                    <span className="activity-badge">
                      <Users size={11} style={{ marginRight: '4px', verticalAlign: 'middle' }} />
                      {conv.speaker_count} speakers &bull; {conv.segment_count} turns
                    </span>
                  </div>
                  <div className="activity-meta">
                    <span>Audio: {conv.source_filename}</span>
                    <span>Status: {conv.status}</span>
                    <span>Target: {conv.target_language.toUpperCase()}</span>
                    <span>{new Date(conv.created_at).toLocaleString()}</span>
                  </div>
                </div>

                <div className="history-item-actions">
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => handleOpenConversation(conv.id)}
                  >
                    <Eye size={14} />
                    View Conversation
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => exportMultilingualConversation(conv.id, 'txt', conv.title)}
                  >
                    <Download size={14} />
                    TXT
                  </button>
                  <button
                    type="button"
                    className="btn-icon-danger"
                    aria-label={`Delete conversation ${conv.title}`}
                    onClick={() => handleDeleteConversation(conv.id)}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              </Tilt3DCard>
            ))}
          </div>
        </section>
      )}

      {/* Transcripts List */}
      <section className="card panel-card" aria-label="Saved transcripts list">
        <div className="panel-header">
          <div className="panel-title-group">
            <History size={18} className="accent-icon" />
            <h2>Saved Transcripts ({total})</h2>
          </div>
        </div>

        {loading ? (
          <div className="empty-state">
            <Loader2 size={28} className="spin accent-icon" />
            <p>Loading your saved transcripts...</p>
          </div>
        ) : items.length === 0 ? (
          <div className="empty-state">
            <FileAudio size={34} className="empty-state-icon" />
            <h3>No transcripts found</h3>
            <p>
              Try clearing your filters or upload an audio recording to save your first transcript.
            </p>
            <Link to="/transcribe" className="btn btn-primary btn-sm">
              Upload Audio
            </Link>
          </div>
        ) : (
          <div className="history-list">
            {items.map((item) => (
              <Tilt3DCard as="article" key={item.id} className="history-item" intensity={3}>
                <div className="history-item-main">
                  <div className="activity-item-top">
                    <span className="activity-filename">{item.filename}</span>
                    <span className="activity-badge">
                      {item.detected_language_name || item.detected_language || 'Auto'}
                    </span>
                  </div>
                  <p className="activity-snippet">{item.transcript_text}</p>
                  <div className="activity-meta">
                    <span>Model: {item.selected_model}</span>
                    <span>
                      Duration: {item.audio_duration != null ? `${item.audio_duration}s` : 'N/A'}
                    </span>
                    <span>{new Date(item.created_at).toLocaleString()}</span>
                  </div>
                </div>

                <div className="history-item-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setSelectedItem(item)}
                  >
                    <Eye size={14} />
                    View
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => handleCopy(item)}
                  >
                    {copiedId === item.id ? <Check size={14} /> : <Copy size={14} />}
                    {copiedId === item.id ? 'Copied' : 'Copy'}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => handleSavedExport(item, 'txt')}
                  >
                    <Download size={14} />
                    TXT
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => handleSavedExport(item, 'pdf')}
                  >
                    <Download size={14} />
                    PDF
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => handleSavedExport(item, 'docx')}
                  >
                    <Download size={14} />
                    DOCX
                  </button>
                  <button
                    type="button"
                    className="btn-icon-danger"
                    aria-label={`Delete ${item.filename}`}
                    onClick={() => handleDelete(item.id)}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              </Tilt3DCard>
            ))}
          </div>
        )}
      </section>

      {/* Single / Diarized Transcript Detail Modal */}
      {selectedItem && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Transcript detail">
          <div className="card modal-card">
            <div className="panel-header">
              <div className="panel-title-group">
                <FileAudio size={18} className="accent-icon" />
                <h2>{selectedItem.filename}</h2>
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setSelectedItem(null)}
                aria-label="Close transcript details"
              >
                <X size={16} />
              </button>
            </div>

            <div className="result-meta-pills">
              <span className="result-pill">
                Language: {selectedItem.detected_language_name || selectedItem.detected_language || 'Auto'}
              </span>
              <span className="result-pill">Model: {selectedItem.selected_model}</span>
              <span className="result-pill">
                Created: {new Date(selectedItem.created_at).toLocaleString()}
              </span>
            </div>

            <div className="filter-search-wrap">
              <Search size={15} className="filter-search-icon" />
              <input
                type="search"
                value={modalSearch}
                onChange={(e) => setModalSearch(e.target.value)}
                placeholder="Search within this transcript..."
                className="form-control filter-search-input"
              />
            </div>

            {selectedItem.segments?.length > 0 && (
              <div className="segments-section">
                <h3>Speaker Dialogue &amp; Timestamps</h3>
                <div className="segments-list">
                  {selectedItem.segments.map((seg, idx) => {
                    const color = resolveSpeakerColor(seg.speaker, idx);
                    return (
                      <div
                        key={seg.id ?? idx}
                        className="segment-row"
                        style={{ borderLeft: `3px solid ${color}` }}
                      >
                        <div className="segment-row-header">
                          {seg.speaker && (
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                              <SpeakerAvatar3D label={seg.speaker} color={color} index={idx} size="sm" />
                              <strong className="segment-speaker">{seg.speaker}</strong>
                            </span>
                          )}
                          <span className="segment-time">
                            {formatClockRange(seg.start, seg.end, idx)}
                          </span>
                        </div>
                        <p className="segment-text">{highlightText(seg.text, modalSearch)}</p>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="transcript-output-box">
              {highlightText(selectedItem.transcript_text, modalSearch)}
            </div>

            {selectedItem.summary_text && (
              <div className="insight-box">
                <h3>Summary</h3>
                <p>{selectedItem.summary_text}</p>
              </div>
            )}

            {selectedItem.keywords?.length > 0 && (
              <div className="keyword-chips">
                {selectedItem.keywords.map((kw) => (
                  <span key={kw} className="keyword-chip">
                    {kw}
                  </span>
                ))}
              </div>
            )}

            {selectedItem.romanized_text && (
              <div className="insight-box">
                <h3>Romanized Script</h3>
                <p>{selectedItem.romanized_text}</p>
              </div>
            )}

            {selectedItem.translated_text && (
              <div className="insight-box">
                <h3>Translation ({selectedItem.translated_language})</h3>
                <p>{selectedItem.translated_text}</p>
              </div>
            )}

            <div className="result-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleCopy(selectedItem)}
              >
                <Copy size={15} />
                Copy Text
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleSavedExport(selectedItem, 'txt')}
              >
                <Download size={15} />
                TXT
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleSavedExport(selectedItem, 'pdf')}
              >
                <Download size={15} />
                PDF
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => handleSavedExport(selectedItem, 'docx')}
              >
                <Download size={15} />
                DOCX
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Multi-Speaker Conversation Detail Modal */}
      {selectedConversation && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Conversation transcript detail"
        >
          <div className="card modal-card" style={{ maxWidth: '920px' }}>
            <div className="panel-header">
              <div className="panel-title-group">
                <MessageSquareText size={18} className="accent-icon" />
                <h2>{selectedConversation.title}</h2>
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setSelectedConversation(null)}
                aria-label="Close conversation details"
              >
                <X size={16} />
              </button>
            </div>

            <SpeakerSummary
              speakers={selectedConversation.speakers || []}
              onRenameSpeaker={async (spkId, payload) => {
                await updateConversationSpeaker(spkId, payload);
                await refreshModalConversation(selectedConversation.id);
              }}
            />

            <SpeakerTranscript
              segments={selectedConversation.segments || []}
              speakers={selectedConversation.speakers || []}
              targetLanguage={selectedConversation.target_language || 'en'}
              diarizationStatus={selectedConversation.diarization_status || 'diarized'}
              speakerAttributionMissing={Boolean(selectedConversation.speaker_attribution_missing)}
              romanizingAll={romanizingModal}
              onPlaySegment={() => {}}
              onSaveSegmentText={async (segId, text) => {
                await updateConversationSegment(segId, { original_text: text });
                await refreshModalConversation(selectedConversation.id);
              }}
              onChangeSegmentSpeaker={async (segId, speakerId) => {
                await updateConversationSegment(segId, { speaker_id: speakerId });
                await refreshModalConversation(selectedConversation.id);
              }}
              onChangeSegmentLanguage={async (segId, lang) => {
                await updateConversationSegmentLanguage(segId, lang);
                await refreshModalConversation(selectedConversation.id);
              }}
              onRetranslateSegment={async (segId, lang) => {
                await translateConversationSegment(segId, lang);
                await refreshModalConversation(selectedConversation.id);
              }}
              onRomanizeSegment={async (segId, lang) => {
                await romanizeConversationSegment(segId, lang);
                await refreshModalConversation(selectedConversation.id);
              }}
              onRomanizeAll={async () => {
                setRomanizingModal(true);
                try {
                  const updated = await romanizeMultilingualConversation(selectedConversation.id, {
                    force: true,
                  });
                  setSelectedConversation(updated);
                } finally {
                  setRomanizingModal(false);
                }
              }}
            />

            <ConversationExport
              conversation={selectedConversation}
              onExport={(convId, fmt, title) => exportMultilingualConversation(convId, fmt, title)}
            />
          </div>
        </div>
      )}
    </DashboardLayout>
  );
}
