import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Mic,
  ShieldCheck,
  Square,
  Trash2,
  Upload,
} from 'lucide-react';
import {
  deleteMyVoiceProfile,
  enrollMyVoiceProfile,
  extractApiErrorMessage,
  fetchMyVoiceProfile,
} from '../../services/api.js';
import { startPcmStreamCapture } from '../../utils/wavRecorder.js';

const PROMPT_TEXT =
  'Read clearly in a quiet room for 10 to 15 seconds: "Hello, I am the attending physician recording my voice profile for medical consultation speaker identification in VoiceText AI."';

export default function VoiceEnrollmentCard({ onStatusChange = null }) {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [recording, setRecording] = useState(false);
  const [secondsElapsed, setSecondsElapsed] = useState(0);
  const [recordedFile, setRecordedFile] = useState(null);
  const [consentGiven, setConsentGiven] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const streamRef = useRef(null);
  const pcmCaptureRef = useRef(null);
  const timerRef = useRef(null);
  const startingRef = useRef(false);

  const loadStatus = async () => {
    setLoading(true);
    try {
      const data = await fetchMyVoiceProfile();
      setProfile(data);
      onStatusChange?.(data);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStatus();
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (pcmCaptureRef.current) {
        try {
          pcmCaptureRef.current.stopAndGetFullWav();
        } catch {
          // Ignore unmount teardown errors
        }
        pcmCaptureRef.current = null;
      }
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
    };
  }, []);

  const stopRecording = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (pcmCaptureRef.current) {
      const { wavBlob, durationSeconds } = pcmCaptureRef.current.stopAndGetFullWav();
      pcmCaptureRef.current = null;
      const wavFile = new File([wavBlob], 'doctor-voice-enrollment.wav', { type: 'audio/wav' });
      setRecordedFile({ file: wavFile, durationSeconds });
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setRecording(false);
  };

  const startRecording = async () => {
    if (recording || startingRef.current) return;
    startingRef.current = true;
    setError('');
    setNotice('');
    setRecordedFile(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      startingRef.current = false;
      setError('Browser microphone capture is unavailable. Upload a 10-15 second WAV file instead.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      pcmCaptureRef.current = await startPcmStreamCapture(stream);
      setSecondsElapsed(0);
      setRecording(true);

      const started = Date.now();
      timerRef.current = setInterval(() => {
        const elapsed = (Date.now() - started) / 1000;
        setSecondsElapsed(elapsed);
        if (elapsed >= 15.0) {
          stopRecording();
        }
      }, 200);
    } catch {
      setError('Microphone permission denied or unavailable. Please allow microphone access or upload a WAV sample.');
    } finally {
      startingRef.current = false;
    }
  };

  const handleFileUpload = (event) => {
    setError('');
    setNotice('');
    const picked = event.target.files?.[0];
    if (picked) {
      setRecordedFile({ file: picked, durationSeconds: null });
    }
  };

  const handleEnrollSubmit = async (event) => {
    event.preventDefault();
    if (submitting) return;
    setError('');
    setNotice('');

    if (!consentGiven) {
      setError('Please confirm voiceprint consent before saving your voice profile.');
      return;
    }
    if (!recordedFile?.file) {
      setError('Record a 10-15 second voice sample or select a WAV audio file first.');
      return;
    }
    if (
      recordedFile.durationSeconds !== null &&
      recordedFile.durationSeconds !== undefined &&
      recordedFile.durationSeconds < 10.0
    ) {
      setError(
        `Recording is only ${recordedFile.durationSeconds.toFixed(1)}s. Record at least 10 seconds of clear speech.`
      );
      return;
    }

    setSubmitting(true);
    try {
      const updated = await enrollMyVoiceProfile({
        file: recordedFile.file,
        consentGiven: true,
      });
      if (!updated?.enrolled) {
        setError('Voice enrollment did not complete cleanly. Please retry.');
        return;
      }
      setProfile(updated);
      onStatusChange?.(updated);
      setRecordedFile(null);
      setNotice('Encrypted voiceprint profile saved. Your raw enrollment recording was discarded immediately.');
    } catch (err) {
      setError(extractApiErrorMessage(err));
      setNotice('');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeDelete = async () => {
    if (deleting) return;
    setError('');
    setNotice('');
    setDeleting(true);
    try {
      await deleteMyVoiceProfile();
      setNotice('Doctor voice profile deleted and biometric consent revoked.');
      await loadStatus();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <section className="panel-card mva-card" aria-label="Doctor voice profile enrollment">
      <div className="panel-header">
        <div className="panel-title-group">
          <ShieldCheck size={18} className="accent-icon" />
          <div>
            <h2>Doctor Voice Registration (SpeechBrain ECAPA-TDNN)</h2>
            <p className="field-hint">
              Stores only an encrypted voiceprint embedding. Original enrollment audio is discarded immediately.
            </p>
          </div>
        </div>
        {profile && (
          <span className={`consult-badge ${profile.enrolled ? 'approved' : 'unknown'}`}>
            {profile.enrolled ? 'Voiceprint Active' : 'Not Enrolled'}
          </span>
        )}
      </div>

      {loading ? (
        <div className="loading-inline">
          <Loader2 size={16} className="spin" />
          <span>Checking doctor voice profile...</span>
        </div>
      ) : (
        <>
          {profile?.enrolled && (
            <div className="consult-subtext">
              <strong>Enrolled Model:</strong> {profile.model_name} ({profile.model_version}) &middot;{' '}
              <strong>Sample:</strong> {profile.duration_seconds?.toFixed(1)}s &middot;{' '}
              <strong>Quality:</strong> {Math.round((profile.quality_score || 0) * 100)}%
              {profile.snr_db !== null && profile.snr_db !== undefined ? ` (SNR ${profile.snr_db} dB)` : ''}
            </div>
          )}

          {profile && !profile.speechbrain_runtime_available && (
            <div className="alert-warning" role="status">
              <AlertCircle size={18} />
              <span>
                SpeechBrain / PyTorch runtime packages are not installed in this backend runtime. Enrollment requires
                real ECAPA-TDNN inference (no fake embeddings are ever generated).
              </span>
            </div>
          )}

          <p className="field-hint">{PROMPT_TEXT}</p>

          <form onSubmit={handleEnrollSubmit} className="mva-stack">
            <div className="consult-tabs">
              {!recording ? (
                <button type="button" className="btn btn-primary" onClick={startRecording}>
                  <Mic size={16} />
                  {profile?.enrolled ? 'Re-record 10-15s Sample' : 'Register My Voice (10-15s)'}
                </button>
              ) : (
                <button type="button" className="btn btn-danger" onClick={stopRecording}>
                  <Square size={16} />
                  Stop Recording ({secondsElapsed.toFixed(1)}s / 15.0s)
                </button>
              )}

              <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
                <Upload size={16} />
                Upload 10-15s WAV
                <input
                  type="file"
                  accept=".wav,audio/wav"
                  onChange={handleFileUpload}
                  style={{ display: 'none' }}
                />
              </label>

              {profile?.enrolled && (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={handleRevokeDelete}
                  disabled={deleting}
                >
                  {deleting ? <Loader2 size={16} className="spin" /> : <Trash2 size={16} />}
                  Delete Voice Profile
                </button>
              )}
            </div>

            {recordedFile && (
              <div className="consult-subtext">
                <strong>Ready to enroll:</strong> {recordedFile.file.name}
                {recordedFile.durationSeconds ? ` (${recordedFile.durationSeconds}s)` : ''}
              </div>
            )}

            <label className="mva-checkbox-row">
              <input
                type="checkbox"
                checked={consentGiven}
                onChange={(e) => setConsentGiven(e.target.checked)}
              />
              <span>
                I consent to generating and encrypting my SpeechBrain speaker embedding solely for identifying my voice
                during clinical consultations. Raw enrollment audio will not be saved.
              </span>
            </label>

            {error && (
              <div className="alert-error" role="alert">
                <AlertCircle size={18} />
                <span>{error}</span>
              </div>
            )}

            {notice && (
              <div className="alert-success" role="status">
                <CheckCircle2 size={18} />
                <span>{notice}</span>
              </div>
            )}

            <div>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting || !recordedFile || !consentGiven}
              >
                {submitting ? (
                  <>
                    <Loader2 size={16} className="spin" />
                    Encrypting &amp; Enrolling...
                  </>
                ) : (
                  'Save Encrypted Voiceprint'
                )}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  );
}
