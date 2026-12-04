import { useCallback, useEffect, useRef, useState } from 'react';

const PREFERRED_MIME_TYPES = [
  { mime: 'audio/webm;codecs=opus', ext: 'webm' },
  { mime: 'audio/webm', ext: 'webm' },
  { mime: 'audio/ogg;codecs=opus', ext: 'ogg' },
  { mime: 'audio/ogg', ext: 'ogg' },
  { mime: 'audio/mp4', ext: 'm4a' },
  { mime: 'audio/wav', ext: 'wav' },
];

function selectSupportedMimeType() {
  if (typeof window === 'undefined' || typeof window.MediaRecorder === 'undefined') {
    return { mime: '', ext: 'webm' };
  }
  if (typeof window.MediaRecorder.isTypeSupported !== 'function') {
    return { mime: '', ext: 'webm' };
  }
  for (const candidate of PREFERRED_MIME_TYPES) {
    if (window.MediaRecorder.isTypeSupported(candidate.mime)) {
      return candidate;
    }
  }
  return { mime: '', ext: 'webm' };
}

function mapMicrophoneError(err) {
  const name = err?.name || '';
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
    return 'Microphone permission was denied. Please allow microphone access in your browser site settings and try again.';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'No microphone device was found. Connect a microphone and try again.';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return 'Your microphone is currently in use by another application.';
  }
  if (name === 'SecurityError') {
    return 'Microphone access requires a secure context (HTTPS or localhost).';
  }
  return err?.message || 'Unable to access microphone.';
}

/**
 * Browser MediaRecorder hook with pause/resume, timer, Web Audio waveform
 * visualization, and an optional onAudioChunk callback for future streaming.
 */
export function useAudioRecorder({ onAudioChunk, timesliceMs = 1000 } = {}) {
  const isSupported =
    typeof window !== 'undefined' &&
    Boolean(navigator?.mediaDevices?.getUserMedia) &&
    typeof window.MediaRecorder !== 'undefined';

  const [status, setStatus] = useState('idle'); // idle | recording | paused | stopped
  const [permissionState, setPermissionState] = useState(isSupported ? 'prompt' : 'unsupported');
  const [error, setError] = useState('');
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [recordedBlob, setRecordedBlob] = useState(null);
  const [recordedFilename, setRecordedFilename] = useState('');
  const [recordedMimeType, setRecordedMimeType] = useState('');
  const [recordedUrl, setRecordedUrl] = useState('');
  const [canPause, setCanPause] = useState(true);
  const [audioLevels, setAudioLevels] = useState(() => new Array(32).fill(0.08));

  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const audioContextRef = useRef(null);
  const analyserRef = useRef(null);
  const animFrameRef = useRef(null);
  const statusRef = useRef('idle');

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  // Query browser microphone permission status when supported
  useEffect(() => {
    if (!isSupported || !navigator.permissions?.query) return undefined;
    let mounted = true;
    navigator.permissions
      .query({ name: 'microphone' })
      .then((perm) => {
        if (!mounted) return;
        setPermissionState(perm.state);
        perm.onchange = () => {
          if (mounted) {
            setPermissionState(perm.state);
          }
        };
      })
      .catch(() => {
        // Permissions API may not support 'microphone' query in all browsers
      });
    return () => {
      mounted = false;
    };
  }, [isSupported]);

  // Revoke previous object URL when recording changes or unmounts
  useEffect(() => {
    return () => {
      if (recordedUrl) {
        URL.revokeObjectURL(recordedUrl);
      }
    };
  }, [recordedUrl]);

  const stopVisualMonitoring = useCallback(() => {
    if (animFrameRef.current) {
      cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (audioContextRef.current) {
      audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
      analyserRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopVisualMonitoring();
    };
  }, [stopVisualMonitoring]);

  const startTimer = useCallback(() => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
  }, []);

  const stopTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startWaveformLoop = useCallback((stream) => {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;

    try {
      const ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 128;
      source.connect(analyser);

      audioContextRef.current = ctx;
      analyserRef.current = analyser;
      const dataArray = new Uint8Array(analyser.frequencyBinCount);

      const renderFrame = () => {
        if (statusRef.current === 'recording' && analyserRef.current) {
          analyserRef.current.getByteFrequencyData(dataArray);
          const bars = 32;
          const step = Math.max(1, Math.floor(dataArray.length / bars));
          const nextLevels = [];
          for (let i = 0; i < bars; i++) {
            const val = dataArray[i * step] || 0;
            nextLevels.push(Math.max(0.08, Math.min(1, val / 220)));
          }
          setAudioLevels(nextLevels);
        }
        animFrameRef.current = requestAnimationFrame(renderFrame);
      };
      animFrameRef.current = requestAnimationFrame(renderFrame);
    } catch {
      // Waveform visualization is progressive enhancement; recording continues if unavailable
    }
  }, []);

  const startRecording = useCallback(async () => {
    if (!isSupported) {
      setError('This browser does not support MediaRecorder microphone capture.');
      setPermissionState('unsupported');
      return;
    }

    setError('');
    setRecordedBlob(null);
    setRecordedFilename('');
    setRecordedMimeType('');
    setRecordedUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return '';
    });
    chunksRef.current = [];
    setElapsedSeconds(0);

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      setPermissionState('granted');

      const { mime, ext } = selectSupportedMimeType();
      const recorder = mime
        ? new window.MediaRecorder(stream, { mimeType: mime })
        : new window.MediaRecorder(stream);

      setCanPause(typeof recorder.pause === 'function' && typeof recorder.resume === 'function');

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
          if (typeof onAudioChunk === 'function') {
            onAudioChunk(event.data);
          }
        }
      };

      recorder.onstop = () => {
        const finalMime = recorder.mimeType || mime || 'audio/webm';
        const finalExt = finalMime.includes('wav')
          ? 'wav'
          : finalMime.includes('ogg')
            ? 'ogg'
            : finalMime.includes('mp4') || finalMime.includes('m4a')
              ? 'm4a'
              : ext || 'webm';
        const blob = new Blob(chunksRef.current, { type: finalMime });
        if (!blob || blob.size === 0) {
          setRecordedBlob(null);
          setRecordedFilename('');
          setRecordedMimeType(finalMime);
          setRecordedUrl('');
          setError('Recorded audio is empty (0 bytes). Please check your microphone and try again.');
          setStatus('idle');
          setAudioLevels(new Array(32).fill(0.08));
          stopVisualMonitoring();
          return;
        }
        const url = URL.createObjectURL(blob);
        setRecordedBlob(blob);
        setRecordedFilename(`live-recording-${Date.now()}.${finalExt}`);
        setRecordedMimeType(finalMime);
        setRecordedUrl(url);
        setStatus('stopped');
        setAudioLevels(new Array(32).fill(0.08));
        stopVisualMonitoring();
      };

      recorder.onerror = () => {
        setError('An error occurred while recording audio from the microphone.');
        setStatus('idle');
        stopVisualMonitoring();
      };

      mediaRecorderRef.current = recorder;
      // Use timeslice when streaming hook is supplied; otherwise capture continuously
      if (typeof onAudioChunk === 'function') {
        recorder.start(timesliceMs);
      } else {
        recorder.start(250);
      }

      setStatus('recording');
      statusRef.current = 'recording';
      startTimer();
      startWaveformLoop(stream);
    } catch (err) {
      if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
        setPermissionState('denied');
      }
      setError(mapMicrophoneError(err));
      stopVisualMonitoring();
      setStatus('idle');
    }
  }, [isSupported, onAudioChunk, startTimer, startWaveformLoop, stopVisualMonitoring, timesliceMs]);

  const pauseRecording = useCallback(() => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state !== 'recording' || !canPause) return;
    recorder.pause();
    stopTimer();
    setStatus('paused');
    setAudioLevels(new Array(32).fill(0.08));
  }, [canPause, stopTimer]);

  const resumeRecording = useCallback(() => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state !== 'paused' || !canPause) return;
    recorder.resume();
    startTimer();
    setStatus('recording');
  }, [canPause, startTimer]);

  const stopRecording = useCallback(() => {
    const recorder = mediaRecorderRef.current;
    stopTimer();
    if (recorder && recorder.state !== 'inactive') {
      recorder.stop();
    }
  }, [stopTimer]);

  const resetRecording = useCallback(() => {
    stopVisualMonitoring();
    setStatus('idle');
    setElapsedSeconds(0);
    setRecordedBlob(null);
    setRecordedFilename('');
    setRecordedMimeType('');
    setRecordedUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return '';
    });
    setError('');
    setAudioLevels(new Array(32).fill(0.08));
  }, [stopVisualMonitoring]);

  return {
    isSupported,
    status,
    permissionState,
    error,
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
  };
}
