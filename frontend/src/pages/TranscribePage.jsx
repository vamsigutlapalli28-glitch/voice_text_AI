import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  FileAudio,
  Loader2,
  Sparkles,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import TranscriptionResultCard from '../components/TranscriptionResultCard.jsx';
import {
  buildSpeechLanguageOptions,
  isRomanLanguageChoice,
  stripRomanSuffix,
} from '../constants/languages.js';
import { useAuth } from '../context/AuthContext.jsx';
import { useSessionTranscripts } from '../hooks/useSessionTranscripts.js';
import {
  extractApiErrorMessage,
  fetchSupportedLanguages,
  transcribeAudioFile,
  transliterateText,
} from '../services/api.js';

const ALLOWED_EXTENSIONS = ['mp3', 'wav', 'm4a', 'flac', 'ogg'];
const MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024; // 25 MB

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

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function TranscribePage() {
  const fileInputRef = useRef(null);
  const { user } = useAuth();
  const { addTranscript } = useSessionTranscripts();

  const [selectedFile, setSelectedFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [isDragging, setIsDragging] = useState(false);

  const [languages, setLanguages] = useState(DEFAULT_LANGUAGES);
  const [language, setLanguage] = useState(user?.preferred_language || 'auto');
  const [model, setModel] = useState(user?.default_model || 'gpt-transcribe');
  const [prompt, setPrompt] = useState('');

  const [isProcessing, setIsProcessing] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [errorMessage, setErrorMessage] = useState('');
  const [result, setResult] = useState(null);

  useEffect(() => {
    let active = true;
    fetchSupportedLanguages()
      .then((data) => {
        if (active && data?.languages?.length) {
          setLanguages(data.languages);
        }
      })
      .catch(() => {
        // Retain fallback list if backend is temporarily unreachable
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedFile) {
      setPreviewUrl('');
      return undefined;
    }
    const url = URL.createObjectURL(selectedFile);
    setPreviewUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [selectedFile]);

  const validateAndSelectFile = (file) => {
    setErrorMessage('');
    setResult(null);
    if (!file) return;

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setSelectedFile(null);
      setErrorMessage(
        `Unsupported file format '.${ext || 'unknown'}'. Please upload MP3, WAV, M4A, FLAC, or OGG.`
      );
      return;
    }

    if (file.size === 0) {
      setSelectedFile(null);
      setErrorMessage('Selected audio file is empty (0 bytes).');
      return;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      setSelectedFile(null);
      setErrorMessage('Audio file exceeds the 25 MB upload limit.');
      return;
    }

    setSelectedFile(file);
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    const droppedFile = event.dataTransfer.files?.[0];
    validateAndSelectFile(droppedFile);
  };

  const handleClearFile = () => {
    setSelectedFile(null);
    setResult(null);
    setErrorMessage('');
    setUploadProgress(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const speechLanguageOptions = useMemo(
    () => buildSpeechLanguageOptions(languages),
    [languages]
  );

  const handleTranscribe = async (event) => {
    event.preventDefault();
    if (!selectedFile) {
      setErrorMessage('Please choose or drop an audio file first.');
      return;
    }

    setIsProcessing(true);
    setErrorMessage('');
    setResult(null);
    setUploadProgress(0);

    const romanSelected = isRomanLanguageChoice(language);
    const baseLanguage = stripRomanSuffix(language);

    try {
      let data = await transcribeAudioFile({
        file: selectedFile,
        language: baseLanguage,
        model,
        prompt,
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
          setErrorMessage(
            `Transcribed native text, but Romanization failed: ${extractApiErrorMessage(translitErr)}`
          );
        }
      }

      setResult(data);
      addTranscript(data);
    } catch (err) {
      setErrorMessage(extractApiErrorMessage(err));
    } finally {
      setIsProcessing(false);
    }
  };

  const promptDisabled = model === 'gpt-4o-transcribe-diarize';

  return (
    <DashboardLayout
      title="Audio-to-Text"
      subtitle="Upload MP3, WAV, M4A, FLAC, or OGG recordings for online multilingual AI transcription."
    >
      <div className="transcription-grid">
        {/* Left Column: Upload & Options */}
        <form className="card transcription-panel" onSubmit={handleTranscribe}>
          <div
            className={`dropzone ${isDragging ? 'dragging' : ''} ${selectedFile ? 'has-file' : ''}`}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            aria-label="Upload audio recording"
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp3,.wav,.m4a,.flac,.ogg,audio/*"
              className="visually-hidden"
              onChange={(e) => validateAndSelectFile(e.target.files?.[0])}
            />
            <div className="dropzone-icon" aria-hidden="true">
              <UploadCloud size={28} />
            </div>
            <h3>{selectedFile ? selectedFile.name : 'Drag & drop your audio file here'}</h3>
            <p>
              {selectedFile
                ? `${formatBytes(selectedFile.size)} • Ready for audio preview & online transcription`
                : 'Supports MP3, WAV, M4A, FLAC, and OGG up to 25 MB'}
            </p>
            <span className="btn btn-secondary btn-sm">
              {selectedFile ? 'Choose Another File' : 'Browse Audio File'}
            </span>
          </div>

          {/* Audio Preview */}
          {selectedFile && previewUrl && (
            <div className="audio-preview-box">
              <div className="audio-preview-header">
                <div className="audio-preview-file">
                  <FileAudio size={18} className="accent-icon" />
                  <span>{selectedFile.name}</span>
                </div>
                <button
                  type="button"
                  className="btn-icon-danger"
                  onClick={handleClearFile}
                  aria-label="Remove selected audio file"
                >
                  <Trash2 size={16} />
                </button>
              </div>
              <audio controls src={previewUrl} className="audio-player" />
            </div>
          )}

          {/* Language & Model Controls */}
          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="language-select">Spoken Language</label>
              <select
                id="language-select"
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
              <label htmlFor="model-select">Online AI Model</label>
              <select
                id="model-select"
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

          <div className="form-field">
            <label htmlFor="prompt-input">
              Optional Context Prompt {promptDisabled ? '(Not supported by diarize model)' : ''}
            </label>
            <input
              id="prompt-input"
              type="text"
              value={prompt}
              disabled={promptDisabled}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g., Technical product sync mentioning FastAPI and PostgreSQL"
              className="form-control"
              maxLength={400}
            />
          </div>

          {/* Progress Indicator */}
          {isProcessing && (
            <div className="progress-panel" role="status" aria-live="polite">
              <div className="progress-labels">
                <span>
                  {uploadProgress < 100
                    ? `Uploading audio (${uploadProgress}%)...`
                    : 'Transcribing with online OpenAI Audio API...'}
                </span>
                <span>{uploadProgress}%</span>
              </div>
              <progress className="upload-progress" value={uploadProgress} max={100} />
            </div>
          )}

          {/* Error Banner */}
          {errorMessage && (
            <div className="alert-error" role="alert">
              <AlertCircle size={18} />
              <span>{errorMessage}</span>
            </div>
          )}

          <button
            type="submit"
            className="btn btn-primary btn-full"
            disabled={isProcessing || !selectedFile}
          >
            {isProcessing ? (
              <>
                <Loader2 size={18} className="spin" />
                Transcribing Online...
              </>
            ) : (
              <>
                <Sparkles size={18} />
                Transcribe Audio Online
              </>
            )}
          </button>
        </form>

        {/* Right Column: Real Transcription Output */}
        <TranscriptionResultCard
          result={result}
          emptyTitle="Ready for online speech recognition"
          emptyDescription="Select an audio recording and click Transcribe Audio Online. Actual transcription text, detected language metadata, and segments from the OpenAI API will appear here."
        />
      </div>
    </DashboardLayout>
  );
}
