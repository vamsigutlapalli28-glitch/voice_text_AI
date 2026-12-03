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
  selectedFile,
  onSelectFile,
  isUploading,
  uploadProgress,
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
    if (inputMode !== 'upload' || !selectedFile || typeof URL.createObjectURL !== 'function') {
      setPreviewUrl('');
      setAudioDuration(null);
      return undefined;
    }
    const url = URL.createObjectURL(selectedFile);
    setPreviewUrl(url);
    return () => {
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(url);
      }
    };
  }, [inputMode, selectedFile]);

  const validateFile = (file) => {
    onClearError('');
    if (!file) return;

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      onSelectFile(null);
      onClearError(
        `Unsupported format '.${ext || 'unknown'}'. Upload MP3, WAV, M4A, FLAC, OGG, or WebM.`
      );
      return;
    }
    if (file.size === 0) {
      onSelectFile(null);
      onClearError('Selected audio file is empty (0 bytes).');
      return;
    }
    if (file.size > MAX_FILE_SIZE_BYTES) {
      onSelectFile(null);
      onClearError('Audio file exceeds the 25 MB limit.');
      return;
    }
    onSelectFile(file);
  };

  const handleUseRecordedClip = () => {
    if (!recordedBlob) return;
    const clipFile = new File([recordedBlob], recordedFilename || 'recorded-conversation.webm', {
      type: recordedBlob.type || 'audio/webm',
    });
    onClearError('');
    onSelectFile(clipFile);
  };

  const handleClear = () => {
    onSelectFile(null);
    onClearError('');
    setAudioDuration(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const activeFile = selectedFile;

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

      {inputMode === 'upload' ? (
        <div
          className={`dropzone ${isDragging ? 'dragging' : ''} ${activeFile ? 'has-file' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            validateFile(e.dataTransfer.files?.[0]);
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
            accept=".mp3,.wav,.m4a,.flac,.ogg,.webm,audio/*"
            className="visually-hidden"
            onChange={(e) => validateFile(e.target.files?.[0])}
          />
          <div className="dropzone-icon" aria-hidden="true">
            <UploadCloud size={26} />
          </div>
          <h3>{activeFile ? activeFile.name : 'Drag & drop multi-speaker audio here'}</h3>
          <p>
            {activeFile
              ? `${formatBytes(activeFile.size)}${
                  audioDuration != null ? ` • Duration: ${formatDuration(audioDuration)}` : ''
                }`
              : 'MP3, WAV, M4A, FLAC, OGG, or WebM • Max 25 MB • Up to 15 min with diarization'}
          </p>
          <span className="btn btn-secondary btn-sm">
            {activeFile ? 'Replace File' : 'Browse Files'}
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

      {activeFile && previewUrl && inputMode === 'upload' && (
        <div className="audio-preview-box">
          <div className="audio-preview-header">
            <div className="audio-preview-file">
              <FileAudio size={16} className="accent-icon" />
              <span>{activeFile.name}</span>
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
              {uploadProgress < 100
                ? `Uploading audio (${uploadProgress}%)...`
                : 'Submitting conversation job...'}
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
        disabled={isUploading || !activeFile}
      >
        {isUploading ? (
          <>
            <Loader2 size={17} className="spin" />
            Uploading Conversation...
          </>
        ) : (
          <>
            <Sparkles size={17} />
            Start Multi-Speaker Processing
          </>
        )}
      </button>
    </form>
  );
}
