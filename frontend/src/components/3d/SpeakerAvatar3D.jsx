const FALLBACK_COLORS = [
  '#8b5cf6',
  '#3b82f6',
  '#10b981',
  '#f59e0b',
  '#ec4899',
  '#06b6d4',
  '#f97316',
  '#84cc16',
];

function getInitials(label, index = 0) {
  const cleaned = String(label || '').trim();
  if (!cleaned) return `S${index + 1}`;
  if (/^unattributed/i.test(cleaned)) return '?';
  const spkNum = cleaned.match(/^(?:speaker|spk)[ _-]?(\d+)/i);
  if (spkNum) return `S${spkNum[1]}`;
  const words = cleaned.split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function resolveSpeakerColor(speaker, index = 0) {
  if (speaker?.color_hex) return speaker.color_hex;
  const label = String(speaker || '').trim();
  if (/^unattributed/i.test(label)) return '#64748b';
  const numMatch = label.match(/(\d+)/);
  if (numMatch) {
    const pos = Math.max(0, Number(numMatch[1]) - 1);
    return FALLBACK_COLORS[pos % FALLBACK_COLORS.length];
  }
  return FALLBACK_COLORS[index % FALLBACK_COLORS.length];
}

export default function SpeakerAvatar3D({
  label = 'Speaker 1',
  color = null,
  index = 0,
  size = 'md',
  active = false,
}) {
  const accent = color || resolveSpeakerColor(label, index);
  const badge = getInitials(label, index);
  const isUnattributed = /^unattributed/i.test(String(label || '').trim());

  return (
    <span
      className={`speaker-avatar-3d size-${size} ${active ? 'is-speaking' : ''} ${
        isUnattributed ? 'is-unattributed' : ''
      }`}
      style={{ '--avatar-color': accent }}
      aria-hidden="true"
    >
      <span className="speaker-avatar-orbit" />
      <span className="speaker-avatar-core">
        <span className="speaker-avatar-gloss" />
        <span className="speaker-avatar-text">{badge}</span>
      </span>
    </span>
  );
}
