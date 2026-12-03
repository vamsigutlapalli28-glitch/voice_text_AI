import { Clock, FolderOpen, Trash2, Users } from 'lucide-react';

export default function ConversationHistory({
  conversations = [],
  selectedId = null,
  loading = false,
  onSelectConversation,
  onDeleteConversation,
}) {
  return (
    <section className="card mva-card" aria-label="Conversation history">
      <div className="panel-header">
        <div className="panel-title-group">
          <Clock size={18} className="accent-icon" />
          <h2>Recent Conversations ({conversations.length})</h2>
        </div>
      </div>

      {loading ? (
        <p className="field-hint">Loading saved conversations...</p>
      ) : conversations.length === 0 ? (
        <p className="field-hint">
          No multi-speaker conversations saved yet. Process an audio recording to view it here.
        </p>
      ) : (
        <div className="mva-history-list">
          {conversations.map((item) => (
            <div
              key={item.id}
              className={`mva-history-item ${item.id === selectedId ? 'selected' : ''}`}
            >
              <div>
                <strong>{item.title}</strong>
                <div className="mva-speaker-meta" style={{ marginTop: '4px' }}>
                  <span>
                    <Users size={12} style={{ verticalAlign: 'middle' }} /> {item.speaker_count}{' '}
                    speakers
                  </span>
                  <span>{item.segment_count} turns</span>
                  <span>Status: {item.status}</span>
                  <span>Target: {item.target_language.toUpperCase()}</span>
                </div>
              </div>

              <div className="mva-inline-edit-row">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onSelectConversation(item.id)}
                >
                  <FolderOpen size={14} />
                  Open
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={() => onDeleteConversation(item.id)}
                  aria-label={`Delete conversation ${item.title}`}
                >
                  <Trash2 size={14} />
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
