import { useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';

export default function TranscriptEditor({
  initialText,
  saving = false,
  onSave,
  onCancel,
}) {
  const [draft, setDraft] = useState(initialText || '');
  const [validationError, setValidationError] = useState('');

  const handleSave = async () => {
    const cleaned = draft.trim();
    if (!cleaned) {
      setValidationError('Transcription text cannot be empty.');
      return;
    }
    setValidationError('');
    await onSave(cleaned);
  };

  return (
    <div className="mva-stack" style={{ gap: '8px' }}>
      <textarea
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        className="mva-editor-textarea"
        aria-label="Edit segment original transcript"
      />
      {validationError && <span className="field-hint">{validationError}</span>}
      <div className="mva-inline-edit-row">
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={saving}
          onClick={handleSave}
        >
          {saving ? <Loader2 size={13} className="spin" /> : <Check size={13} />}
          Save Changes
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={saving}
          onClick={onCancel}
        >
          <X size={13} />
          Cancel
        </button>
      </div>
    </div>
  );
}
