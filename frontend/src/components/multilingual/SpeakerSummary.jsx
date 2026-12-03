import { useState } from 'react';
import { Check, Edit3, Loader2, Users, X } from 'lucide-react';
import SpeakerAvatar3D from '../3d/SpeakerAvatar3D.jsx';
import Tilt3DCard from '../3d/Tilt3DCard.jsx';

export default function SpeakerSummary({ speakers = [], onRenameSpeaker }) {
  const [editingId, setEditingId] = useState(null);
  const [draftName, setDraftName] = useState('');
  const [savingId, setSavingId] = useState(null);
  const [error, setError] = useState('');

  if (!speakers.length) return null;

  const beginEdit = (speaker) => {
    setEditingId(speaker.id);
    setDraftName(speaker.display_name || speaker.speaker_label);
    setError('');
  };

  const handleSave = async (speakerId) => {
    const cleaned = draftName.trim();
    if (!cleaned) {
      setError('Display name cannot be empty.');
      return;
    }
    setSavingId(speakerId);
    setError('');
    try {
      await onRenameSpeaker(speakerId, { display_name: cleaned });
      setEditingId(null);
    } catch (err) {
      setError(err?.message || 'Unable to rename speaker.');
    } finally {
      setSavingId(null);
    }
  };

  return (
    <section className="card mva-card" aria-label="Detected speakers summary">
      <div className="panel-header">
        <div className="panel-title-group">
          <Users size={18} className="accent-icon" />
          <h2>Detected Speakers ({speakers.length})</h2>
        </div>
      </div>

      {error && (
        <div className="alert-error" role="alert">
          <span>{error}</span>
        </div>
      )}

      <div className="mva-speakers-grid">
        {speakers.map((spk, idx) => {
          const isEditing = editingId === spk.id;
          return (
            <Tilt3DCard
              as="article"
              key={spk.id}
              className="mva-speaker-card"
              intensity={5}
              style={{ borderTop: `3px solid ${spk.color_hex || '#8b5cf6'}` }}
            >
              <div className="mva-speaker-header">
                <div className="mva-speaker-identity">
                  <SpeakerAvatar3D
                    label={spk.display_name}
                    color={spk.color_hex || '#8b5cf6'}
                    index={idx}
                    size="lg"
                  />
                  <span>{spk.display_name}</span>
                </div>

                {!isEditing && (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => beginEdit(spk)}
                    aria-label={`Rename ${spk.display_name}`}
                  >
                    <Edit3 size={13} />
                    Rename
                  </button>
                )}
              </div>

              {isEditing && (
                <div className="mva-inline-edit-row">
                  <input
                    type="text"
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                    className="form-control"
                    aria-label={`Edit display name for ${spk.speaker_label}`}
                    maxLength={100}
                  />
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={savingId === spk.id}
                    onClick={() => handleSave(spk.id)}
                    aria-label="Save speaker name"
                  >
                    {savingId === spk.id ? <Loader2 size={13} className="spin" /> : <Check size={13} />}
                    Save
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setEditingId(null)}
                    aria-label="Cancel rename"
                  >
                    <X size={13} />
                  </button>
                </div>
              )}

              <div className="mva-speaker-meta">
                <span>ID: #{idx + 1} ({spk.speaker_label})</span>
                <span>Segments: {spk.segment_count}</span>
                {spk.total_duration_seconds != null && (
                  <span>Speaking: {spk.total_duration_seconds}s</span>
                )}
                <span>
                  Lang:{' '}
                  {spk.detected_languages?.length
                    ? spk.detected_languages.join(', ').toUpperCase()
                    : 'Auto'}
                </span>
              </div>
            </Tilt3DCard>
          );
        })}
      </div>
    </section>
  );
}
