import { AudioLines, Pause, Play } from 'lucide-react';

function formatClock(sec) {
  if (sec == null || !Number.isFinite(sec)) return '--:--';
  const mins = Math.floor(sec / 60);
  const secs = Math.floor(sec % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export default function SpeakerTimeline({
  audioRef,
  audioUrl,
  audioUnavailableMessage = '',
  durationSeconds,
  currentTime,
  isPlaying,
  onTogglePlay,
  onTimeUpdate,
  onPlayStateChange,
  segments = [],
  activeSegmentId,
  onSelectSegment,
}) {
  if (!segments.length && !audioUrl) return null;

  const totalDuration =
    durationSeconds ||
    segments.reduce((acc, s) => Math.max(acc, s.end_time || 0), 0) ||
    1;

  return (
    <section className="card mva-card" aria-label="Audio playback and speaker timeline">
      <div className="panel-header">
        <div className="panel-title-group">
          <AudioLines size={18} className="accent-icon" />
          <h2>Audio Playback &amp; Speaker Timeline</h2>
        </div>
        <span className="result-pill">
          {formatClock(currentTime)} / {formatClock(totalDuration)}
        </span>
      </div>

      <div className="mva-audio-bar">
        {audioUrl ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={onTogglePlay}
              aria-label={isPlaying ? 'Pause conversation audio' : 'Play conversation audio'}
            >
              {isPlaying ? <Pause size={15} /> : <Play size={15} />}
              {isPlaying ? 'Pause' : 'Play Audio'}
            </button>

            <audio
              ref={audioRef}
              controls
              src={audioUrl}
              className="audio-player"
              style={{ flex: 1, minWidth: '220px' }}
              onTimeUpdate={(e) => onTimeUpdate(e.currentTarget.currentTime)}
              onPlay={() => onPlayStateChange(true)}
              onPause={() => onPlayStateChange(false)}
              onEnded={() => onPlayStateChange(false)}
            />
          </div>
        ) : (
          <p className="field-hint">
            {audioUnavailableMessage ||
              'Audio stream is unavailable for this archived conversation; speaker navigation remains interactive.'}
          </p>
        )}

        {segments.length > 0 && (
          <div className="mva-timeline-track" role="navigation" aria-label="Speaker timeline segments">
            {segments.map((seg) => {
              const segDur =
                seg.start_time != null && seg.end_time != null && seg.end_time > seg.start_time
                  ? seg.end_time - seg.start_time
                  : totalDuration / segments.length;
              const widthPct = Math.max(8, Math.round((segDur / totalDuration) * 100));
              const isActive = seg.id === activeSegmentId;
              return (
                <button
                  key={seg.id}
                  type="button"
                  onClick={() => onSelectSegment(seg)}
                  className={`mva-timeline-block ${isActive ? 'active' : ''}`}
                  style={{
                    backgroundColor: seg.speaker_color || '#8b5cf6',
                    flexGrow: widthPct,
                  }}
                  title={`#${seg.sequence_number} ${seg.speaker_display_name}${
                    seg.start_time != null ? ` (${seg.start_time.toFixed(1)}s)` : ''
                  }`}
                >
                  #{seg.sequence_number} {seg.speaker_display_name}
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
