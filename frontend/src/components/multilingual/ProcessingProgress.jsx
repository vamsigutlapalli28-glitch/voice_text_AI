import { AlertCircle, AlertTriangle, CheckCircle2, Clock, Loader2, RotateCcw } from 'lucide-react';

const STAGE_LABELS = {
  uploading: '1. Uploading audio',
  validating: '2. Validating audio',
  detecting_speakers: '3. Detecting speakers',
  transcribing: '4. Transcribing speech',
  identifying_languages: '5. Identifying languages',
  translating: '6. Translating segments',
  saving: '7. Saving conversation',
  completed: '8. Completed',
};

const STAGE_ORDER = [
  'uploading',
  'validating',
  'detecting_speakers',
  'transcribing',
  'identifying_languages',
  'translating',
  'saving',
  'completed',
];

export default function ProcessingProgress({
  conversation,
  onRetry,
  retrying = false,
}) {
  if (!conversation) return null;

  const { status, current_stage: stage, warning_message: warningMsg, error_message: errorMsg } = conversation;
  const isFailed = status === 'failed';
  const isFinished = status === 'completed' || status === 'completed_with_warnings';
  const activeIndex = Math.max(0, STAGE_ORDER.indexOf(stage));

  return (
    <section className="card mva-card" aria-label="Processing pipeline status">
      <div className="panel-header">
        <div className="panel-title-group">
          {isFailed ? (
            <AlertCircle size={18} style={{ color: '#f87171' }} />
          ) : isFinished ? (
            <CheckCircle2 size={18} style={{ color: '#34d399' }} />
          ) : (
            <Loader2 size={18} className="spin accent-icon" />
          )}
          <h2>
            {isFailed
              ? 'Processing Failed'
              : isFinished
                ? 'Conversation Ready'
                : `Processing: ${STAGE_LABELS[stage] || stage}`}
          </h2>
        </div>

        {(isFailed || status === 'completed_with_warnings') && onRetry && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={retrying}
            onClick={() => onRetry(conversation.id)}
          >
            {retrying ? <Loader2 size={14} className="spin" /> : <RotateCcw size={14} />}
            Retry Processing
          </button>
        )}
      </div>

      <div className="mva-stages-list">
        {STAGE_ORDER.map((key, idx) => {
          let pillClass = 'mva-stage-pill';
          if (isFailed && idx === activeIndex) {
            pillClass += ' failed';
          } else if (isFinished || idx < activeIndex) {
            pillClass += ' done';
          } else if (idx === activeIndex) {
            pillClass += ' active';
          }
          return (
            <div key={key} className={pillClass}>
              {idx < activeIndex || isFinished ? (
                <CheckCircle2 size={14} />
              ) : isFailed && idx === activeIndex ? (
                <AlertCircle size={14} />
              ) : idx === activeIndex ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Clock size={14} />
              )}
              <span>{STAGE_LABELS[key]}</span>
            </div>
          );
        })}
      </div>

      {warningMsg && (
        <div className="alert-warning" role="status">
          <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: '2px' }} />
          <span>{warningMsg}</span>
        </div>
      )}

      {errorMsg && (
        <div className="alert-error" role="alert">
          <AlertCircle size={18} />
          <span>{errorMsg}</span>
        </div>
      )}
    </section>
  );
}
