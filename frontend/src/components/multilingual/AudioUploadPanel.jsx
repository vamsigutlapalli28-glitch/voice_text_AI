import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  FileAudio,
  Loader2,
  Mic,
  Pause,
  Play,
  RotateCcw,
  Sparkles,
  Square,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { useAudioRecorder } from '../../hooks/useAudioRecorder.js';
import AudioOrbVisualizer3D from '../3d/AudioOrbVisualizer3D.jsx';

const ALLOWED_EXTENSIONS = ['mp3', 'wav', 'm4a', 'flac', 'ogg', 'webm'];
const MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024;

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDuration(sec) {
  const total = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export default function AudioUploadPanel({
  selectedFile = null,
  onSelectFile = null,
  selectedFiles = null,
  onSelectFiles = null,
  isUploading,
  uploadProgress,
  batchStatusText = '',
  errorMessage,
  onClearError,
  onStartProcessing,
  children,
}) {
  const fileInputRef = useRef(null);
  const [inputMode, setInputMode] = useState('upload');
  const [isDragging, setIsDragging] = useState(false);
  const [previewUrl, setPreviewUrl] = useState('');
  const [audioDuration, setAudioDuration] = useState(null);

  const files = selectedFiles != null ? selectedFiles : selectedFile ? [selectedFile] : [];
  const primaryFile = files.length === 1 ? files[0] : null;

  const commitFiles = (nextFiles) => {
    if (onSelectFiles) {
      onSelectFiles(nextFiles);
    } else if (onSelectFile) {
      onSelectFile(nextFiles[0] || null);
    }
  };

  const {
    isSupported: micSupported,
    status: recStatus,
    error: micError,
    elapsedSeconds,
    recordedBlob,
    recordedFilename,
    recordedUrl,
    canPause,
    startRecording,
    pauseRecording,
    resumeRecording,
    stopRecording,
    resetRecording,
  } = useAudioRecorder();

  useEffect(() => {
    if (inputMode !== 'upload' || !primaryFile || typeof URL.createObjectURL !== 'function') {
      setPreviewUrl('');
      setAudioDuration(null);
      return undefined;
    }
    const url = URL.createObjectURL(primaryFile);
    setPreviewUrl(url);
    return () => {
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(url);
      }
    };
  }, [inputMode, primaryFile]);

  const validateAndAcceptFiles = (rawList) => {
    onClearError('');
    const candidates = Array.from(rawList || []).filter(Boolean);
    if (!candidates.length) return;

    const valid = [];
    const errors = [];
    for (const file of candidates) {
      const ext = file.name.split('.').pop()?.toLowerCase() || '';
      if (!ALLOWED_EXTENSIONS.includes(ext)) {
        errors.push(
          `${file.name}: Unsupported format '.${ext || 'unknown'}'. Upload MP3, WAV, M4A, FLAC, OGG, or WebM.`
        );
        continue;
      }
      if (file.size === 0) {
        errors.push(`${file.name}: Selected audio file is empty (0 bytes).`);
        continue;
      }
      if (file.size > MAX_FILE_SIZE_BYTES) {
        errors.push(`${file.name}: Audio file exceeds the 25 MB limit.`);
        continue;
      }
      valid.push(file);
    }

    if (errors.length > 0 && valid.length === 0) {
      commitFiles([]);
      onClearError(errors[0]);
      return;
    }

    if (errors.length > 0) {
      onClearError(errors.join(' '));
    }

    if (onSelectFiles) {
      const existingKeys = new Set(files.map((f) => `${f.name}:${f.size}:${f.lastModified}`));
      const dedupedNew = valid.filter((f) => !existingKeys.has(`${f.name}:${f.size}:${f.lastModified}`));
      commitFiles(files.length > 0 && valid.length > 0 ? [...files, ...dedupedNew] : valid);
    } else {
      commitFiles([valid[0]]);
    }
  };

  const handleUseRecordedClip = () => {
    if (!recordedBlob) return;
    const clipFile = new File([recordedBlob], recordedFilename || 'recorded-conversation.webm', {
      type: recordedBlob.type || 'audio/webm',
    });
    onClearError('');
    commitFiles([clipFile]);
  };

  const handleRemoveIndex = (index) => {
    const next = files.filter((_, i) => i !== index);
    commitFiles(next);
    if (next.length === 0) {
      setAudioDuration(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleClear = () => {
    commitFiles([]);
    onClearError('');
    setAudioDuration(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  return (
    <form className="card mva-card" onSubmit={onStartProcessing} aria-label="Multi-speaker audio upload">
      <div className="panel-header">
        <div className="panel-title-group">
          <UploadCloud size={18} className="accent-icon" />
          <h2>Conversation Audio Input</h2>
        </div>

        <div className="mva-mode-tabs" role="tablist" aria-label="Audio input source">
          <button
            type="button"
            role="tab"
            aria-selected={inputMode === 'upload'}
            className={`btn btn-sm ${inputMode === 'upload' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setInputMode('upload')}
          >
            <UploadCloud size={14} />
            Upload Audio
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={inputMode === 'record'}
            className={`btn btn-sm ${inputMode === 'record' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setInputMode('record')}
          >
            <Mic size={14} />
            Record Audio
          </button>
        </div>
      </div>

      <AudioOrbVisualizer3D
        compact
        active={isUploading || recStatus === 'recording'}
        label="3D Multi-Speaker Pipeline"
        status={isUploading ? 'Processing...' : files.length ? `${files.length} Queued` : 'Ready'}
      />

      {inputMode === 'upload' ? (
        <div
          className={`dropzone dropzone-3d ${isDragging ? 'dragging' : ''} ${files.length > 0 ? 'has-file' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            validateAndAcceptFiles(e.dataTransfer.files);
          }}
          onClick={() => fileInputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              fileInputRef.current?.click();
            }
          }}
          aria-label="Drop or browse conversation audio file"
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".mp3,.wav,.m4a,.flac,.ogg,.webm,audio/*"
            className="visually-hidden"
            onChange={(e) => validateAndAcceptFiles(e.target.files)}
          />
          <div className="dropzone-icon" aria-hidden="true">
            <UploadCloud size={26} />
          </div>
          <h3>
            {files.length > 1
              ? `${files.length} audio recordings queued (each processed separately)`
              : primaryFile
                ? primaryFile.name
                : 'Drag & drop one or more multi-speaker audio files'}
          </h3>
          <p>
            {primaryFile
              ? `${formatBytes(primaryFile.size)}${
                  audioDuration != null ? ` • Duration: ${formatDuration(audioDuration)}` : ''
                }`
              : 'MP3, WAV, M4A, FLAC, OGG, or WebM • Max 25 MB • Up to 15 min with diarization • Each file creates an isolated conversation'}
          </p>
          <span className="btn btn-secondary btn-sm">
            {files.length > 0 ? 'Add / Replace Audio Files' : 'Browse Files'}
          </span>
        </div>
      ) : (
        <div className="mva-recorder-box">
          <div className="mode-notice">
            <strong>Recorded Clip Batch Analysis:</strong> Live microphone capture records your
            conversation locally and submits the completed recording to the multi-speaker pipeline
            (real-time streaming diarization is not used here).
          </div>

          <div className="recorder-controls">
            {(recStatus === 'idle' || recStatus === 'stopped') && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!micSupported || isUploading}
                onClick={startRecording}
              >
                <Mic size={15} />
                {recStatus === 'stopped' ? 'Record New Clip' : 'Record Audio'}
              </button>
            )}
            {recStatus === 'recording' && canPause && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={pauseRecording}>
                <Pause size={15} />
                Pause
              </button>
            )}
            {recStatus === 'paused' && canPause && (
              <button type="button" className="btn btn-primary btn-sm" onClick={resumeRecording}>
                <Play size={15} />
                Resume
              </button>
            )}
            {(recStatus === 'recording' || recStatus === 'paused') && (
              <button type="button" className="btn btn-danger btn-sm" onClick={stopRecording}>
                <Square size={14} />
                Stop Recording
              </button>
            )}
            {recStatus === 'stopped' && recordedBlob && (
              <>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleUseRecordedClip}
                >
                  Use Clip ({formatDuration(elapsedSeconds)})
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    resetRecording();
                    handleClear();
                  }}
                >
                  <RotateCcw size={14} />
                  Discard
                </button>
              </>
            )}
          </div>

          {!micSupported && (
            <p className="field-hint">
              Microphone capture is unavailable in this browser; please upload a file instead.
            </p>
          )}
          {micError && (
            <div className="alert-error" role="alert">
              <AlertCircle size={16} />
              <span>{micError}</span>
            </div>
          )}
          {recordedUrl && recStatus === 'stopped' && (
            <audio controls src={recordedUrl} className="audio-player" />
          )}
        </div>
      )}

      {files.length > 1 && inputMode === 'upload' && (
        <div className="mva-batch-list" aria-label="Queued audio recordings">
          {files.map((file, idx) => (
            <div key={`${file.name}-${file.size}-${idx}`} className="mva-batch-item">
              <div className="audio-preview-file">
                <FileAudio size={15} className="accent-icon" />
                <span>{file.name}</span>
                <span className="mva-batch-meta">{formatBytes(file.size)}</span>
              </div>
              <button
                type="button"
                className="btn-icon-danger"
                onClick={() => handleRemoveIndex(idx)}
                aria-label={`Remove ${file.name}`}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      )}

      {primaryFile && previewUrl && inputMode === 'upload' && (
        <div className="audio-preview-box">
          <div className="audio-preview-header">
            <div className="audio-preview-file">
              <FileAudio size={16} className="accent-icon" />
              <span>{primaryFile.name}</span>
            </div>
            <button
              type="button"
              className="btn-icon-danger"
              onClick={handleClear}
              aria-label="Remove selected audio file"
            >
              <Trash2 size={15} />
            </button>
          </div>
          <audio
            controls
            src={previewUrl}
            className="audio-player"
            onLoadedMetadata={(e) => {
              const d = e.currentTarget.duration;
              if (Number.isFinite(d)) setAudioDuration(d);
            }}
          />
        </div>
      )}

      {children}

      {isUploading && (
        <div className="progress-panel" role="status" aria-live="polite">
          <div className="progress-labels">
            <span>
              {batchStatusText ||
                (uploadProgress < 100
                  ? `Uploading audio (${uploadProgress}%)...`
                  : 'Submitting conversation job...')}
            </span>
            <span>{uploadProgress}%</span>
          </div>
          <progress className="upload-progress" value={uploadProgress} max={100} />
        </div>
      )}

      {errorMessage && (
        <div className="alert-error" role="alert">
          <AlertCircle size={18} />
          <span>{errorMessage}</span>
        </div>
      )}

      <button
        type="submit"
        className="btn btn-primary btn-full"
        disabled={isUploading || files.length === 0}
      >
        {isUploading ? (
          <>
            <Loader2 size={17} className="spin" />
            {batchStatusText || 'Uploading Conversation...'}
          </>
        ) : (
          <>
            <Sparkles size={17} />
            {files.length > 1
              ? `Start Processing (${files.length} Files)`
              : 'Start Multi-Speaker Processing'}
          </>
        )}
      </button>
    </form>
  );
}
