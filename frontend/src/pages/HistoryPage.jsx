import { Fragment, useCallback, useEffect, useState } from 'react';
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
  Search,
  Trash2,
  X,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import {
  deleteTranscription,
  exportSavedTranscription,
  extractApiErrorMessage,
  fetchSupportedLanguages,
  fetchTranscriptions,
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

export default function HistoryPage() {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [languages, setLanguages] = useState([]);

  const [search, setSearch] = useState('');
  const [language, setLanguage] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedItem, setSelectedItem] = useState(null);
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
      const data = await fetchTranscriptions({
        search,
        language,
        dateFrom,
        dateTo,
        limit: 50,
        offset: 0,
      });
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [search, language, dateFrom, dateTo]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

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

  return (
    <DashboardLayout
      title="Transcription History"
      subtitle="Search, filter, inspect, download, or delete your saved transcripts."
      actions={
        <Link to="/transcribe" className="btn btn-primary btn-sm">
          New Transcription
        </Link>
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
            placeholder="Search by filename or transcript text..."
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

      {/* Transcript Detail Drawer / Modal */}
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
    </DashboardLayout>
  );
}
