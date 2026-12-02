import { Fragment, useState } from 'react';
import { Check, Copy, Download, Edit3 } from 'lucide-react';

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function HighlightedText({ text, query }) {
  const trimmed = (query || '').trim();
  if (!trimmed) {
    return <>{text}</>;
  }
  const regex = new RegExp(`(${escapeRegExp(trimmed)})`, 'gi');
  const parts = text.split(regex);
  return (
    <>
      {parts.map((part, idx) =>
        idx % 2 === 1 ? (
          <mark key={idx} className="search-highlight">
            {part}
          </mark>
        ) : (
          <Fragment key={idx}>{part}</Fragment>
        )
      )}
    </>
  );
}

export default function ScriptOutputPanel({
  title,
  badge,
  text,
  onChangeText,
  searchQuery = '',
  filenameStem = 'transcript',
  fileSuffix = 'output',
  emptyPlaceholder = '',
  actionNode = null,
}) {
  const [editing, setEditing] = useState(false);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in restricted context
    }
  };

  const handleDownload = () => {
    if (!text) return;
    const blob = new Blob([`${title}\n${'='.repeat(32)}\n\n${text}`], {
      type: 'text/plain;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${filenameStem}-${fileSuffix}.txt`;
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  };

  return (
    <section className="script-output-card" aria-label={title}>
      <div className="script-output-header">
        <div className="script-output-title-row">
          <h3>{title}</h3>
          {badge && <span className="script-badge">{badge}</span>}
        </div>

        <div className="script-output-actions">
          {actionNode}
          {text && (
            <>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleCopy}
                aria-label={`Copy ${title}`}
              >
                {copied ? <Check size={14} /> : <Copy size={14} />}
                {copied ? 'Copied' : 'Copy'}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setEditing((prev) => !prev)}
                aria-label={`Edit ${title}`}
              >
                <Edit3 size={14} />
                {editing ? 'Done' : 'Edit'}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleDownload}
                aria-label={`Download ${title}`}
              >
                <Download size={14} />
                Download
              </button>
            </>
          )}
        </div>
      </div>

      {!text ? (
        <p className="script-empty-note">{emptyPlaceholder}</p>
      ) : editing ? (
        <textarea
          value={text}
          onChange={(e) => onChangeText(e.target.value)}
          rows={5}
          className="form-control script-edit-textarea"
          aria-label={`${title} editor`}
        />
      ) : (
        <div className="transcript-output-box script-output-body">
          <HighlightedText text={text} query={searchQuery} />
        </div>
      )}
    </section>
  );
}
