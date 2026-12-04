import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Mic,
  Plus,
  Search,
  ShieldCheck,
  Square,
  Stethoscope,
  Trash2,
  Upload,
  UserPlus,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import AddDoctorModal from '../components/consultations/AddDoctorModal.jsx';
import ConsultationReviewPanel from '../components/consultations/ConsultationReviewPanel.jsx';
import VoiceEnrollmentCard from '../components/consultations/VoiceEnrollmentCard.jsx';
import PatientPortalPage from './PatientPortalPage.jsx';
import { buildSpeechLanguageOptions } from '../constants/languages.js';
import { useAuth } from '../context/AuthContext.jsx';
import {
  abandonConsultation,
  addDoctorMidConsultation,
  completeConsultationRecording,
  createPatient,
  deleteConsultation,
  extractApiErrorMessage,
  fetchConsultationDetail,
  fetchConsultations,
  fetchEnrolledDoctors,
  fetchMyVoiceProfile,
  fetchSupportedLanguages,
  identifyConsultationChunk,
  searchPatients,
  startConsultation,
} from '../services/api.js';
import { startPcmStreamCapture } from '../utils/wavRecorder.js';

export default function ConsultationsPage() {
  const { user } = useAuth();

  if (user?.role === 'patient') {
    return <PatientPortalPage />;
  }

  return <DoctorConsultationsWorkspace />;
}

function DoctorConsultationsWorkspace() {
  const [activeTab, setActiveTab] = useState('workspace'); // workspace | enrollment | history
  const [voiceProfile, setVoiceProfile] = useState(null);
  const [enrolledDoctors, setEnrolledDoctors] = useState([]);
  const [languages, setLanguages] = useState([]);

  // Patient selection / creation
  const [patientQuery, setPatientQuery] = useState('');
  const [patients, setPatients] = useState([]);
  const [selectedPatient, setSelectedPatient] = useState(null);
  const [showNewPatient, setShowNewPatient] = useState(false);
  const [newPatientName, setNewPatientName] = useState('');
  const [newPatientPhone, setNewPatientPhone] = useState('');
  const [newPatientEmail, setNewPatientEmail] = useState('');
  const [creatingPatient, setCreatingPatient] = useState(false);

  // Consultation setup
  const [chiefComplaint, setChiefComplaint] = useState('');
  const [targetLanguage, setTargetLanguage] = useState('en');
  const [languageMode, setLanguageMode] = useState('auto');
  const [consentChecked, setConsentChecked] = useState(false);
  const [preSelectedDocIds, setPreSelectedDocIds] = useState([]);

  // Active recording + live chunk identification
  const [activeConsultation, setActiveConsultation] = useState(null);
  const [isRecording, setIsRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [processingUpload, setProcessingUpload] = useState(false);
  const [liveMatches, setLiveMatches] = useState([]);
  const [showAddDoctorModal, setShowAddDoctorModal] = useState(false);
  const [prerecordedFile, setPrerecordedFile] = useState(null);

  // History
  const [historyItems, setHistoryItems] = useState([]);
  const [historySearch, setHistorySearch] = useState('');
  const [historyStatus, setHistoryStatus] = useState('all');
  const [loadingHistory, setLoadingHistory] = useState(false);

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const pcmTapRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const startedAtRef = useRef(0);
  const startingRef = useRef(false);

  const languageOptions = useMemo(() => buildSpeechLanguageOptions(languages), [languages]);

  const loadInitial = async () => {
    try {
      const [vp, docs, pRes, langRes] = await Promise.all([
        fetchMyVoiceProfile().catch(() => null),
        fetchEnrolledDoctors().catch(() => ({ items: [] })),
        searchPatients('').catch(() => ({ items: [] })),
        fetchSupportedLanguages().catch(() => ({ languages: [] })),
      ]);
      if (vp) setVoiceProfile(vp);
      setEnrolledDoctors(docs?.items || []);
      setPatients(pRes?.items || []);
      setLanguages(langRes?.languages || []);
    } catch {
      // Non-fatal initial load errors handled inline
    }
  };

  const loadHistory = async () => {
    setLoadingHistory(true);
    try {
      const res = await fetchConsultations({ search: historySearch, status: historyStatus });
      setHistoryItems(res?.items || []);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoadingHistory(false);
    }
  };

  useEffect(() => {
    loadInitial();
    loadHistory();
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const handlePatientSearch = async (query) => {
    setPatientQuery(query);
    try {
      const res = await searchPatients(query);
      setPatients(res?.items || []);
    } catch {
      // Ignore transient typing search failures
    }
  };

  const handleCreatePatient = async (event) => {
    event.preventDefault();
    setError('');
    if (!newPatientName.trim()) {
      setError('Patient full name is required.');
      return;
    }
    setCreatingPatient(true);
    try {
      const created = await createPatient({
        full_name: newPatientName.trim(),
        phone: newPatientPhone.trim() || null,
        email: newPatientEmail.trim() || null,
      });
      setPatients((prev) => [created, ...prev]);
      setSelectedPatient(created);
      setShowNewPatient(false);
      setNewPatientName('');
      setNewPatientPhone('');
      setNewPatientEmail('');
      setNotice(`Registered patient ${created.full_name} (${created.patient_code}).`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setCreatingPatient(false);
    }
  };

  const handleStartConsultationRecording = async () => {
    if (isRecording || processingUpload || startingRef.current) return;
    startingRef.current = true;
    setError('');
    setNotice('');
    setLiveMatches([]);

    if (!selectedPatient) {
      startingRef.current = false;
      setError('Please select or register a patient before starting.');
      return;
    }
    if (!consentChecked) {
      startingRef.current = false;
      setError('Please confirm patient recording consent before starting.');
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      startingRef.current = false;
      setError('Live browser microphone capture is unavailable. Use prerecorded upload instead.');
      return;
    }

    let createdConsult;
    try {
      createdConsult = await startConsultation({
        patient_id: selectedPatient.id,
        chief_complaint: chiefComplaint.trim() || null,
        target_language: targetLanguage,
        language_mode: languageMode,
        patient_consent_given: true,
        additional_doctor_user_ids: preSelectedDocIds,
      });
      setActiveConsultation(createdConsult);
    } catch (err) {
      startingRef.current = false;
      setError(extractApiErrorMessage(err));
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];

      const preferred = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
      const chosenMime = preferred.find((m) => MediaRecorder.isTypeSupported(m)) || '';
      const recorder = chosenMime ? new MediaRecorder(stream, { mimeType: chosenMime }) : new MediaRecorder(stream);

      recorder.ondataavailable = (evt) => {
        if (evt.data && evt.data.size > 0) chunksRef.current.push(evt.data);
      };

      mediaRecorderRef.current = recorder;
      recorder.start(1000);
      startedAtRef.current = Date.now();
      setElapsedSeconds(0);
      setIsRecording(true);

      timerRef.current = setInterval(() => {
        setElapsedSeconds((Date.now() - startedAtRef.current) / 1000);
      }, 250);

      // Parallel PCM WAV chunk tap for provisional speaker matching without stopping MediaRecorder
      pcmTapRef.current = await startPcmStreamCapture(stream, {
        chunkSeconds: 3.5,
        onChunk: async ({ blob, chunkIndex, startSeconds, endSeconds }) => {
          try {
            const file = new File([blob], `live-chunk-${chunkIndex}.wav`, { type: 'audio/wav' });
            const res = await identifyConsultationChunk(createdConsult.id, {
              file,
              chunkIndex,
              startSeconds,
              endSeconds,
            });
            setLiveMatches((prev) => [res, ...prev.slice(0, 7)]);
          } catch {
            // Keep main consultation recording unaffected on transient live-chunk failure
          }
        },
      });
    } catch {
      setError('Microphone permission failed. Consultation created; you may upload audio or abandon it.');
    } finally {
      startingRef.current = false;
    }
  };

  const handleStopAndTranscribe = async () => {
    if (!activeConsultation) return;
    setError('');
    setNotice('');

    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (pcmTapRef.current) {
      pcmTapRef.current.stopAndGetFullWav();
      pcmTapRef.current = null;
    }

    const recorder = mediaRecorderRef.current;
    const duration = Number(((Date.now() - startedAtRef.current) / 1000).toFixed(1));

    const finishUpload = async (blob, filename) => {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      setIsRecording(false);
      setProcessingUpload(true);
      try {
        const completed = await completeConsultationRecording(activeConsultation.id, {
          audioBlob: blob,
          filename,
          durationSeconds: duration,
          targetLanguage,
          languageMode,
        });
        setActiveConsultation(completed);
        setNotice(
          'Gemini multi-speaker transcription & voice identification complete. Please review and click Approve & Save.'
        );
        loadHistory();
      } catch (err) {
        setError(extractApiErrorMessage(err));
      } finally {
        setProcessingUpload(false);
      }
    };

    if (recorder && recorder.state !== 'inactive') {
      recorder.onstop = () => {
        const mime = recorder.mimeType || 'audio/webm';
        const ext = mime.includes('ogg') ? 'ogg' : mime.includes('mp4') ? 'mp4' : 'webm';
        const fullBlob = new Blob(chunksRef.current, { type: mime });
        finishUpload(fullBlob, `consultation-${activeConsultation.id}.${ext}`);
      };
      recorder.stop();
    } else if (prerecordedFile) {
      await finishUpload(prerecordedFile, prerecordedFile.name);
      setPrerecordedFile(null);
    }
  };

  const handleStartAndUploadFile = async () => {
    if (processingUpload) return;
    setError('');
    setNotice('');
    if (!selectedPatient) {
      setError('Select or register a patient first.');
      return;
    }
    if (!consentChecked) {
      setError('Confirm patient recording consent first.');
      return;
    }
    if (!prerecordedFile) {
      setError('Choose a consultation audio file (WAV/MP3/WebM/M4A/OGG/FLAC) to process.');
      return;
    }
    setProcessingUpload(true);
    try {
      const created = await startConsultation({
        patient_id: selectedPatient.id,
        chief_complaint: chiefComplaint.trim() || null,
        target_language: targetLanguage,
        language_mode: languageMode,
        patient_consent_given: true,
        additional_doctor_user_ids: preSelectedDocIds,
      });
      const completed = await completeConsultationRecording(created.id, {
        audioBlob: prerecordedFile,
        filename: prerecordedFile.name,
        targetLanguage,
        languageMode,
      });
      setActiveConsultation(completed);
      setPrerecordedFile(null);
      setNotice('Consultation processed. Review speakers and click Approve & Save.');
      loadHistory();
    } catch (err) {
      setNotice('');
      setError(extractApiErrorMessage(err));
    } finally {
      setProcessingUpload(false);
    }
  };

  const handleAddDoctorLive = async (payload) => {
    if (!activeConsultation) return;
    try {
      const updated = await addDoctorMidConsultation(activeConsultation.id, payload);
      setActiveConsultation(updated);
      setNotice('Additional doctor added to live consultation without interrupting recording.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err));
    }
  };

  const handleAbandonActive = async () => {
    if (!activeConsultation) return;
    try {
      await abandonConsultation(activeConsultation.id);
      setActiveConsultation(null);
      setIsRecording(false);
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
      setNotice('Consultation abandoned and temporary audio deleted.');
      loadHistory();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const handleOpenHistoryItem = async (id) => {
    setError('');
    try {
      const detail = await fetchConsultationDetail(id);
      setActiveConsultation(detail);
      setActiveTab('workspace');
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const handleDeleteHistoryItem = async (id) => {
    try {
      await deleteConsultation(id);
      if (activeConsultation?.id === id) setActiveConsultation(null);
      loadHistory();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  };

  const togglePreselectedDoc = (docId) => {
    setPreSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  };

  return (
    <DashboardLayout
      title="Doctor–Patient Consultations"
      subtitle="Enroll doctor voiceprints (SpeechBrain ECAPA-TDNN), record multi-speaker consultations, verify transcripts, and share approved reports."
    >
      <div className="mva-stack">
        {/* Readiness & Navigation Tabs */}
        <div className="panel-header">
          <div className="consult-tabs">
            <button
              type="button"
              className={`btn ${activeTab === 'workspace' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('workspace')}
            >
              <Stethoscope size={16} />
              Consultation Studio
            </button>
            <button
              type="button"
              className={`btn ${activeTab === 'enrollment' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('enrollment')}
            >
              <ShieldCheck size={16} />
              Doctor Voice Registration
            </button>
            <button
              type="button"
              className={`btn ${activeTab === 'history' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => {
                setActiveTab('history');
                loadHistory();
              }}
            >
              Consultation History ({historyItems.length})
            </button>
          </div>

          <span className={`consult-badge ${voiceProfile?.enrolled ? 'approved' : 'unknown'}`}>
            {voiceProfile?.enrolled ? 'Your Voiceprint Enrolled' : 'Voiceprint Not Enrolled'}
          </span>
        </div>

        {activeTab === 'enrollment' && (
          <VoiceEnrollmentCard
            onStatusChange={(updated) => {
              setVoiceProfile(updated);
              loadInitial();
            }}
          />
        )}

        {activeTab === 'history' && (
          <section className="panel-card mva-card" aria-label="Consultation history">
            <div className="consult-tabs">
              <input
                type="text"
                className="form-control"
                style={{ maxWidth: 280 }}
                placeholder="Search by patient, phone, or code..."
                value={historySearch}
                onChange={(e) => setHistorySearch(e.target.value)}
              />
              <select
                className="form-control"
                style={{ maxWidth: 200 }}
                value={historyStatus}
                onChange={(e) => setHistoryStatus(e.target.value)}
              >
                <option value="all">All statuses</option>
                <option value="pending_review">Pending Review</option>
                <option value="under_review">Under Review</option>
                <option value="approved">Approved</option>
                <option value="shared_with_patient">Shared with Patient</option>
              </select>
              <button type="button" className="btn btn-primary" onClick={loadHistory}>
                <Search size={15} />
                Filter
              </button>
            </div>

            {loadingHistory ? (
              <div className="loading-inline">
                <Loader2 size={16} className="spin" />
                <span>Loading consultations...</span>
              </div>
            ) : (
              <div className="consult-history-list">
                {historyItems.length === 0 && (
                  <p className="field-hint">No consultations match the current filter.</p>
                )}
                {historyItems.map((item) => (
                  <div key={item.id} className="consult-history-item">
                    <div>
                      <strong>
                        {item.consultation_code} &mdash; {item.patient_name}
                      </strong>
                      <div className="field-hint">
                        {item.title} &middot; {item.segment_count} turns &middot;{' '}
                        {new Date(item.created_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="consult-tabs">
                      <span
                        className={`consult-badge ${
                          item.status === 'approved' || item.status === 'shared_with_patient'
                            ? 'approved'
                            : 'review'
                        }`}
                      >
                        {item.status.replace(/_/g, ' ')}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => handleOpenHistoryItem(item.id)}
                      >
                        Open Review
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={() => handleDeleteHistoryItem(item.id)}
                        aria-label={`Delete consultation ${item.consultation_code}`}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {activeTab === 'workspace' && (
          <>
            <div className="consult-grid">
              {/* Left Panel: Patient Selection & Consent */}
              <section className="panel-card mva-card" aria-label="Patient and consultation setup">
                <div className="panel-header">
                  <h2>1. Patient &amp; Consent Setup</h2>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setShowNewPatient((v) => !v)}
                  >
                    <Plus size={15} />
                    {showNewPatient ? 'Close Form' : 'New Patient'}
                  </button>
                </div>

                {showNewPatient ? (
                  <form onSubmit={handleCreatePatient} className="mva-stack">
                    <input
                      type="text"
                      className="form-control"
                      placeholder="Patient full name *"
                      value={newPatientName}
                      onChange={(e) => setNewPatientName(e.target.value)}
                      required
                    />
                    <input
                      type="text"
                      className="form-control"
                      placeholder="Phone number (optional)"
                      value={newPatientPhone}
                      onChange={(e) => setNewPatientPhone(e.target.value)}
                    />
                    <input
                      type="email"
                      className="form-control"
                      placeholder="Patient email (enables Patient Portal login)"
                      value={newPatientEmail}
                      onChange={(e) => setNewPatientEmail(e.target.value)}
                    />
                    <button type="submit" className="btn btn-primary" disabled={creatingPatient}>
                      {creatingPatient ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}
                      Save Patient
                    </button>
                  </form>
                ) : (
                  <>
                    <div className="form-field">
                      <label htmlFor="patient-search-input">Search Registered Patients</label>
                      <input
                        id="patient-search-input"
                        type="text"
                        className="form-control"
                        placeholder="Search by name, phone, or PT-code..."
                        value={patientQuery}
                        onChange={(e) => handlePatientSearch(e.target.value)}
                      />
                    </div>
                    <div className="consult-patient-list" role="listbox" aria-label="Registered patients">
                      {patients.map((pt) => (
                        <button
                          key={pt.id}
                          type="button"
                          className={`consult-patient-option ${
                            selectedPatient?.id === pt.id ? 'selected' : ''
                          }`}
                          onClick={() => setSelectedPatient(pt)}
                        >
                          <div>
                            <strong>{pt.full_name}</strong>
                            <div className="field-hint">
                              {pt.patient_code}
                              {pt.phone ? ` · ${pt.phone}` : ''}
                            </div>
                          </div>
                          {selectedPatient?.id === pt.id && (
                            <span className="consult-badge patient">Selected</span>
                          )}
                        </button>
                      ))}
                      {patients.length === 0 && (
                        <p className="field-hint">No patients found. Click &ldquo;New Patient&rdquo; to register one.</p>
                      )}
                    </div>
                  </>
                )}

                <div className="form-field">
                  <label htmlFor="chief-complaint">Chief Complaint / Visit Title</label>
                  <input
                    id="chief-complaint"
                    type="text"
                    className="form-control"
                    placeholder="e.g. Persistent cough & fever follow-up"
                    value={chiefComplaint}
                    onChange={(e) => setChiefComplaint(e.target.value)}
                  />
                </div>

                <div className="form-grid">
                  <div className="form-field">
                    <label htmlFor="consult-target-lang">Target Translation Language</label>
                    <select
                      id="consult-target-lang"
                      className="form-control"
                      value={targetLanguage}
                      onChange={(e) => setTargetLanguage(e.target.value)}
                    >
                      {languageOptions
                        .filter((o) => o.value !== 'auto')
                        .map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                    </select>
                  </div>
                  <div className="form-field">
                    <label htmlFor="consult-lang-mode">Speech Language Mode</label>
                    <select
                      id="consult-lang-mode"
                      className="form-control"
                      value={languageMode}
                      onChange={(e) => setLanguageMode(e.target.value)}
                    >
                      <option value="auto">Auto-detect (Multilingual)</option>
                      <option value="manual">Single Language Hint</option>
                    </select>
                  </div>
                </div>

                {enrolledDoctors.length > 0 && (
                  <div className="form-field">
                    <label>Pre-select Co-Attending Enrolled Doctors</label>
                    <div className="consult-participant-chips">
                      {enrolledDoctors.map((doc) => (
                        <button
                          key={doc.doctor_user_id}
                          type="button"
                          className={`consult-badge ${
                            preSelectedDocIds.includes(doc.doctor_user_id) ? 'doctor' : ''
                          }`}
                          onClick={() => togglePreselectedDoc(doc.doctor_user_id)}
                        >
                          {doc.display_name}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <label className="mva-checkbox-row">
                  <input
                    type="checkbox"
                    checked={consentChecked}
                    onChange={(e) => setConsentChecked(e.target.checked)}
                  />
                  <span>
                    Patient verbal/written consent confirmed for medical transcription and temporary audio
                    processing (deleted immediately after approval).
                  </span>
                </label>
              </section>

              {/* Right Panel: Live Recording + Add Doctor + Prerecorded Upload */}
              <section className="panel-card mva-card" aria-label="Live consultation controls">
                <div className="panel-header">
                  <h2>2. Live Recording &amp; Multi-Doctor Session</h2>
                  {isRecording && (
                    <span className="consult-badge danger">
                      REC {elapsedSeconds.toFixed(1)}s
                    </span>
                  )}
                </div>

                <div className="consult-tabs">
                  {!isRecording ? (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={processingUpload}
                      onClick={handleStartConsultationRecording}
                    >
                      <Mic size={16} />
                      Start Consultation Recording
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setShowAddDoctorModal(true)}
                      >
                        <UserPlus size={16} />
                        Add Doctor (Mid-Consultation)
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={processingUpload}
                        onClick={handleStopAndTranscribe}
                      >
                        <Square size={16} />
                        Stop Consultation &amp; Transcribe
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={handleAbandonActive}
                      >
                        Abandon
                      </button>
                    </>
                  )}
                </div>

                {!isRecording && (
                  <div className="mva-recorder-box">
                    <span className="field-hint">
                      Or upload an existing consultation recording file (WAV/MP3/WebM/M4A/OGG/FLAC) for review:
                    </span>
                    <div className="consult-tabs">
                      <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
                        <Upload size={15} />
                        {prerecordedFile ? prerecordedFile.name : 'Choose Consultation Audio'}
                        <input
                          type="file"
                          accept=".wav,.mp3,.m4a,.ogg,.flac,.webm,audio/*"
                          onChange={(e) => setPrerecordedFile(e.target.files?.[0] || null)}
                          style={{ display: 'none' }}
                        />
                      </label>
                      {prerecordedFile && (
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={processingUpload}
                          onClick={handleStartAndUploadFile}
                        >
                          {processingUpload ? (
                            <>
                              <Loader2 size={15} className="spin" />
                              Processing...
                            </>
                          ) : (
                            'Transcribe Uploaded Consultation'
                          )}
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {processingUpload && (
                  <div className="loading-inline">
                    <Loader2 size={18} className="spin" />
                    <span>
                      Running Gemini speaker diarization and SpeechBrain doctor voice identification...
                    </span>
                  </div>
                )}

                {activeConsultation && (
                  <div className="consult-live-strip">
                    <div className="panel-header">
                      <strong>Session: {activeConsultation.consultation_code}</strong>
                      <span className="consult-badge">{activeConsultation.status.replace(/_/g, ' ')}</span>
                    </div>
                    <div className="consult-participant-chips">
                      {(activeConsultation.participants || []).map((p) => (
                        <span
                          key={p.id}
                          className={`consult-badge ${
                            p.role.includes('doctor') ? 'doctor' : p.role === 'patient' ? 'patient' : 'unknown'
                          }`}
                        >
                          {p.display_name}
                        </span>
                      ))}
                    </div>
                    {liveMatches.length > 0 && (
                      <div className="mva-stack">
                        <span className="field-hint">Live Provisional Voice Identification Feed:</span>
                        {liveMatches.map((m, idx) => (
                          <div key={`${m.chunk_index}-${idx}`} className="consult-subtext">
                            Chunk #{m.chunk_index}: <strong>{m.display_name}</strong> ({m.decision}
                            {m.confidence !== null && m.confidence !== undefined
                              ? ` · score ${m.confidence.toFixed(2)}`
                              : ''}
                            )
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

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
              </section>
            </div>

            {activeConsultation && (activeConsultation.segments || []).length > 0 && (
              <ConsultationReviewPanel
                consultation={activeConsultation}
                onUpdated={(updated) => {
                  setActiveConsultation(updated);
                  loadHistory();
                }}
              />
            )}
          </>
        )}

        {showAddDoctorModal && activeConsultation && (
          <AddDoctorModal
            enrolledDoctors={enrolledDoctors}
            existingDoctorIds={(activeConsultation.participants || [])
              .map((p) => p.doctor_user_id)
              .filter(Boolean)}
            elapsedSeconds={elapsedSeconds}
            onClose={() => setShowAddDoctorModal(false)}
            onAddDoctor={handleAddDoctorLive}
          />
        )}
      </div>
    </DashboardLayout>
  );
}
