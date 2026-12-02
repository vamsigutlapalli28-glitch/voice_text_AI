import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Loader2,
  Mic,
  Pause,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Square,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import TranscriptionResultCard from '../components/TranscriptionResultCard.jsx';
import {
  buildSpeechLanguageOptions,
  isRomanLanguageChoice,
  stripRomanSuffix,
} from '../constants/languages.js';
import { useAuth } from '../context/AuthContext.jsx';
import { useAudioRecorder } from '../hooks/useAudioRecorder.js';
import { useSessionTranscripts } from '../hooks/useSessionTranscripts.js';
import {
  extractApiErrorMessage,
  fetchSupportedLanguages,
  transcribeLiveAudio,
  transliterateText,
} from '../services/api.js';

const MODEL_OPTIONS = [
  { value: 'gpt-transcribe', label: 'gpt-transcribe (Recommended • Auto Language Detection)' },
  { value: 'gpt-4o-transcribe', label: 'gpt-4o-transcribe (High Accuracy + Confidence)' },
  { value: 'gpt-4o-mini-transcribe', label: 'gpt-4o-mini-transcribe (Fast + Confidence)' },
  { value: 'whisper-1', label: 'whisper-1 (Verbose Timestamps & Segments)' },
  { value: 'gpt-4o-transcribe-diarize', label: 'gpt-4o-transcribe-diarize (Speaker Labels)' },
];

const DEFAULT_LANGUAGES = [
  { code: 'en', name: 'English', native_name: 'English' },
  { code: 'te', name: 'Telugu', native_name: 'తెలుగు' },
  { code: 'hi', name: 'Hindi', native_name: 'हिन्दी' },
  { code: 'ta', name: 'Tamil', native_name: 'தமிழ்' },
  { code: 'kn', name: 'Kannada', native_name: 'ಕನ್ನಡ' },
  { code: 'ml', name: 'Malayalam', native_name: 'മലയാളം' },
  { code: 'bn', name: 'Bengali', native_name: 'বাংলা' },
  { code: 'mr', name: 'Marathi', native_name: 'मराठी' },
];

function formatTimer(totalSeconds) {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export default function LiveTranscribePage() {
  const canvasRef = useRef(null);
  const { user } = useAuth();
  const { addTranscript } = useSessionTranscripts();

  const {
    isSupported,
    status,
    permissionState,
    error: micError,
    elapsedSeconds,
    recordedBlob,
    recordedFilename,
    recordedUrl,
    canPause,
    audioLevels,
    startRecording,
    pauseRecording,
    resumeRecording,
    stopRecording,
    resetRecording,
  } = useAudioRecorder();

  const [languages, setLanguages] = useState(DEFAULT_LANGUAGES);
  const [language, setLanguage] = useState(user?.preferred_language || 'auto');
  const [model, setModel] = useState(user?.default_model || 'gpt-transcribe');
  const [isProcessing, setIsProcessing] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [apiError, setApiError] = useState('');
  const [result, setResult] = useState(null);

  useEffect(() => {
    let active = true;
    fetchSupportedLanguages()
      .then((data) => {
        if (active && data?.languages?.length) {
          setLanguages(data.languages);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  // Draw live Web Audio waveform onto HTML5 canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const { width, height } = canvas;
    ctx.clearRect(0, 0, width, height);

    const gradient = ctx.createLinearGradient(0, 0, width, height);
    gradient.addColorStop(0, '#7c3aed');
    gradient.addColorStop(1, '#3b82f6');
    ctx.fillStyle = gradient;

    const barCount = audioLevels.length;
    const gap = 6;
    const barWidth = Math.max(4, (width - gap * (barCount - 1)) / barCount);

    audioLevels.forEach((level, idx) => {
      const barHeight = Math.max(8, level * (height - 16));
      const x = idx * (barWidth + gap);
      const y = (height - barHeight) / 2;
      ctx.beginPath();
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, barWidth, barHeight, 4);
      } else {
        ctx.rect(x, y, barWidth, barHeight);
      }
      ctx.fill();
    });
  }, [audioLevels]);

  const handleReset = () => {
    resetRecording();
    setResult(null);
    setApiError('');
    setUploadProgress(0);
  };

  const speechLanguageOptions = useMemo(
    () => buildSpeechLanguageOptions(languages),
    [languages]
  );

  const handleTranscribeRecording = async () => {
    if (!recordedBlob) {
      setApiError('Record audio with your microphone before submitting.');
      return;
    }

    setIsProcessing(true);
    setApiError('');
    setResult(null);
    setUploadProgress(0);

    const romanSelected = isRomanLanguageChoice(language);
    const baseLanguage = stripRomanSuffix(language);

    try {
      let data = await transcribeLiveAudio({
        file: recordedBlob,
        filename: recordedFilename || 'live-recording.webm',
        language: baseLanguage,
        model,
        onUploadProgress: setUploadProgress,
      });

      if (romanSelected && data?.transcript_text) {
        try {
          const translit = await transliterateText({
            text: data.transcript_text,
            language: baseLanguage,
            transcriptionId: data.id || null,
          });
          data = {
            ...data,
            romanized_text: translit.romanized_text,
            preferred_output_mode: 'romanized',
          };
        } catch (translitErr) {
          setApiError(
            `Transcribed native text, but Romanization failed: ${extractApiErrorMessage(translitErr)}`
          );
        }
      }

      setResult(data);
      addTranscript(data);
    } catch (err) {
      setApiError(extractApiErrorMessage(err));
    } finally {
      setIsProcessing(false);
    }
  };

  const statusLabel =
    status === 'recording'
      ? 'Recording Live'
      : status === 'paused'
        ? 'Paused'
        : status === 'stopped'
          ? 'Clip Ready'
          : 'Ready';

  return (
    <DashboardLayout
      title="Live Speech-to-Text"
      subtitle="Capture microphone speech via MediaRecorder and transcribe online via batch cloud processing."
    >
      <div className="transcription-grid">
        {/* Left Column: Recorder Interface */}
        <section className="card transcription-panel" aria-label="Microphone recorder">
          <div className="recorder-header-row">
            <div className="recorder-status-group">
              <span
                className={`recorder-dot ${status === 'recording' ? 'active' : ''} ${
                  status === 'paused' ? 'paused' : ''
                }`}
                aria-hidden="true"
              />
              <span className="recorder-status-text">{statusLabel}</span>
            </div>

            <span className="permission-badge">
              Mic Permission: <strong>{permissionState}</strong>
            </span>
          </div>

          <div className="mode-notice">
            <strong>Batch Microphone Mode:</strong> Audio is captured in your browser and sent to
            the online FastAPI backend once stopped. Real-time streaming is reserved for a future
            phase.
          </div>

          {/* Timer + Canvas Waveform */}
          <div className="recorder-stage">
            <div className="recorder-timer" aria-live="off">
              {formatTimer(elapsedSeconds)}
            </div>
            <canvas
              ref={canvasRef}
              width={640}
              height={110}
              className="recorder-canvas"
              aria-label="Microphone audio waveform visualization"
            />
          </div>

          {/* Recorder Controls */}
          <div className="recorder-controls">
            {(status === 'idle' || status === 'stopped') && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={!isSupported || isProcessing}
                onClick={startRecording}
              >
                <Mic size={18} />
                {status === 'stopped' ? 'Record New Clip' : 'Start Recording'}
              </button>
            )}

            {status === 'recording' && canPause && (
              <button type="button" className="btn btn-secondary" onClick={pauseRecording}>
                <Pause size={18} />
                Pause
              </button>
            )}

            {status === 'paused' && canPause && (
              <button type="button" className="btn btn-primary" onClick={resumeRecording}>
                <Play size={18} />
                Resume
              </button>
            )}

            {(status === 'recording' || status === 'paused') && (
              <button type="button" className="btn btn-danger" onClick={stopRecording}>
                <Square size={16} />
                Stop Recording
              </button>
            )}

            {status === 'stopped' && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isProcessing}
                onClick={handleReset}
              >
                <RotateCcw size={16} />
                Discard
              </button>
            )}
          </div>

          {!isSupported && (
            <div className="alert-error" role="alert">
              <ShieldAlert size={18} />
              <span>
                Your browser does not support MediaRecorder microphone capture. Use Audio-to-Text
                file upload instead.
              </span>
            </div>
          )}

          {micError && (
            <div className="alert-error" role="alert">
              <AlertCircle size={18} />
              <span>{micError}</span>
            </div>
          )}

          {/* Recorded Clip Preview */}
          {recordedUrl && status === 'stopped' && (
            <div className="audio-preview-box">
              <div className="audio-preview-header">
                <div className="audio-preview-file">
                  <Mic size={18} className="accent-icon" />
                  <span>{recordedFilename}</span>
                </div>
                <span className="activity-badge">{formatTimer(elapsedSeconds)}</span>
              </div>
              <audio controls src={recordedUrl} className="audio-player" />
            </div>
          )}

          {/* Language & Model Controls */}
          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="live-language-select">Spoken Language</label>
              <select
                id="live-language-select"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="form-control"
              >
                {speechLanguageOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-field">
              <label htmlFor="live-model-select">Online AI Model</label>
              <select
                id="live-model-select"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="form-control"
              >
                {MODEL_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {isProcessing && (
            <div className="progress-panel" role="status" aria-live="polite">
              <div className="progress-labels">
                <span>
                  {uploadProgress < 100
                    ? `Sending recording (${uploadProgress}%)...`
                    : 'Transcribing with online OpenAI Audio API...'}
                </span>
                <span>{uploadProgress}%</span>
              </div>
              <progress className="upload-progress" value={uploadProgress} max={100} />
            </div>
          )}

          {apiError && (
            <div className="alert-error" role="alert">
              <AlertCircle size={18} />
              <span>{apiError}</span>
            </div>
          )}

          <button
            type="button"
            className="btn btn-primary btn-full"
            disabled={!recordedBlob || status !== 'stopped' || isProcessing}
            onClick={handleTranscribeRecording}
          >
            {isProcessing ? (
              <>
                <Loader2 size={18} className="spin" />
                Transcribing Recording...
              </>
            ) : (
              <>
                <Sparkles size={18} />
                Transcribe Recorded Audio
              </>
            )}
          </button>
        </section>

        {/* Right Column: Shared Result Card */}
        <TranscriptionResultCard
          result={result}
          emptyTitle="Record speech to transcribe online"
          emptyDescription="Click Start Recording, speak into your microphone, stop when finished, preview your audio, and click Transcribe Recorded Audio."
        />
      </div>
    </DashboardLayout>
  );
}
