import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext.jsx';
import ProtectedRoute from '../components/ProtectedRoute.jsx';
import TranscriptionResultCard from '../components/TranscriptionResultCard.jsx';
import HomePage from '../pages/HomePage.jsx';
import DashboardPage from '../pages/DashboardPage.jsx';
import HistoryPage from '../pages/HistoryPage.jsx';
import LoginPage from '../pages/LoginPage.jsx';
import RegisterPage from '../pages/RegisterPage.jsx';
import SettingsPage from '../pages/SettingsPage.jsx';
import TranscribePage from '../pages/TranscribePage.jsx';
import LiveTranscribePage from '../pages/LiveTranscribePage.jsx';
import * as apiService from '../services/api.js';

vi.mock('../services/api.js', async () => {
  const actual = await vi.importActual('../services/api.js');
  return {
    ...actual,
    fetchHealth: vi.fn().mockResolvedValue({
      status: 'healthy',
      default_model: 'gemini-3.5-transcribe',
      text_model: 'gemini-3.8-flash',
      gemini_configured: false,
      online_only: true,
    }),
    fetchSupportedLanguages: vi.fn().mockResolvedValue({
      total: 8,
      default_model: 'gemini-3.5-transcribe',
      disclaimer: 'Recognition accuracy varies with audio clarity.',
      languages: [
        { code: 'en', name: 'English', native_name: 'English', region: 'Global' },
        { code: 'te', name: 'Telugu', native_name: 'తెలుగు', region: 'India' },
        { code: 'hi', name: 'Hindi', native_name: 'हिन्दी', region: 'India' },
        { code: 'ta', name: 'Tamil', native_name: 'தமிழ்', region: 'India' },
        { code: 'kn', name: 'Kannada', native_name: 'ಕನ್ನಡ', region: 'India' },
      ],
    }),
    registerAccount: vi.fn(),
    transcribeAudioFile: vi.fn(),
    transliterateText: vi.fn(),
    translateTranscript: vi.fn(),
    fetchDashboardStats: vi.fn().mockResolvedValue({
      total_transcriptions: 4,
      total_words: 420,
      total_audio_seconds: 125,
      average_audio_seconds: 31,
      longest_audio_seconds: 65,
      language_count: 2,
      recent_transcriptions: [
        {
          id: 1,
          filename: 'sync_call.wav',
          detected_language: 'en',
          detected_language_name: 'English',
          transcript_preview: 'Speaker 1: Hello there, how are you?',
          selected_model: 'gemini-3.5-transcribe',
          audio_duration: 12,
        },
      ],
      language_stats: [{ language_code: 'en', language_name: 'English', count: 4, percent: 100 }],
      model_usage: [{ model: 'gemini-3.5-transcribe', count: 4, total_audio_seconds: 125 }],
      daily_activity: [],
    }),
    fetchMultilingualConversations: vi.fn().mockResolvedValue({ items: [] }),
    fetchTranscriptions: vi.fn().mockResolvedValue({ total: 1, items: [] }),
  };
});

function renderWithProviders(ui, initialRoute = '/') {
  return render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AuthProvider>{ui}</AuthProvider>
    </MemoryRouter>
  );
}

describe('VoiceText AI Frontend', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });

  it('renders landing page hero, interactive demo tabs, and FAQ accordion', async () => {
    renderWithProviders(<HomePage />);

    expect(await screen.findByText(/Backend Connected \(gemini-3\.5-transcribe\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Turn Your Voice Into/i)).toBeInTheDocument();

    const teluguTab = screen.getByRole('tab', { name: /Telugu — Voice Note/i });
    fireEvent.click(teluguTab);
    expect(screen.getByText(/నమస్కారం/i)).toBeInTheDocument();

    const faqBtn = screen.getByRole('button', {
      name: /Which audio formats are supported for upload and microphone recording\?/i,
    });
    fireEvent.click(faqBtn);
    expect(
      screen.getByText(/Audio uploads support MP3, WAV, M4A, FLAC, and OGG up to the configured size limit/i)
    ).toBeInTheDocument();
  });

  it('redirects unauthenticated users from protected routes to /login', () => {
    renderWithProviders(
      <Routes>
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <div>Private Dashboard</div>
            </ProtectedRoute>
          }
        />
        <Route path="/login" element={<LoginPage />} />
      </Routes>,
      '/dashboard'
    );

    expect(screen.getByRole('heading', { name: /Sign In to VoiceText AI/i })).toBeInTheDocument();
    expect(screen.queryByText('Private Dashboard')).not.toBeInTheDocument();
  });

  it('validates registration password mismatch and resets spinner on error/backend unavailable', async () => {
    renderWithProviders(<RegisterPage />, '/register');

    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Asha Rao' } });
    fireEvent.change(screen.getByLabelText(/Email Address/i), { target: { value: 'asha@example.com' } });
    fireEvent.change(screen.getByLabelText(/Password \(min 8 characters\)/i), {
      target: { value: 'StrongPass123!' },
    });
    fireEvent.change(screen.getByLabelText(/Confirm Password/i), {
      target: { value: 'DifferentPass!' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Passwords do not match.');
    expect(apiService.registerAccount).not.toHaveBeenCalled();

    // Fix confirm password & test duplicate email from backend
    fireEvent.change(screen.getByLabelText(/Confirm Password/i), {
      target: { value: 'StrongPass123!' },
    });
    apiService.registerAccount.mockRejectedValueOnce({
      response: { status: 409, data: { detail: 'An account with this email already exists.' } },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'An account with this email already exists.'
    );
    expect(screen.getByRole('button', { name: /Create Account/i })).toBeEnabled();

    // Test backend unavailable (network error) resets spinner and shows clear error
    apiService.registerAccount.mockRejectedValueOnce({ code: 'ERR_NETWORK', message: 'Network Error' });
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Unable to connect to the server. Please try again.'
    );
    expect(screen.getByRole('button', { name: /Create Account/i })).toBeEnabled();
  });

  it('shows success message and navigates on valid registration', async () => {
    apiService.registerAccount.mockResolvedValueOnce({
      access_token: 'jwt-valid-token',
      user: {
        id: 1,
        name: 'Asha Rao',
        email: 'asha@example.com',
        preferred_language: 'auto',
        theme_preference: 'dark-navy',
        default_model: 'gemini-3.5-transcribe',
      },
    });

    renderWithProviders(
      <Routes>
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/dashboard" element={<div>Dashboard Ready</div>} />
      </Routes>,
      '/register'
    );

    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Asha Rao' } });
    fireEvent.change(screen.getByLabelText(/Email Address/i), { target: { value: 'asha@example.com' } });
    fireEvent.change(screen.getByLabelText(/Password \(min 8 characters\)/i), {
      target: { value: 'StrongPass123!' },
    });
    fireEvent.change(screen.getByLabelText(/Confirm Password/i), {
      target: { value: 'StrongPass123!' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }));

    expect(await screen.findByRole('status')).toHaveTextContent(/Account created successfully/i);
    expect(await screen.findByText('Dashboard Ready', {}, { timeout: 2000 })).toBeInTheDocument();
  });

  it('validates unsupported file types and lists Romanized Indian language options', async () => {
    renderWithProviders(<TranscribePage />);
    await waitFor(() => expect(screen.getByText(/Backend Online/i)).toBeInTheDocument());

    const select = screen.getByLabelText(/Spoken Language/i);
    expect(select).toHaveTextContent('Telugu (తెలుగు)');
    expect(select).toHaveTextContent('Telugu (Roman)');
    expect(select).toHaveTextContent('Hindi (Roman)');
    expect(select).toHaveTextContent('Gujarati (Roman)');

    const modelSelect = screen.getByLabelText(/Gemini Model/i);
    expect(modelSelect).toHaveTextContent('gemini-3.5-transcribe');
    expect(modelSelect).toHaveTextContent('gemini-3.8-flash');
    expect(modelSelect).not.toHaveTextContent(/gemini-4-/i);

    const fileInput = document.querySelector('input[type="file"]');
    const badFile = new File(['plain text'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(fileInput, { target: { files: [badFile] } });

    expect(screen.getByRole('alert')).toHaveTextContent(/Unsupported file format '\.txt'/i);
  });

  it('displays honest batch microphone notice on Live Speech-to-Text page', async () => {
    renderWithProviders(<LiveTranscribePage />);
    await waitFor(() => expect(screen.getByText(/Backend Online/i)).toBeInTheDocument());

    expect(screen.getByText(/Batch Microphone Mode:/i)).toBeInTheDocument();
    expect(screen.getByText(/Real-time streaming is reserved for a future phase/i)).toBeInTheDocument();
  });

  it('supports Original Script, Romanized Script, English Translation, and Show All Three output modes', async () => {
    apiService.transliterateText.mockResolvedValueOnce({
      language_code: 'te',
      language_name: 'Telugu',
      romanized_text: 'Nenu bagunnanu',
    });
    apiService.translateTranscript.mockResolvedValueOnce({
      target_language: 'en',
      target_language_name: 'English',
      translated_text: 'I am fine.',
    });

    renderWithProviders(
      <TranscriptionResultCard
        result={{
          filename: 'telugu_clip.wav',
          transcript_text: 'నేను బాగున్నాను',
          detected_language: 'te',
          detected_language_name: 'Telugu',
          language_source: 'user-selected',
          selected_model: 'gemini-3.5-transcribe',
          transcription_mode: 'online_batch',
          audio_duration_seconds: 2.0,
          disclaimer: 'Accuracy varies.',
        }}
      />
    );

    // Search highlight in Original Script
    const searchInput = screen.getByLabelText(/Search within transcript/i);
    fireEvent.change(searchInput, { target: { value: 'బాగున్నాను' } });
    expect(screen.getByText('1 match')).toBeInTheDocument();

    // Switch to Romanized Script and generate transliteration
    fireEvent.click(screen.getByRole('tab', { name: 'Romanized Script' }));
    fireEvent.click(screen.getByRole('button', { name: /Romanize/i }));
    expect(await screen.findByText('Nenu bagunnanu')).toBeInTheDocument();

    // Switch to English Translation and translate
    fireEvent.click(screen.getByRole('tab', { name: 'English Translation' }));
    fireEvent.click(screen.getByRole('button', { name: /^Translate$/i }));
    expect(await screen.findByText('I am fine.')).toBeInTheDocument();

    // Show All Three simultaneously with individual Copy/Edit/Download controls
    fireEvent.click(screen.getByRole('tab', { name: 'Show All Three' }));
    expect(screen.getByLabelText('Original Script')).toBeInTheDocument();
    expect(screen.getByLabelText('Romanized Script')).toBeInTheDocument();
    expect(screen.getByLabelText('English Translation')).toBeInTheDocument();
    expect(screen.getByLabelText('Edit Romanized Script')).toBeInTheDocument();
  });

  it('shows loading state, handles API errors safely, and renders uploaded audio transcript on success', async () => {
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:demo-audio');
    URL.revokeObjectURL = vi.fn();
    try {
      let rejectFirst;
      apiService.transcribeAudioFile
        .mockImplementationOnce(
          () =>
            new Promise((_resolve, reject) => {
              rejectFirst = reject;
            })
        )
        .mockResolvedValueOnce({
          filename: 'demo.wav',
          transcript_text: 'Hello from Gemini 3.5 Transcribe.',
          detected_language: 'en',
          detected_language_name: 'English',
          language_source: 'auto-detected',
          selected_model: 'gemini-3.5-transcribe',
          transcription_mode: 'online_batch',
          audio_duration_seconds: 1.5,
          segments: [],
          disclaimer: 'Accuracy varies.',
        });

      renderWithProviders(<TranscribePage />);
      await waitFor(() => expect(screen.getByText(/Backend Online/i)).toBeInTheDocument());

      const fileInput = document.querySelector('input[type="file"]');
      const wavFile = new File(['RIFFdemo'], 'demo.wav', { type: 'audio/wav' });
      fireEvent.change(fileInput, { target: { files: [wavFile] } });

      const submitBtn = screen.getByRole('button', { name: /Transcribe Audio Online/i });
      expect(submitBtn).toBeEnabled();

      fireEvent.click(submitBtn);
      expect(await screen.findByText(/Transcribing Online\.\.\./i)).toBeInTheDocument();

      rejectFirst({
        response: { status: 502, data: { detail: 'Upstream Gemini API rejected the configured API key or permissions.' } },
      });
      expect(await screen.findByRole('alert')).toHaveTextContent(/Upstream Gemini API rejected/i);
      expect(screen.getByRole('button', { name: /Transcribe Audio Online/i })).toBeEnabled();

      fireEvent.click(screen.getByRole('button', { name: /Transcribe Audio Online/i }));
      expect(await screen.findByText('Hello from Gemini 3.5 Transcribe.')).toBeInTheDocument();
    } finally {
      cleanup();
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });

  it('renders speaker-labelled dialogue without duplicating "Speaker" prefix', () => {
    render(
      <TranscriptionResultCard
        result={{
          filename: 'dialogue.wav',
          transcript_text: '**Speaker 1**\nHello\n\n**Speaker 2**\nHi',
          detected_language: 'en',
          detected_language_name: 'English',
          language_source: 'auto-detected',
          selected_model: 'gemini-3.5-transcribe',
          transcription_mode: 'online_batch',
          audio_duration_seconds: 4.0,
          supports_diarization: true,
          segments: [
            { id: 1, speaker: 'Speaker 1', start: 0.0, end: 1.5, text: 'Hello, how are you?' },
            { id: 2, speaker: 'spk_2', start: 1.6, end: 3.5, text: 'I am fine, thank you!' },
          ],
          disclaimer: 'Accuracy varies.',
        }}
      />
    );

    expect(screen.getByText('Speaker 1')).toBeInTheDocument();
    expect(screen.getByText('Speaker 2')).toBeInTheDocument();
    expect(screen.queryByText(/Speaker Speaker 1/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Speaker spk_2/i)).not.toBeInTheDocument();
    expect(screen.getByText('Hello, how are you?')).toBeInTheDocument();
    expect(screen.getByText('I am fine, thank you!')).toBeInTheDocument();
    cleanup();
  });

  it('renders 3D SaaS Landing headline/CTAs, Dashboard stats/waveform, History, and Settings cleanly', async () => {
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/Your Voice\. Every Language\./i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Get Started/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Explore Features/i })).toBeInTheDocument();
    cleanup();

    renderWithProviders(<DashboardPage />, '/dashboard');
    expect(await screen.findByText('Total Transcriptions')).toBeInTheDocument();
    expect(screen.getByText('420 total words')).toBeInTheDocument();
    expect(screen.getByText('VoiceText AI Telemetry Waveform')).toBeInTheDocument();
    expect(screen.getByText('Recent Conversations')).toBeInTheDocument();
    cleanup();

    renderWithProviders(<HistoryPage />, '/history');
    expect(await screen.findByRole('heading', { name: /Saved Transcripts/i })).toBeInTheDocument();
    expect(screen.getByLabelText('Filter by language')).toBeInTheDocument();
    cleanup();

    renderWithProviders(<SettingsPage />, '/settings');
    expect(await screen.findByText(/Profile & Transcription Preferences/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Theme Preference')).toBeInTheDocument();
    cleanup();
  });
});
