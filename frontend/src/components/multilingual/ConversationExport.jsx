import { useState } from 'react';
import { Download, Loader2 } from 'lucide-react';

const EXPORT_FORMATS = [
  { id: 'txt', label: 'TXT', needsTimestamps: false },
  { id: 'pdf', label: 'PDF', needsTimestamps: false },
  { id: 'docx', label: 'DOCX', needsTimestamps: false },
  { id: 'srt', label: 'SRT Subtitles', needsTimestamps: true },
  { id: 'vtt', label: 'VTT Subtitles', needsTimestamps: true },
];

export default function ConversationExport({ conversation, onExport }) {
  const [exporting, setExporting] = useState('');
  const [error, setError] = useState('');

  if (!conversation || !conversation.segments?.length) return null;

  const hasTimestamps = Boolean(conversation.has_timestamps);

  const handleExport = async (fmt) => {
    setExporting(fmt);
    setError('');
    try {
      await onExport(conversation.id, fmt, conversation.title);
    } catch (err) {
      setError(err?.message || 'Unable to export conversation.');
    } finally {
      setExporting('');
    }
  };

  return (
    <section className="card mva-card" aria-label="Export multilingual conversation">
      <div className="panel-header">
        <div className="panel-title-group">
          <Download size={18} className="accent-icon" />
          <h2>Export Conversation</h2>
        </div>
      </div>

      <div className="mva-export-row">
        {EXPORT_FORMATS.map((fmt) => {
          const disabled = Boolean(exporting) || (fmt.needsTimestamps && !hasTimestamps);
          return (
            <button
              key={fmt.id}
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={disabled}
              onClick={() => handleExport(fmt.id)}
              title={
                fmt.needsTimestamps && !hasTimestamps
                  ? 'SRT/VTT requires segment timestamps from audio processing'
                  : `Export conversation as ${fmt.label}`
              }
            >
              {exporting === fmt.id ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Download size={14} />
              )}
              Export {fmt.label}
            </button>
          );
        })}
      </div>

      {!hasTimestamps && (
        <p className="field-hint">
          SRT/VTT subtitle exports require segment timestamps, which are unavailable for this
          recording.
        </p>
      )}
      {error && (
        <div className="alert-error" role="alert">
          <span>{error}</span>
        </div>
      )}
    </section>
  );
}
