import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FileAudio, MessageSquareText, Users } from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import AudioUploadPanel from '../components/multilingual/AudioUploadPanel.jsx';
import ConversationExport from '../components/multilingual/ConversationExport.jsx';
import ConversationHistory from '../components/multilingual/ConversationHistory.jsx';
import LanguageSettings from '../components/multilingual/LanguageSettings.jsx';
import ProcessingProgress from '../components/multilingual/ProcessingProgress.jsx';
import SpeakerSummary from '../components/multilingual/SpeakerSummary.jsx';
import SpeakerTimeline from '../components/multilingual/SpeakerTimeline.jsx';
import SpeakerTranscript from '../components/multilingual/SpeakerTranscript.jsx';
import TranslationPanel from '../components/multilingual/TranslationPanel.jsx';
import {
  createMultilingualConversation,
  deleteMultilingualConversation,
  exportMultilingualConversation,
  extractApiErrorMessage,
  fetchConversationAudioBlobUrl,
  fetchMultilingualConversationDetail,
  fetchMultilingualConversationStatus,
  fetchMultilingualConversations,
  retryMultilingualConversation,
  romanizeConversationSegment,
  romanizeMultilingualConversation,
  translateConversationSegment,
  translateMultilingualConversation,
  updateConversationSegment,
  updateConversationSegmentLanguage,
  updateConversationSpeaker,
} from '../services/api.js';

function createIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  }
  return `${Date.now()}${Math.random().toString(16).slice(2, 14)}`;
}

export default function MultilingualVoiceAssistantPage() {
  const audioRef = useRef(null);
  const pollTimerRef = useRef(null);

  const [selectedFiles, setSelectedFiles] = useState([]);
  const [title, setTitle] = useState('');
  const [languageMode, setLanguageMode] = useState('auto');
  const [targetLanguage, setTargetLanguage] = useState('en');
  const [autoTranslate, setAutoTranslate] = useState(true);

  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [batchStatusText, setBatchStatusText] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [retrying, setRetrying] = useState(false);
  const [translatingAll, setTranslatingAll] = useState(false);
  const [romanizingAll, setRomanizingAll] = useState(false);

  const [historyLoading, setHistoryLoading] = useState(true);
  const [conversations, setConversations] = useState([]);
  const [stats, setStats] = useState({
    total_recordings: 0,
    processed_conversations: 0,
    total_speakers_detected: 0,
  });
  const [activeConversation, setActiveConversation] = useState(null);

  const [audioUrl, setAudioUrl] = useState('');
  const [audioUnavailableMessage, setAudioUnavailableMessage] = useState('');
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const data = await fetchMultilingualConversations();
      setConversations(data.items || []);
      if (data.stats) setStats(data.stats);
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  // Fetch authenticated audio blob URL whenever active conversation changes
  useEffect(() => {
    let cancelled = false;
    let createdObjectUrl = '';

    setAudioUrl('');
    setAudioUnavailableMessage('');
    setCurrentTime(0);
    setIsPlaying(false);

    if (!activeConversation?.id || !activeConversation?.audio_available) {
      return undefined;
    }

    fetchConversationAudioBlobUrl(activeConversation.id)
      .then((url) => {
        if (cancelled) {
          if (typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url);
          return;
        }
        createdObjectUrl = url;
        setAudioUrl(url);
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
  }, [activeConversation?.id, activeConversation?.audio_available]);

  const loadConversationDetail = useCallback(async (convId) => {
    const detail = await fetchMultilingualConversationDetail(convId);
    setActiveConversation(detail);
    return detail;
  }, []);

  // Poll stage-based job status only while queued/processing
  useEffect(() => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    const convId = activeConversation?.id;
    const status = activeConversation?.status;
    if (!convId || (status !== 'queued' && status !== 'processing')) {
      return undefined;
    }

    let cancelled = false;
    const poll = async () => {
      try {
        const nextStatus = await fetchMultilingualConversationStatus(convId);
        if (cancelled) return;
        setActiveConversation((prev) => (prev && prev.id === convId ? { ...prev, ...nextStatus } : prev));
        if (nextStatus.status !== 'queued' && nextStatus.status !== 'processing') {
          await loadConversationDetail(convId);
          await loadHistory();
          return;
        }
        pollTimerRef.current = setTimeout(poll, 1500);
      } catch {
        if (!cancelled) {
          pollTimerRef.current = setTimeout(poll, 2500);
        }
      }
    };

    pollTimerRef.current = setTimeout(poll, 1200);
    return () => {
      cancelled = true;
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [activeConversation?.id, activeConversation?.status, loadConversationDetail, loadHistory]);

  const handleStartProcessing = async (event) => {
    event.preventDefault();
    if (isUploading) return;
    if (!selectedFiles.length) {
      setUploadError('Please select or record an audio file first.');
      return;
    }

    setIsUploading(true);
    setUploadError('');
    setUploadProgress(0);
    setBatchStatusText('');

    const failures = [];
    let latestConversation = null;

    try {
      for (let idx = 0; idx < selectedFiles.length; idx += 1) {
        const file = selectedFiles[idx];
        const perFileTitle =
          selectedFiles.length > 1
            ? title?.trim()
              ? `${title.trim()} (${idx + 1}/${selectedFiles.length})`
              : ''
            : title;
        if (selectedFiles.length > 1) {
          setBatchStatusText(`Uploading file ${idx + 1} of ${selectedFiles.length}: ${file.name}`);
        }
        setUploadProgress(0);
        try {
          const detail = await createMultilingualConversation({
            file,
            title: perFileTitle,
            targetLanguage,
            languageMode,
            autoTranslate,
            idempotencyKey: createIdempotencyKey(),
            onUploadProgress: setUploadProgress,
          });
          latestConversation = detail;
          setActiveConversation(detail);
        } catch (err) {
          failures.push(`${file.name}: ${extractApiErrorMessage(err)}`);
        }
      }
      if (latestConversation) {
        await loadHistory();
      }
      if (failures.length > 0) {
        setUploadError(failures.join(' | '));
      }
    } finally {
      setBatchStatusText('');
      setIsUploading(false);
    }
  };

  const handleRetry = async (conversationId) => {
    setRetrying(true);
    setUploadError('');
    try {
      const statusResp = await retryMultilingualConversation(conversationId);
      setActiveConversation((prev) => (prev ? { ...prev, ...statusResp } : prev));
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
    } finally {
      setRetrying(false);
    }
  };

  const handleSelectConversation = async (conversationId) => {
    setUploadError('');
    try {
      await loadConversationDetail(conversationId);
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
    }
  };

  const handleDeleteConversation = async (conversationId) => {
    setUploadError('');
    try {
      await deleteMultilingualConversation(conversationId);
      if (activeConversation?.id === conversationId) {
        setActiveConversation(null);
      }
      await loadHistory();
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
    }
  };

  const handleRenameSpeaker = async (speakerId, payload) => {
    try {
      await updateConversationSpeaker(speakerId, payload);
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleSaveSegmentText = async (segmentId, originalText) => {
    try {
      await updateConversationSegment(segmentId, { original_text: originalText });
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleChangeSegmentSpeaker = async (segmentId, speakerId) => {
    try {
      await updateConversationSegment(segmentId, { speaker_id: speakerId });
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleChangeSegmentLanguage = async (segmentId, langCode) => {
    try {
      await updateConversationSegmentLanguage(segmentId, langCode);
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleRetranslateSegment = async (segmentId, lang) => {
    try {
      await translateConversationSegment(segmentId, lang);
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleTranslateAll = async (conversationId, opts) => {
    setTranslatingAll(true);
    setUploadError('');
    try {
      const updated = await translateMultilingualConversation(conversationId, opts);
      setActiveConversation(updated);
      await loadHistory();
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
    } finally {
      setTranslatingAll(false);
    }
  };

  const handleRomanizeSegment = async (segmentId, langCode) => {
    try {
      await romanizeConversationSegment(segmentId, langCode);
      if (activeConversation?.id) {
        await loadConversationDetail(activeConversation.id);
      }
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleRomanizeAll = async () => {
    if (!activeConversation?.id) return;
    setRomanizingAll(true);
    setUploadError('');
    try {
      const updated = await romanizeMultilingualConversation(activeConversation.id, { force: true });
      setActiveConversation(updated);
    } catch (err) {
      setUploadError(extractApiErrorMessage(err));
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
    const segs = activeConversation?.segments || [];
    const hit = segs.find(
      (s) =>
        s.start_time != null &&
        s.end_time != null &&
        currentTime >= s.start_time &&
        currentTime <= s.end_time
    );
    return hit ? hit.id : null;
  }, [activeConversation?.segments, currentTime]);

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

  return (
    <DashboardLayout
      title="Multilingual Voice Assistant"
      subtitle="Upload or record mixed-language conversations with automatic multi-speaker diarization, per-segment translations, editing, playback sync, and exports."
    >
      <div className="mva-stack">
        {/* Top 3D Summary KPI Cards */}
        <section className="kpi-grid" aria-label="Multilingual assistant statistics">
          <Tilt3DCard as="article" className="kpi-card" intensity={6}>
            <div className="kpi-icon kpi-icon-violet" aria-hidden="true">
              <FileAudio size={20} />
            </div>
            <div>
              <span className="kpi-label">Total Recordings</span>
              <p className="kpi-value">{stats.total_recordings}</p>
              <span className="kpi-hint">Multi-speaker jobs saved</span>
            </div>
          </Tilt3DCard>

          <Tilt3DCard as="article" className="kpi-card" intensity={6}>
            <div className="kpi-icon kpi-icon-blue" aria-hidden="true">
              <MessageSquareText size={20} />
            </div>
            <div>
              <span className="kpi-label">Processed Conversations</span>
              <p className="kpi-value">{stats.processed_conversations}</p>
              <span className="kpi-hint">Ready for editing &amp; export</span>
            </div>
          </Tilt3DCard>

          <Tilt3DCard as="article" className="kpi-card" intensity={6}>
            <div className="kpi-icon kpi-icon-emerald" aria-hidden="true">
              <Users size={20} />
            </div>
            <div>
              <span className="kpi-label">Detected Speakers</span>
              <p className="kpi-value">{stats.total_speakers_detected}</p>
              <span className="kpi-hint">Across completed sessions</span>
            </div>
          </Tilt3DCard>
        </section>

        {/* Main Workspace Split Grid */}
        <div className="mva-workspace-grid">
          <div className="mva-stack">
            <AudioUploadPanel
              selectedFiles={selectedFiles}
              onSelectFiles={setSelectedFiles}
              isUploading={isUploading}
              uploadProgress={uploadProgress}
              batchStatusText={batchStatusText}
              errorMessage={uploadError}
              onClearError={setUploadError}
              onStartProcessing={handleStartProcessing}
            >
              <LanguageSettings
                title={title}
                onTitleChange={setTitle}
                languageMode={languageMode}
                onLanguageModeChange={setLanguageMode}
                targetLanguage={targetLanguage}
                onTargetLanguageChange={setTargetLanguage}
                autoTranslate={autoTranslate}
                onAutoTranslateChange={setAutoTranslate}
              />
            </AudioUploadPanel>

            <ConversationHistory
              conversations={conversations}
              selectedId={activeConversation?.id || null}
              loading={historyLoading}
              onSelectConversation={handleSelectConversation}
              onDeleteConversation={handleDeleteConversation}
            />
          </div>

          <div className="mva-stack">
            <ProcessingProgress
              conversation={activeConversation}
              onRetry={handleRetry}
              retrying={retrying}
            />

            <SpeakerSummary
              speakers={activeConversation?.speakers || []}
              onRenameSpeaker={handleRenameSpeaker}
            />

            <SpeakerTimeline
              audioRef={audioRef}
              audioUrl={audioUrl}
              audioUnavailableMessage={audioUnavailableMessage}
              durationSeconds={activeConversation?.duration_seconds}
              currentTime={currentTime}
              isPlaying={isPlaying}
              onTogglePlay={handleTogglePlay}
              onTimeUpdate={setCurrentTime}
              onPlayStateChange={setIsPlaying}
              segments={activeConversation?.segments || []}
              activeSegmentId={activeSegmentId}
              onSelectSegment={handlePlaySegment}
            />

            <TranslationPanel
              conversation={activeConversation}
              onTranslateAll={handleTranslateAll}
              translatingAll={translatingAll}
            />

            <SpeakerTranscript
              segments={activeConversation?.segments || []}
              speakers={activeConversation?.speakers || []}
              targetLanguage={activeConversation?.target_language || targetLanguage}
              activeSegmentId={activeSegmentId}
              diarizationStatus={activeConversation?.diarization_status || 'diarized'}
              speakerAttributionMissing={Boolean(activeConversation?.speaker_attribution_missing)}
              romanizingAll={romanizingAll}
              onPlaySegment={handlePlaySegment}
              onSaveSegmentText={handleSaveSegmentText}
              onChangeSegmentSpeaker={handleChangeSegmentSpeaker}
              onChangeSegmentLanguage={handleChangeSegmentLanguage}
              onRetranslateSegment={handleRetranslateSegment}
              onRomanizeSegment={handleRomanizeSegment}
              onRomanizeAll={handleRomanizeAll}
            />

            <ConversationExport
              conversation={activeConversation}
              onExport={handleExport}
            />
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
}
