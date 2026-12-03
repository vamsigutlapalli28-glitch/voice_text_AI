import { Mic } from 'lucide-react';

const BAR_HEIGHTS = [32, 68, 48, 92, 62, 86, 44, 98, 58, 82, 46, 90, 64, 76, 40, 70];

export default function AudioOrbVisualizer3D({
  active = true,
  compact = false,
  label = 'Neural Acoustic Matrix',
  status = 'Ready',
  showMic = true,
}) {
  return (
    <div className={`audio-orb-stage ${compact ? 'compact' : ''} ${active ? 'active' : ''}`}>
      <div className="audio-orb-header">
        <span className="audio-orb-title">{label}</span>
        <span className="audio-orb-status">{status}</span>
      </div>

      <div className="audio-orb-body">
        {showMic && (
          <div className="mic-3d-pedestal" aria-hidden="true">
            <span className="mic-3d-ring mic-3d-ring-outer" />
            <span className="mic-3d-ring mic-3d-ring-inner" />
            <span className="mic-3d-core">
              <Mic size={compact ? 16 : 20} />
            </span>
          </div>
        )}

        <div className="waveform-3d-bars" aria-hidden="true">
          {BAR_HEIGHTS.map((heightPct, idx) => (
            <span
              key={idx}
              className="waveform-3d-bar"
              style={{
                '--bar-height': `${heightPct}%`,
                '--bar-delay': `${(idx * 0.07).toFixed(2)}s`,
              }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
