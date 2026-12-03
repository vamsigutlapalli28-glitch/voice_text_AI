import { MemoryRouter } from 'react-router-dom';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext.jsx';
import MultilingualVoiceAssistantPage from '../pages/MultilingualVoiceAssistantPage.jsx';
import * as apiService from '../services/api.js';

vi.mock('../services/api.js', async () => {
  const actual = await vi.importActual('../services/api.js');
  return {
    ...actual,
    fetchHealth: vi.fn().mockResolvedValue({
      status: 'healthy',
      default_model: 'gemini-3.5-transcribe',
      text_model: 'gemini-3.8-flash',
      gemini_configured: true,
      online_only: true,
    }),
    fetchMultilingualConversations: vi.fn(),
    createMultilingualConversation: vi.fn(),
    fetchMultilingualConversationDetail: vi.fn(),
    fetchMultilingualConversationStatus: vi.fn(),
    fetchConversationAudioBlobUrl: vi.fn().mockResolvedValue('blob:conv-audio'),
    updateConversationSpeaker: vi.fn(),
    updateConversationSegment: vi.fn(),
    updateConversationSegmentLanguage: vi.fn(),
    translateConversationSegment: vi.fn(),
    translateMultilingualConversation: vi.fn(),
    romanizeConversationSegment: vi.fn(),
    romanizeMultilingualConversation: vi.fn(),
    exportMultilingualConversation: vi.fn().mockResolvedValue(undefined),
    deleteMultilingualConversation: vi.fn().mockResolvedValue({ message: 'Deleted' }),
    retryMultilingualConversation: vi.fn(),
  };
});

function buildSampleConversation({ speaker1Name = 'Speaker 1', seg1Text = 'నేను బాగున్నాను.' } = {}) {
  return {
    id: 42,
    user_id: 1,
    title: 'Telugu Hindi English Sync',
    source_filename: 'sync.wav',
    target_language: 'en',
    language_mode: 'auto',
    auto_translate: true,
    status: 'completed_with_warnings',
    current_stage: 'completed',
    speaker_count: 3,
    segment_count: 3,
    experimental_speaker_warning: true,
    duration_seconds: 6.5,
    file_size_bytes: 32000,
    selected_model: 'gemini-3.5-transcribe',
    warning_message: 'Detected 3 speakers. Attribution involving 3 or more speakers is experimental.',
    error_message: null,
    has_timestamps: true,
    audio_available: true,
    created_at: '2026-12-03T10:00:00Z',
    updated_at: '2026-12-03T10:00:05Z',
    speakers: [
      {
        id: 10,
        conversation_id: 42,
        speaker_label: 'Speaker 1',
        display_name: speaker1Name,
        color_hex: '#8b5cf6',
        preferred_language: null,
        segment_count: 2,
        total_duration_seconds: 4.0,
        detected_languages: ['te'],
        created_at: '2026-12-03T10:00:01Z',
      },
      {
        id: 11,
        conversation_id: 42,
        speaker_label: 'Speaker 2',
        display_name: 'Speaker 2',
        color_hex: '#3b82f6',
        preferred_language: null,
        segment_count: 1,
        total_duration_seconds: 2.0,
        detected_languages: ['hi'],
        created_at: '2026-12-03T10:00:01Z',
      },
      {
        id: 12,
        conversation_id: 42,
        speaker_label: 'Speaker 3',
        display_name: 'Speaker 3',
        color_hex: '#10b981',
        preferred_language: null,
        segment_count: 0,
        total_duration_seconds: null,
        detected_languages: ['en'],
        created_at: '2026-12-03T10:00:01Z',
      },
    ],
    segments: [
      {
        id: 100,
        conversation_id: 42,
        speaker_id: 10,
        speaker_label: 'Speaker 1',
        speaker_display_name: speaker1Name,
        speaker_color: '#8b5cf6',
        sequence_number: 1,
        start_time: 0.0,
        end_time: 2.0,
        detected_language: 'te',
        detected_language_name: 'Telugu',
        original_text: seg1Text,
        romanized_text: 'Nenu bagunnanu.',
        confidence: null,
        translations: [
          {
            id: 200,
            segment_id: 100,
            target_language: 'en',
            target_language_name: 'English',
            translated_text: 'I am fine.',
            translation_status: 'completed',
            model_used: 'gemini-3.8-flash',
            created_at: '2026-12-03T10:00:02Z',
            updated_at: '2026-12-03T10:00:02Z',
          },
        ],
        created_at: '2026-12-03T10:00:01Z',
        updated_at: '2026-12-03T10:00:01Z',
      },
      {
        id: 101,
        conversation_id: 42,
        speaker_id: 11,
        speaker_label: 'Speaker 2',
        speaker_display_name: 'Speaker 2',
        speaker_color: '#3b82f6',
        sequence_number: 2,
        start_time: 2.2,
        end_time: 4.2,
        detected_language: 'hi',
        detected_language_name: 'Hindi',
        original_text: 'मैं ठीक हूँ।',
        confidence: null,
        translations: [
          {
            id: 201,
            segment_id: 101,
            target_language: 'en',
            target_language_name: 'English',
            translated_text: 'I am fine too.',
            translation_status: 'completed',
            model_used: 'gemini-3.8-flash',
            created_at: '2026-12-03T10:00:02Z',
            updated_at: '2026-12-03T10:00:02Z',
          },
        ],
        created_at: '2026-12-03T10:00:01Z',
        updated_at: '2026-12-03T10:00:01Z',
      },
      {
        id: 102,
        conversation_id: 42,
        speaker_id: 10,
        speaker_label: 'Speaker 1',
        speaker_display_name: speaker1Name,
        speaker_color: '#8b5cf6',
        sequence_number: 3,
        start_time: 4.4,
        end_time: 6.4,
        detected_language: 'te',
        detected_language_name: 'Telugu',
        original_text: 'ధన్యవాదాలు.',
        confidence: null,
        translations: [
          {
            id: 202,
            segment_id: 102,
            target_language: 'en',
            target_language_name: 'English',
            translated_text: 'Thank you.',
            translation_status: 'completed',
            model_used: 'gemini-3.8-flash',
            created_at: '2026-12-03T10:00:02Z',
            updated_at: '2026-12-03T10:00:02Z',
          },
        ],
        created_at: '2026-12-03T10:00:01Z',
        updated_at: '2026-12-03T10:00:01Z',
      },
    ],
  };
}

describe('Multilingual Voice Assistant Dashboard', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
    apiService.fetchMultilingualConversations.mockResolvedValue({
      total: 0,
      stats: { total_recordings: 0, processed_conversations: 0, total_speakers_detected: 0 },
      items: [],
    });
  });

  it('validates uploads, runs processing, displays multi-speaker turns, allows editing/renaming/translating/exporting', async () => {
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-conv');
    URL.revokeObjectURL = vi.fn();

    try {
      const initialConv = buildSampleConversation();
      const renamedConv = buildSampleConversation({ speaker1Name: 'Kiran' });
      const editedConv = buildSampleConversation({ speaker1Name: 'Kiran', seg1Text: 'నమస్కారం, నేను బాగున్నాను.' });

      apiService.createMultilingualConversation.mockResolvedValueOnce(initialConv);
      apiService.updateConversationSpeaker.mockResolvedValueOnce({ id: 10, display_name: 'Kiran' });
      apiService.fetchMultilingualConversationDetail
        .mockResolvedValueOnce(renamedConv)
        .mockResolvedValueOnce(editedConv)
        .mockResolvedValueOnce(editedConv);
      apiService.updateConversationSegment.mockResolvedValueOnce({});
      apiService.translateConversationSegment.mockResolvedValueOnce({});
      apiService.translateMultilingualConversation.mockResolvedValueOnce(editedConv);

      render(
        <MemoryRouter initialEntries={['/assistant']}>
          <AuthProvider>
            <MultilingualVoiceAssistantPage />
          </AuthProvider>
        </MemoryRouter>
      );

      // Sidebar navigation includes Voice Assistant and 15-minute diarization limit text
      expect(screen.getByRole('link', { name: /Voice Assistant/i })).toHaveAttribute('href', '/assistant');
      expect(await screen.findByText(/Total Recordings/i)).toBeInTheDocument();
      expect(screen.getByText(/Up to 15 min with diarization/i)).toBeInTheDocument();

      // Rejects invalid file format cleanly
      const fileInput = document.querySelector('input[type="file"]');
      fireEvent.change(fileInput, {
        target: { files: [new File(['bad'], 'notes.txt', { type: 'text/plain' })] },
      });
      expect(screen.getByRole('alert')).toHaveTextContent(/Unsupported format '\.txt'/i);

      // Accepts valid WAV and starts processing
      fireEvent.change(fileInput, {
        target: { files: [new File(['RIFFaudio'], 'sync.wav', { type: 'audio/wav' })] },
      });
      apiService.fetchMultilingualConversations.mockResolvedValueOnce({
        total: 1,
        stats: { total_recordings: 1, processed_conversations: 1, total_speakers_detected: 3 },
        items: [initialConv],
      });

      fireEvent.click(screen.getByRole('button', { name: /Start Multi-Speaker Processing/i }));

      // Verifies 3-speaker warning and chronological preservation (Telugu -> Hindi -> Telugu)
      expect(await screen.findByText(/Attribution involving 3 or more speakers is experimental/i)).toBeInTheDocument();
      expect(screen.getByText('నేను బాగున్నాను.')).toBeInTheDocument();
      expect(screen.getByText('I am fine.')).toBeInTheDocument();
      expect(screen.getByText('मैं ठीक हूँ।')).toBeInTheDocument();
      expect(screen.getByText('I am fine too.')).toBeInTheDocument();
      expect(screen.getByText('ధన్యవాదాలు.')).toBeInTheDocument();

      // Rename Speaker 1 -> Kiran
      fireEvent.click(screen.getByRole('button', { name: /Rename Speaker 1/i }));
      fireEvent.change(screen.getByLabelText(/Edit display name for Speaker 1/i), {
        target: { value: 'Kiran' },
      });
      fireEvent.click(screen.getByRole('button', { name: /Save speaker name/i }));
      await waitFor(() => expect(apiService.updateConversationSpeaker).toHaveBeenCalledWith(10, { display_name: 'Kiran' }));
      expect(await screen.findByRole('button', { name: /Rename Kiran/i })).toBeInTheDocument();

      // Edit turn 1 original transcription
      fireEvent.click(screen.getByRole('button', { name: /Edit original text for turn 1/i }));
      fireEvent.change(screen.getByLabelText(/Edit segment original transcript/i), {
        target: { value: 'నమస్కారం, నేను బాగున్నాను.' },
      });
      fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));
      await waitFor(() =>
        expect(apiService.updateConversationSegment).toHaveBeenCalledWith(100, {
          original_text: 'నమస్కారం, నేను బాగున్నాను.',
        })
      );

      // Translate individual turn and bulk conversation + Export TXT & SRT
      fireEvent.click(screen.getByRole('button', { name: /Translate turn 2/i }));
      await waitFor(() => expect(apiService.translateConversationSegment).toHaveBeenCalledWith(101, 'en'));

      fireEvent.click(screen.getByRole('button', { name: /Translate All Segments/i }));
      await waitFor(() => expect(apiService.translateMultilingualConversation).toHaveBeenCalled());

      fireEvent.click(screen.getByRole('button', { name: /Export SRT Subtitles/i }));
      await waitFor(() => expect(apiService.exportMultilingualConversation).toHaveBeenCalledWith(42, 'srt', 'Telugu Hindi English Sync'));

      fireEvent.click(screen.getByRole('button', { name: /Export TXT/i }));
      await waitFor(() => expect(apiService.exportMultilingualConversation).toHaveBeenCalledWith(42, 'txt', 'Telugu Hindi English Sync'));
    } finally {
      cleanup();
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });

  it('supports Original/Romanized/Translation/Show All Three speaker views, Romanization actions, multi-file batch upload, and unattributed banner', async () => {
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-batch');
    URL.revokeObjectURL = vi.fn();

    try {
      const conv1 = buildSampleConversation();
      const conv2 = {
        ...buildSampleConversation(),
        id: 99,
        title: 'Unattributed Clip',
        source_filename: 'clip2.wav',
        speaker_count: 0,
        diarization_status: 'unattributed',
        speaker_attribution_missing: true,
        experimental_speaker_warning: false,
        warning_message: null,
        speakers: [
          {
            id: 77,
            conversation_id: 99,
            speaker_key: 'unattributed',
            speaker_label: 'Unattributed',
            display_name: 'Unattributed',
            color_hex: '#64748b',
            preferred_language: null,
            segment_count: 1,
            total_duration_seconds: null,
            detected_languages: ['hi'],
            created_at: '2026-12-03T10:05:00Z',
          },
        ],
        segments: [
          {
            id: 500,
            conversation_id: 99,
            speaker_id: 77,
            speaker_key: 'unattributed',
            speaker_label: 'Unattributed',
            speaker_display_name: 'Unattributed',
            speaker_color: '#64748b',
            sequence_number: 1,
            start_time: null,
            end_time: null,
            detected_language: 'hi',
            detected_language_name: 'Hindi',
            original_text: 'नमस्ते दुनिया।',
            romanized_text: null,
            confidence: null,
            translations: [],
            created_at: '2026-12-03T10:05:00Z',
            updated_at: '2026-12-03T10:05:00Z',
          },
        ],
      };

      const romanizedConv1 = {
        ...conv1,
        segments: conv1.segments.map((s) =>
          s.id === 101 ? { ...s, romanized_text: 'Main theek hoon.' } : s
        ),
      };

      apiService.createMultilingualConversation
        .mockResolvedValueOnce(conv1)
        .mockResolvedValueOnce(conv2);
      apiService.romanizeMultilingualConversation.mockResolvedValueOnce(romanizedConv1);
      apiService.romanizeConversationSegment.mockResolvedValueOnce({
        ...conv1.segments[1],
        romanized_text: 'Main theek hoon.',
      });
      apiService.fetchMultilingualConversationDetail.mockResolvedValue(romanizedConv1);

      render(
        <MemoryRouter initialEntries={['/assistant']}>
          <AuthProvider>
            <MultilingualVoiceAssistantPage />
          </AuthProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText(/Total Recordings/i)).toBeInTheDocument();

      // Upload two files at once and process them as isolated conversations
      const fileInput = document.querySelector('input[type="file"]');
      expect(fileInput).toHaveAttribute('multiple');
      const file1 = new File(['RIFF1'], 'meeting1.wav', { type: 'audio/wav' });
      const file2 = new File(['RIFF2'], 'clip2.wav', { type: 'audio/wav' });
      fireEvent.change(fileInput, { target: { files: [file1, file2] } });

      expect(screen.getByText(/2 audio recordings queued/i)).toBeInTheDocument();

      apiService.fetchMultilingualConversations.mockResolvedValueOnce({
        total: 2,
        stats: { total_recordings: 2, processed_conversations: 2, total_speakers_detected: 3 },
        items: [conv2, conv1],
      });

      fireEvent.click(screen.getByRole('button', { name: /Start Processing \(2 Files\)/i }));

      await waitFor(() => expect(apiService.createMultilingualConversation).toHaveBeenCalledTimes(2));

      // Active conversation finishes on conv2 (Unattributed) and displays Unattributed banner without faking Speaker 1
      expect(await screen.findByText(/Speaker attribution was missing from this model response/i)).toBeInTheDocument();
      expect(screen.getByText('नमस्ते दुनिया।')).toBeInTheDocument();

      // Switch to conv1 via history Open button and verify Original Script / Romanized Script / English Translation / Show All Three tabs
      apiService.fetchMultilingualConversationDetail.mockResolvedValueOnce(conv1);
      const openButtons = screen.getAllByRole('button', { name: /^Open$/i });
      fireEvent.click(openButtons[1]);

      expect(await screen.findByText('నేను బాగున్నాను.')).toBeInTheDocument();

      // View mode: Romanized Script preserves speaker labels while hiding original/translation boxes
      fireEvent.click(screen.getByRole('tab', { name: 'Romanized Script' }));
      expect(screen.getByText('Nenu bagunnanu.')).toBeInTheDocument();
      expect(screen.queryByText('నేను బాగున్నాను.')).not.toBeInTheDocument();
      expect(screen.getAllByText(/#1 Speaker 1/).length).toBeGreaterThanOrEqual(2);
      expect(screen.getAllByText(/#2 Speaker 2/).length).toBeGreaterThanOrEqual(2);

      // Bulk Romanize All Segments updates segments cleanly
      fireEvent.click(screen.getByRole('button', { name: /Romanize All Segments/i }));
      await waitFor(() =>
        expect(apiService.romanizeMultilingualConversation).toHaveBeenCalledWith(42, { force: true })
      );
      expect(await screen.findByText('Main theek hoon.')).toBeInTheDocument();

      // View mode: Original Script only
      fireEvent.click(screen.getByRole('tab', { name: 'Original Script' }));
      expect(screen.getByText('నేను బాగున్నాను.')).toBeInTheDocument();
      expect(screen.queryByText('Main theek hoon.')).not.toBeInTheDocument();

      // View mode: English Translation only
      fireEvent.click(screen.getByRole('tab', { name: 'English Translation' }));
      expect(screen.getByText('I am fine.')).toBeInTheDocument();
      expect(screen.queryByText('నేను బాగున్నాను.')).not.toBeInTheDocument();

      // View mode: Show All Three shows all three per speaker card
      fireEvent.click(screen.getByRole('tab', { name: 'Show All Three' }));
      expect(screen.getByText('నేను బాగున్నాను.')).toBeInTheDocument();
      expect(screen.getByText('Main theek hoon.')).toBeInTheDocument();
      expect(screen.getByText('I am fine.')).toBeInTheDocument();
    } finally {
      cleanup();
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });
});
