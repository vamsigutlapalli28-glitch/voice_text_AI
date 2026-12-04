import { MemoryRouter } from 'react-router-dom';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext.jsx';
import ConsultationsPage from '../pages/ConsultationsPage.jsx';
import PatientPortalPage from '../pages/PatientPortalPage.jsx';
import SettingsPage from '../pages/SettingsPage.jsx';
import * as apiService from '../services/api.js';
import { downsampleFloat32, encodePcmToWavBlob } from '../utils/wavRecorder.js';

vi.mock('../services/api.js', async () => {
  const actual = await vi.importActual('../services/api.js');
  return {
    ...actual,
    fetchCurrentUser: vi.fn(),
    fetchHealth: vi.fn().mockResolvedValue({
      status: 'healthy',
      default_model: 'gemini-3.5-transcribe',
      text_model: 'gemini-3.8-flash',
      gemini_configured: true,
      online_only: true,
    }),
    fetchSupportedLanguages: vi.fn().mockResolvedValue({
      languages: [
        { code: 'en', name: 'English', native_name: 'English', region: 'Global' },
        { code: 'te', name: 'Telugu', native_name: 'తెలుగు', region: 'India' },
      ],
    }),
    fetchMyVoiceProfile: vi.fn().mockResolvedValue({
      enrolled: true,
      status: 'active',
      model_name: 'speechbrain/spkrec-ecapa-voxceleb',
      model_version: 'ecapa-voxceleb-v1',
      duration_seconds: 12.0,
      snr_db: 18.2,
      quality_score: 0.94,
      consent_given: true,
      speechbrain_runtime_available: true,
    }),
    enrollMyVoiceProfile: vi.fn(),
    deleteMyVoiceProfile: vi.fn().mockResolvedValue({ message: 'Deleted' }),
    fetchEnrolledDoctors: vi.fn().mockResolvedValue({
      items: [
        {
          doctor_user_id: 2,
          name: 'Dr. Arjun',
          display_name: 'Dr. Arjun',
          specialty: 'Cardiology',
          model_version: 'ecapa-tdnn-v1',
          quality_score: 0.91,
        },
      ],
    }),
    searchPatients: vi.fn().mockResolvedValue({
      total: 1,
      items: [
        {
          id: 10,
          patient_code: 'PT-RAHUL01',
          full_name: 'Rahul Sharma',
          phone: '+91-9876543210',
          email: 'rahul@patient.org',
          preferred_language: 'te',
        },
      ],
    }),
    createPatient: vi.fn(),
    fetchConsultations: vi.fn().mockResolvedValue({ total: 1, items: [] }),
    startConsultation: vi.fn(),
    fetchConsultationDetail: vi.fn(),
    completeConsultationRecording: vi.fn(),
    approveConsultation: vi.fn(),
    exportConsultationReport: vi.fn().mockResolvedValue(undefined),
    fetchPatientPortalConsultations: vi.fn().mockResolvedValue({
      total: 1,
      items: [
        {
          id: 77,
          consultation_code: 'CON-20261204-ABCD1',
          title: 'Rahul Sharma — Fever Follow-up',
          chief_complaint: 'Fever Follow-up',
          status: 'shared_with_patient',
          patient_name: 'Rahul Sharma',
          patient_code: 'PT-RAHUL01',
          doctor_names: ['Dr. Priya', 'Dr. Arjun'],
          target_language: 'en',
          summary_notes: 'Take prescribed medication and rest.',
          segments: [
            {
              id: 501,
              sequence_number: 1,
              raw_gemini_speaker_label: 'Speaker 1',
              speaker_role: 'doctor',
              speaker_display_name: 'Dr. Priya',
              original_text: 'How long have you had this fever?',
              translated_text: 'How long have you had this fever?',
              romanized_text: null,
            },
            {
              id: 502,
              sequence_number: 2,
              raw_gemini_speaker_label: 'Speaker 2',
              speaker_role: 'patient',
              speaker_display_name: 'Patient (Rahul Sharma)',
              original_text: 'నాకు రెండు రోజులుగా జ్వరంగా ఉంది.',
              romanized_text: 'Naaku rendu rojuluga jwaramga undi.',
              translated_text: 'I have had fever for two days.',
            },
          ],
          created_at: '2026-12-04T10:00:00Z',
        },
      ],
    }),
  };
});

function setSessionUser(role = 'doctor') {
  const userObj = {
    id: role === 'doctor' ? 1 : 99,
    name: role === 'doctor' ? 'Dr. Priya' : 'Rahul Sharma',
    email: role === 'doctor' ? 'priya@clinic.org' : 'rahul@patient.org',
    role,
    preferred_language: 'en',
    theme_preference: 'dark-navy',
    default_model: 'gemini-3.5-transcribe',
  };
  localStorage.setItem('voicetext_access_token', 'test-jwt');
  localStorage.setItem('voicetext_user', JSON.stringify(userObj));
  apiService.fetchCurrentUser.mockResolvedValue(userObj);
}

describe('Doctor-Patient Consultation & Voice Profile UI', () => {
  beforeEach(() => {
    cleanup();
    localStorage.clear();
    vi.clearAllMocks();
  });

  it('shows Doctor Voice Registration card inside SettingsPage for clinicians', async () => {
    setSessionUser('doctor');
    render(
      <MemoryRouter>
        <AuthProvider>
          <SettingsPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Doctor Voice Registration/i)).toBeInTheDocument();
    expect(await screen.findByText(/Voiceprint Active/i)).toBeInTheDocument();
  });

  it('renders Consultations studio with patient lookup, upload review, speaker views, and Approve & Save', async () => {
    setSessionUser('doctor');

    const processedConsult = {
      id: 88,
      consultation_code: 'CON-20261204-NEW01',
      patient_id: 10,
      patient_name: 'Rahul Sharma',
      patient_code: 'PT-RAHUL01',
      title: 'Rahul Sharma — Cough',
      target_language: 'en',
      language_mode: 'auto',
      selected_model: 'gemini-3.5-transcribe',
      status: 'pending_review',
      current_stage: 'pending_review',
      patient_consent_given: true,
      audio_retained: true,
      participants: [
        { id: 1, role: 'primary_doctor', doctor_user_id: 1, display_name: 'Dr. Priya' },
        { id: 2, role: 'patient', patient_id: 10, display_name: 'Patient (Rahul Sharma)' },
      ],
      segments: [
        {
          id: 901,
          participant_id: 1,
          sequence_number: 1,
          raw_gemini_speaker_label: 'Speaker 1',
          speaker_role: 'doctor',
          speaker_display_name: 'Dr. Priya',
          start_time: 0.0,
          end_time: 3.0,
          original_text: 'Please describe your symptoms.',
          translated_text: 'Please describe your symptoms.',
          romanized_text: null,
          voice_match_status: 'matched',
          match_confidence: 0.89,
          is_edited: false,
        },
        {
          id: 902,
          participant_id: 2,
          sequence_number: 2,
          raw_gemini_speaker_label: 'Speaker 2',
          speaker_role: 'patient',
          speaker_display_name: 'Patient (Rahul Sharma)',
          start_time: 3.0,
          end_time: 6.0,
          original_text: 'నాకు దగ్గు ఉంది.',
          romanized_text: 'Naaku daggu undi.',
          translated_text: 'I have a cough.',
          voice_match_status: 'matched',
          match_confidence: 0.21,
          is_edited: false,
        },
      ],
      versions: [{ id: 1, version_number: 1, version_type: 'ai_original' }],
      created_at: '2026-12-04T10:00:00Z',
    };

    apiService.startConsultation.mockResolvedValueOnce(processedConsult);
    apiService.completeConsultationRecording.mockResolvedValueOnce(processedConsult);
    apiService.approveConsultation.mockResolvedValueOnce({
      ...processedConsult,
      status: 'shared_with_patient',
      audio_retained: false,
    });

    const { container } = render(
      <MemoryRouter>
        <AuthProvider>
          <ConsultationsPage />
        </AuthProvider>
      </MemoryRouter>
    );

    const patientBtn = await screen.findByText('Rahul Sharma');
    fireEvent.click(patientBtn);

    const checkboxes = container.querySelectorAll('input[type="checkbox"]');
    fireEvent.click(checkboxes[0]);

    const fileInput = container.querySelector('input[type="file"]');
    const sampleWav = new File(['RIFF'], 'consult.wav', { type: 'audio/wav' });
    fireEvent.change(fileInput, { target: { files: [sampleWav] } });

    const transcribeBtn = await screen.findByRole('button', { name: /Transcribe Uploaded Consultation/i });
    fireEvent.click(transcribeBtn);

    expect(await screen.findByLabelText(/Doctor transcript review panel/i)).toBeInTheDocument();
    expect((await screen.findAllByText('Please describe your symptoms.')).length).toBeGreaterThan(0);
    expect(screen.getByText(/Naaku daggu undi\./i)).toBeInTheDocument();

    // Switch to Speaker-wise View
    fireEvent.click(screen.getByRole('button', { name: /Speaker-wise View/i }));
    expect(screen.getAllByText(/Dr\. Priya/i).length).toBeGreaterThan(0);

    // Approve & Save triggers audio purge notice
    fireEvent.click(screen.getByRole('button', { name: /Approve & Save/i }));
    await waitFor(() => expect(apiService.approveConsultation).toHaveBeenCalledWith(88, expect.anything()));
  });

  it('renders approved reports and PDF export inside PatientPortalPage', async () => {
    setSessionUser('patient');
    render(
      <MemoryRouter>
        <AuthProvider>
          <PatientPortalPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('CON-20261204-ABCD1')).toBeInTheDocument();
    expect(screen.getByText('Take prescribed medication and rest.')).toBeInTheDocument();
    expect(screen.getByText('I have had fever for two days.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Download PDF/i }));
    await waitFor(() =>
      expect(apiService.exportConsultationReport).toHaveBeenCalledWith(77, 'pdf', 'CON-20261204-ABCD1')
    );
  });

  it('distinguishes backend 503 errors, timeouts, and network errors accurately in extractApiErrorMessage', () => {
    expect(
      apiService.extractApiErrorMessage({
        code: 'ECONNABORTED',
        message: 'timeout of 90000ms exceeded',
      })
    ).toMatch(/timed out/i);

    expect(
      apiService.extractApiErrorMessage({
        response: {
          status: 503,
          data: { detail: 'VOICE_EMBEDDING_KEY is not configured in production.' },
        },
      })
    ).toBe('VOICE_EMBEDDING_KEY is not configured in production.');

    expect(
      apiService.extractApiErrorMessage({
        code: 'ERR_NETWORK',
        message: 'Network Error',
      })
    ).toMatch(/Unable to connect to the server/i);

    expect(apiService.resolveApiBaseUrl()).toMatch(/^http:\/\/localhost:8000$|^https:\/\/voice-text-ai-dh6i\.onrender\.com$/);
  });

  it('encodes 16kHz 16-bit mono PCM WAV blobs properly for voice enrollment', async () => {
    const raw48k = new Float32Array(48000).fill(0.25);
    const down16k = downsampleFloat32(raw48k, 48000, 16000);
    expect(down16k.length).toBe(16000);

    const wavBlob = encodePcmToWavBlob(down16k, 16000);
    expect(wavBlob.type).toBe('audio/wav');
    expect(wavBlob.size).toBe(44 + 16000 * 2);

    const ab = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsArrayBuffer(wavBlob);
    });
    const bytes = new Uint8Array(ab);
    expect(String.fromCharCode(...bytes.slice(0, 4))).toBe('RIFF');
    expect(String.fromCharCode(...bytes.slice(8, 12))).toBe('WAVE');
    const view = new DataView(bytes.buffer);
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16000); // 16kHz
    expect(view.getUint16(34, true)).toBe(16); // 16-bit PCM
  });
});
