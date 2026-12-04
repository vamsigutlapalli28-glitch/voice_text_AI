import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Globe,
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
import AudioOrbVisualizer3D from '../components/3d/AudioOrbVisualizer3D.jsx';
import ConversationExport from '../components/multilingual/ConversationExport.jsx';
import ProcessingProgress from '../components/multilingual/ProcessingProgress.jsx';
import SpeakerSummary from '../components/multilingual/SpeakerSummary.jsx';
import SpeakerTimeline from '../components/multilingual/SpeakerTimeline.jsx';
import SpeakerTranscript from '../components/multilingual/SpeakerTranscript.jsx';
import TranslationPanel from '../components/multilingual/TranslationPanel.jsx';
import {
  GEMINI_MODEL_OPTIONS,
  buildSpeechLanguageOptions,
  isRomanLanguageChoice,
  normalizeGeminiModel,
  stripRomanSuffix,
} from '../constants/languages.js';
import { useAuth } from '../context/AuthContext.jsx';
import { useAudioRecorder } from '../hooks/useAudioRecorder.js';
import {
  createMultilingualConversation,
  exportMultilingualConversation,
  extractApiErrorMessage,
  fetchConversationAudioBlobUrl,
  fetchMultilingualConversationDetail,
  fetchMultilingualConversationStatus,
  fetchSupportedLanguages,
  retryMultilingualConversation,
  romanizeConversationSegment,
  romanizeMultilingualConversation,
  translateConversationSegment,
  translateMultilingualConversation,
  updateConversationSegment,
  updateConversationSegmentLanguage,
  updateConversationSpeaker,
} from '../services/api.js';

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

const TARGET_LANGUAGES = [
  { code: 'en', label: 'English' },
  { code: 'te', label: 'Telugu (తెలుగు)' },
  { code: 'hi', label: 'Hindi (हिन्दी)' },
  { code: 'ta', label: 'Tamil (தமிழ்)' },
  { code: 'kn', label: 'Kannada (ಕನ್ನಡ)' },
  { code: 'ml', label: 'Malayalam (മലയാളം)' },
  { code: 'es', label: 'Spanish' },
  { code: 'fr', label: 'French' },
  { code: 'de', label: 'German' },
];

function formatTimer(totalSeconds) {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function createIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  }
  return `${Date.now()}${Math.random().toString(16).slice(2, 14)}`;
}

export default function LiveTranscribePage() {
  const canvasRef = useRef(null);
  const audioRef = useRef(null);
  const pollTimerRef = useRef(null);
  const { user } = useAuth();

  const {
    isSupported,
    status,
    permissionState,
    error: micError,
    elapsedSeconds,
    recordedBlob,
    recordedFilename,
    recordedMimeType,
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
  const [targetLanguage, setTargetLanguage] = useState('en');
  const [autoTranslate, setAutoTranslate] = useState(true);
  const [model, setModel] = useState(normalizeGeminiModel(user?.default_model));

  const [isProcessing, setIsProcessing] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [apiError, setApiError] = useState('');
  const [conversation, setConversation] = useState(null);
  const [retrying, setRetrying] = useState(false);
  const [translatingAll, setTranslatingAll] = useState(false);
  const [romanizingAll, setRomanizingAll] = useState(false);
  const [romanizeOnComplete, setRomanizeOnComplete] = useState(false);

  const [playbackUrl, setPlaybackUrl] = useState('');
  const [audioUnavailableMessage, setAudioUnavailableMessage] = useState('');
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);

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
    if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent || '')) return;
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

  const loadConversationDetail = useCallback(async (convId) => {
    const detail = await fetchMultilingualConversationDetail(convId);
    setConversation(detail);
    return detail;
  }, []);

  // Load authenticated stored audio URL whenever active conversation finishes
  useEffect(() => {
    let cancelled = false;
    let createdObjectUrl = '';

    setPlaybackUrl('');
    setAudioUnavailableMessage('');
    setCurrentTime(0);
    setIsPlaying(false);

    if (!conversation?.id || !conversation?.audio_available) {
      return undefined;
    }

    fetchConversationAudioBlobUrl(conversation.id)
      .then((url) => {
        if (cancelled) {
          if (typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url);
          return;
        }
        createdObjectUrl = url;
        setPlaybackUrl(url);
      })
      .catch((err) => {
        if (!cancelled) {
          setAudioUnavailableMessage(extractApiErrorMessage(err));
        }
      });

    return () => {
      cancelled = true;
      if (createdObjectUrl && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(createdObjectUrl);
      }
    };
  }, [conversation?.id, conversation?.audio_available]);

  // Poll stage-based diarization job status while queued/processing
  useEffect(() => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    const convId = conversation?.id;
    const jobStatus = conversation?.status;
    if (!convId || (jobStatus !== 'queued' && jobStatus !== 'processing')) {
      return undefined;
    }

    let cancelled = false;
    const poll = async () => {
      try {
        const nextStatus = await fetchMultilingualConversationStatus(convId);
        if (cancelled) return;
        setConversation((prev) => (prev && prev.id === convId ? { ...prev, ...nextStatus } : prev));
        if (nextStatus.status !== 'queued' && nextStatus.status !== 'processing') {
          let detail = await loadConversationDetail(convId);
          if (
            romanizeOnComplete &&
            detail?.segments?.length > 0 &&
            (nextStatus.status === 'completed' || nextStatus.status === 'completed_with_warnings')
          ) {
            try {
              detail = await romanizeMultilingualConversation(convId, { force: true });
              if (!cancelled) setConversation(detail);
            } catch (romErr) {
              if (!cancelled) {
                setApiError(
                  `Transcribed speakers, but Romanization failed: ${extractApiErrorMessage(romErr)}`
                );
              }
            } finally {
              if (!cancelled) setRomanizeOnComplete(false);
            }
          }
          return;
        }
        pollTimerRef.current = setTimeout(poll, 1400);
      } catch {
        if (!cancelled) {
          pollTimerRef.current = setTimeout(poll, 2400);
        }
      }
    };

    pollTimerRef.current = setTimeout(poll, 1000);
    return () => {
      cancelled = true;
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [conversation?.id, conversation?.status, loadConversationDetail, romanizeOnComplete]);

  const handleReset = () => {
    resetRecording();
    setConversation(null);
    setApiError('');
    setUploadProgress(0);
    setRomanizeOnComplete(false);
  };

  const speechLanguageOptions = useMemo(
    () => buildSpeechLanguageOptions(languages),
    [languages]
  );

  const handleTranscribeRecording = async () => {
    if (isProcessing) return;
    if (!recordedBlob) {
      setApiError('Record audio with your microphone before submitting.');
      return;
    }
    if (recordedBlob.size === 0) {
      setApiError('Recorded audio is empty (0 bytes). Please speak into your microphone and try again.');
      return;
    }

    setIsProcessing(true);
    setApiError('');
    setConversation(null);
    setUploadProgress(0);

    const romanSelected = isRomanLanguageChoice(language);
    const baseLanguage = stripRomanSuffix(language);
    setRomanizeOnComplete(romanSelected);

    const fileName = recordedFilename || 'live-recording.webm';
    const mimeType = recordedBlob.type || recordedMimeType || 'audio/webm';
    const recordedFile =
      recordedBlob instanceof File
        ? recordedBlob
        : new File([recordedBlob], fileName, { type: mimeType });

    try {
      let detail = await createMultilingualConversation({
        file: recordedFile,
        filename: fileName,
        title: `Live Recording (${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })})`,
        targetLanguage,
        languageMode: baseLanguage || 'auto',
        autoTranslate,
        durationSeconds: elapsedSeconds,
        model,
        idempotencyKey: createIdempotencyKey(),
        onUploadProgress: setUploadProgress,
      });

      // Handle immediate synchronous completion in tests or fast responses cleanly
      if (
        romanSelected &&
        detail?.segments?.length > 0 &&
        (detail.status === 'completed' || detail.status === 'completed_with_warnings')
      ) {
        try {
          detail = await romanizeMultilingualConversation(detail.id, { force: true });
          setRomanizeOnComplete(false);
        } catch (romErr) {
          setApiError(
            `Transcribed speakers, but Romanization failed: ${extractApiErrorMessage(romErr)}`
          );
          setRomanizeOnComplete(false);
        }
      }

      setConversation(detail);
    } catch (err) {
      setRomanizeOnComplete(false);
      setApiError(extractApiErrorMessage(err));
    } finally {
      setIsProcessing(false);
    }
  };

  const handleRetry = async (conversationId) => {
    setRetrying(true);
    setApiError('');
    try {
      const statusResp = await retryMultilingualConversation(conversationId);
      setConversation((prev) => (prev ? { ...prev, ...statusResp } : prev));
    } catch (err) {
      setApiError(extractApiErrorMessage(err));
    } finally {
      setRetrying(false);
    }
  };

  const handleRenameSpeaker = async (speakerId, payload) => {
    try {
      await updateConversationSpeaker(speakerId, payload);
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleSaveSegmentText = async (segmentId, originalText) => {
    try {
      await updateConversationSegment(segmentId, { original_text: originalText });
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleChangeSegmentSpeaker = async (segmentId, speakerId) => {
    try {
      await updateConversationSegment(segmentId, { speaker_id: speakerId });
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleChangeSegmentLanguage = async (segmentId, langCode) => {
    try {
      await updateConversationSegmentLanguage(segmentId, langCode);
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleRetranslateSegment = async (segmentId, lang) => {
    try {
      await translateConversationSegment(segmentId, lang);
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleTranslateAll = async (conversationId, opts) => {
    setTranslatingAll(true);
    setApiError('');
    try {
      const updated = await translateMultilingualConversation(conversationId, opts);
      setConversation(updated);
    } catch (err) {
      setApiError(extractApiErrorMessage(err));
    } finally {
      setTranslatingAll(false);
    }
  };

  const handleRomanizeSegment = async (segmentId, langCode) => {
    try {
      await romanizeConversationSegment(segmentId, langCode);
      if (conversation?.id) {
        await loadConversationDetail(conversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleRomanizeAll = async () => {
    if (!conversation?.id) return;
    setRomanizingAll(true);
    setApiError('');
    try {
      const updated = await romanizeMultilingualConversation(conversation.id, { force: true });
      setConversation(updated);
    } catch (err) {
      setApiError(extractApiErrorMessage(err));
    } finally {
      setRomanizingAll(false);
    }
  };

  const handleExport = async (conversationId, fmt, convTitle) => {
    try {
      await exportMultilingualConversation(conversationId, fmt, convTitle);
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const activeSegmentId = useMemo(() => {
    const segs = conversation?.segments || [];
    const hit = segs.find(
      (s) =>
        s.start_time != null &&
        s.end_time != null &&
        currentTime >= s.start_time &&
        currentTime <= s.end_time
    );
    return hit ? hit.id : null;
  }, [conversation?.segments, currentTime]);

  const handlePlaySegment = (segment) => {
    if (!audioRef.current) return;
    if (segment.start_time != null) {
      audioRef.current.currentTime = segment.start_time;
      setCurrentTime(segment.start_time);
    }
    if (typeof audioRef.current.play === 'function') {
      const p = audioRef.current.play();
      if (p && typeof p.catch === 'function') p.catch(() => {});
    }
  };

  const handleTogglePlay = () => {
    if (!audioRef.current) return;
    if (audioRef.current.paused) {
      const p = audioRef.current.play();
      if (p && typeof p.catch === 'function') p.catch(() => {});
    } else {
      audioRef.current.pause();
    }
  };

  const statusLabel =
    status === 'recording'
      ? 'Recording Clip'
      : status === 'paused'
        ? 'Paused'
        : status === 'stopped'
          ? 'Clip Ready'
          : 'Ready';

  const isJobRunning =
    isProcessing || conversation?.status === 'queued' || conversation?.status === 'processing';

  return (
    <DashboardLayout
      title="Live Speech-to-Text"
      subtitle="Capture multi-speaker microphone speech via MediaRecorder and process speaker diarization, Romanization, and translations once stopped."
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
            the online FastAPI diarization pipeline once stopped. Real-time streaming is reserved for
            a future phase.
          </div>

          {/* Timer + Canvas Waveform */}
          <AudioOrbVisualizer3D
            compact
            active={status === 'recording' || isJobRunning}
            label="3D Live Microphone Array"
            status={statusLabel}
          />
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
                <span className="activity-badge">
                  {formatTimer(elapsedSeconds)}
                  {recordedMimeType ? ` • ${recordedMimeType.split(';')[0]}` : ''}
                </span>
              </div>
              <audio controls src={recordedUrl} className="audio-player" />
            </div>
          )}

          {/* Language, Target Translation & Model Controls */}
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
              <label htmlFor="live-model-select">Online Gemini Model</label>
              <select
                id="live-model-select"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="form-control"
              >
                {GEMINI_MODEL_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="live-target-language">Target Translation</label>
              <select
                id="live-target-language"
                value={targetLanguage}
                onChange={(e) => setTargetLanguage(e.target.value)}
                className="form-control"
              >
                {TARGET_LANGUAGES.map((opt) => (
                  <option key={opt.code} value={opt.code}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-field" style={{ justifyContent: 'flex-end' }}>
              <label className="checkbox-row" htmlFor="live-auto-translate">
                <input
                  id="live-auto-translate"
                  type="checkbox"
                  checked={autoTranslate}
                  onChange={(e) => setAutoTranslate(e.target.checked)}
                />
                <span>Auto-translate speaker turns</span>
              </label>
            </div>
          </div>

          {isProcessing && (
            <div className="progress-panel" role="status" aria-live="polite">
              <div className="progress-labels">
                <span>
                  {uploadProgress < 100
                    ? `Sending recording (${uploadProgress}%)...`
                    : 'Diarizing & transcribing with Google Gemini API...'}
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

        {/* Right Column: Speaker-Separated Conversation Results */}
        <div className="mva-stack">
          {!conversation ? (
            <section className="card panel-card result-panel" aria-label="Transcription result">
              <div className="empty-state">
                <Globe size={36} className="empty-state-icon" />
                <h3>Record speech to transcribe online</h3>
                <p>
                  Click Start Recording, let one or more speakers speak naturally, press Stop
                  Recording, and click Transcribe Recorded Audio to inspect speaker-separated turns,
                  timestamps, Romanized script, translations, and exports.
                </p>
              </div>
            </section>
          ) : (
            <>
              <ProcessingProgress
                conversation={conversation}
                onRetry={handleRetry}
                retrying={retrying}
              />

              <SpeakerSummary
                speakers={conversation.speakers || []}
                onRenameSpeaker={handleRenameSpeaker}
              />

              <SpeakerTimeline
                audioRef={audioRef}
                audioUrl={playbackUrl}
                audioUnavailableMessage={audioUnavailableMessage}
                durationSeconds={conversation.duration_seconds}
                currentTime={currentTime}
                isPlaying={isPlaying}
                onTogglePlay={handleTogglePlay}
                onTimeUpdate={setCurrentTime}
                onPlayStateChange={setIsPlaying}
                segments={conversation.segments || []}
                activeSegmentId={activeSegmentId}
                onSelectSegment={handlePlaySegment}
              />

              <TranslationPanel
                conversation={conversation}
                onTranslateAll={handleTranslateAll}
                translatingAll={translatingAll}
              />

              <SpeakerTranscript
                segments={conversation.segments || []}
                speakers={conversation.speakers || []}
                targetLanguage={conversation.target_language || targetLanguage}
                activeSegmentId={activeSegmentId}
                diarizationStatus={conversation.diarization_status || 'diarized'}
                speakerAttributionMissing={Boolean(conversation.speaker_attribution_missing)}
                romanizingAll={romanizingAll}
                onPlaySegment={handlePlaySegment}
                onSaveSegmentText={handleSaveSegmentText}
                onChangeSegmentSpeaker={handleChangeSegmentSpeaker}
                onChangeSegmentLanguage={handleChangeSegmentLanguage}
                onRetranslateSegment={handleRetranslateSegment}
                onRomanizeSegment={handleRomanizeSegment}
                onRomanizeAll={handleRomanizeAll}
              />

              <ConversationExport conversation={conversation} onExport={handleExport} />
            </>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
