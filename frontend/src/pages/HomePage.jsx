import { Suspense, lazy, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  AudioLines,
  CheckCircle2,
  ChevronDown,
  Cloud,
  Download,
  FileAudio,
  FileText,
  Globe,
  History,
  Languages,
  Lock,
  Mic,
  Search,
  ShieldCheck,
  Sparkles,
  Users,
  Zap,
} from 'lucide-react';
import Navbar from '../components/Navbar.jsx';
import Footer from '../components/Footer.jsx';
import Tilt3DCard from '../components/3d/Tilt3DCard.jsx';
import { fetchHealth, fetchSupportedLanguages } from '../services/api.js';

const Scene3DBackground = lazy(() => import('../components/3d/Scene3DBackground.jsx'));
const HeroSoundWave3D = lazy(() => import('../components/3d/HeroSoundWave3D.jsx'));

const DEMO_SCENARIOS = [
  {
    id: 'en',
    label: 'English — Product Sync',
    badge: 'Illustrative Example • en',
    format: 'MP3 • 01:42',
    model: 'gemini-3.5-transcribe',
    detectedLanguage: 'English (en)',
    text: 'Good morning everyone. Today we are rolling out the updated VoiceText AI audio pipeline with automatic language detection and instant TXT, PDF, and DOCX exports.',
    tags: ['Auto-Detected: English', 'Online Cloud API', 'Temp Audio Deleted'],
  },
  {
    id: 'te',
    label: 'Telugu — Voice Note',
    badge: 'Illustrative Example • te',
    format: 'WAV • 00:54',
    model: 'gemini-3.5-transcribe',
    detectedLanguage: 'Telugu (te)',
    text: 'నమస్కారం, ఈ రోజు సమావేశం ముఖ్యమైన అంశాలను తెలుగులో స్పష్టంగా నమోదు చేస్తున్నాము. వాయిస్ టెక్స్ట్ ఏఐ ద్వారా సులభంగా టెక్స్ట్‌గా మార్చవచ్చు.',
    tags: ['Language: Telugu (తెలుగు)', 'Unicode Script', 'Translation Ready'],
  },
  {
    id: 'hi',
    label: 'Hindi — Lecture Clip',
    badge: 'Illustrative Example • hi',
    format: 'M4A • 02:18',
    model: 'gemini-3.5-transcribe',
    detectedLanguage: 'Hindi (hi)',
    text: 'नमस्ते, आज के सत्र में हम ऑनलाइन एआई स्पीच-टू-टेक्स्ट तकनीक के उपयोग और बहुभाषी अनुवाद की प्रक्रिया को समझेंगे।',
    tags: ['Language: Hindi (हिन्दी)', 'Devanagari Script', 'Summary Ready'],
  },
];

const FEATURE_ITEMS = [
  {
    icon: FileAudio,
    title: 'Multi-Format Audio Upload',
    description:
      'Drag and drop MP3, WAV, M4A, FLAC, and OGG files with built-in size validation and browser audio preview.',
  },
  {
    icon: Mic,
    title: 'Browser Microphone Recording',
    description:
      'Record directly using the MediaRecorder API with pause, resume, live timer, waveform visualizer, and batch cloud transcription.',
  },
  {
    icon: Globe,
    title: 'Automatic Language Detection',
    description:
      'Let the online AI engine detect the spoken language automatically or select a target ISO-639-1 language upfront.',
  },
  {
    icon: Languages,
    title: 'Dedicated AI Translation',
    description:
      'Keep original transcription and cross-language translation cleanly separated for higher fidelity and control.',
  },
  {
    icon: Users,
    title: 'Speaker Diarization & Timestamps',
    description:
      'Use compatible diarization and verbose models when you need speaker labels and time-aligned transcript segments.',
  },
  {
    icon: Download,
    title: 'TXT, PDF & DOCX Exports',
    description:
      'Copy transcripts in one click or export polished documents alongside summaries, keywords, and duration insights.',
  },
  {
    icon: History,
    title: 'Searchable Transcript History',
    description:
      'Filter past transcripts by language or date, search inside transcript text, and manage your saved library securely.',
  },
  {
    icon: ShieldCheck,
    title: 'Zero-Retention Temp Storage',
    description:
      'Uploaded audio is staged temporarily for processing and automatically removed immediately after transcription completes.',
  },
];

const FALLBACK_LANGUAGES = [
  { code: 'en', name: 'English', native_name: 'English', region: 'Global' },
  { code: 'te', name: 'Telugu', native_name: 'తెలుగు', region: 'India' },
  { code: 'hi', name: 'Hindi', native_name: 'हिन्दी', region: 'India' },
  { code: 'ta', name: 'Tamil', native_name: 'தமிழ்', region: 'India' },
  { code: 'kn', name: 'Kannada', native_name: 'ಕನ್ನಡ', region: 'India' },
  { code: 'ml', name: 'Malayalam', native_name: 'മലയാളം', region: 'India' },
  { code: 'bn', name: 'Bengali', native_name: 'বাংলা', region: 'India / Bangladesh' },
  { code: 'mr', name: 'Marathi', native_name: 'मराठी', region: 'India' },
  { code: 'gu', name: 'Gujarati', native_name: 'ગુજરાતી', region: 'India' },
  { code: 'es', name: 'Spanish', native_name: 'Español', region: 'Global' },
  { code: 'fr', name: 'French', native_name: 'Français', region: 'Global' },
  { code: 'de', name: 'German', native_name: 'Deutsch', region: 'Europe' },
];

const WORKFLOW_STEPS = [
  {
    step: '01',
    title: 'Upload or Record Audio',
    description:
      'Drop an MP3, WAV, M4A, FLAC, or OGG file, or capture speech directly from your microphone.',
  },
  {
    step: '02',
    title: 'Choose or Auto-Detect Language',
    description:
      'Pick English, Telugu, Hindi, Tamil, and more, or enable automatic language detection.',
  },
  {
    step: '03',
    title: 'Online AI Transcription',
    description:
      'Our FastAPI backend validates the audio, calls the online Google Gemini API, and removes the temporary file.',
  },
  {
    step: '04',
    title: 'Translate, Analyze & Export',
    description:
      'Review detected language metadata, translate if needed, extract keywords, and export TXT, PDF, or DOCX.',
  },
];

const WHY_PILLARS = [
  {
    icon: Cloud,
    title: '100% Online AI Infrastructure',
    description:
      'No heavy local models, GPU drivers, or offline fallbacks. Every request runs through enterprise cloud speech APIs.',
  },
  {
    icon: Lock,
    title: 'Strict Backend Key Isolation',
    description:
      'API credentials remain exclusively inside backend environment variables—never exposed to browser code or network payloads.',
  },
  {
    icon: Zap,
    title: 'Model-Aware Accuracy',
    description:
      'Uses Google Gemini multimodal audio, speaker diarization, and transcription capabilities cleanly through backend orchestration.',
  },
  {
    icon: FileText,
    title: 'Built for Real Productivity',
    description:
      'From authenticated user dashboards and searchable history to structured document exports, everything is designed as a scalable SaaS.',
  },
];

const FAQ_ITEMS = [
  {
    question: 'Does VoiceText AI work offline or download local Whisper models?',
    answer:
      'No. VoiceText AI is strictly an online-only cloud SaaS application. All transcription and translation requests are processed securely by our Python FastAPI backend using official online AI APIs.',
  },
  {
    question: 'Which audio formats are supported for upload and microphone recording?',
    answer:
      'Audio uploads support MP3, WAV, M4A, FLAC, and OGG up to the configured size limit. Live microphone recording uses your browser’s MediaRecorder API (such as WebM or OGG) and sends the recorded clip to the online backend.',
  },
  {
    question: 'How accurate is multilingual recognition for Telugu, Hindi, and regional languages?',
    answer:
      'VoiceText AI supports English, Telugu, Hindi, Tamil, Kannada, Malayalam, Bengali, Marathi, and additional global languages. Recognition quality varies with audio clarity, background noise, accent, and speaking pace; selecting the spoken language explicitly often improves results.',
  },
  {
    question: 'Is live microphone transcription true real-time streaming?',
    answer:
      'Currently, microphone capture records your speech in the browser with pause/resume controls and waveform visualization, then submits the audio for online batch transcription. The architecture is cleanly designed to support real-time streaming in a future phase.',
  },
  {
    question: 'Are my uploaded audio recordings stored permanently?',
    answer:
      'No. Uploaded audio is staged temporarily under a randomized filename for validation and online AI processing, and immediately deleted once transcription completes or if an error occurs.',
  },
];

export default function HomePage() {
  const [activeDemoId, setActiveDemoId] = useState('en');
  const [languages, setLanguages] = useState(FALLBACK_LANGUAGES);
  const [languageDisclaimer, setLanguageDisclaimer] = useState(
    'Recognition quality depends on audio clarity, microphone quality, speaking speed, and model coverage for each language.'
  );
  const [openFaqIndex, setOpenFaqIndex] = useState(0);
  const [apiStatus, setApiStatus] = useState(null);

  useEffect(() => {
    let active = true;

    fetchSupportedLanguages()
      .then((data) => {
        if (active && data?.languages?.length) {
          setLanguages(data.languages);
          if (data.disclaimer) {
            setLanguageDisclaimer(data.disclaimer);
          }
        }
      })
      .catch(() => {
        // Keep curated fallback list if backend is offline during static preview
      });

    fetchHealth()
      .then((data) => {
        if (active && data?.status === 'healthy') {
          setApiStatus(data);
        }
      })
      .catch(() => {
        if (active) {
          setApiStatus(null);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const activeDemo = DEMO_SCENARIOS.find((item) => item.id === activeDemoId) || DEMO_SCENARIOS[0];

  return (
    <div className="app-shell">
      <Suspense fallback={null}>
        <Scene3DBackground />
      </Suspense>

      {/* 1. Navigation Bar */}
      <Navbar />

      <main>
        {/* 2. Hero Section */}
        <section className="hero-section">
          <div className="container hero-grid">
            <div className="hero-content">
              <div className="hero-badge">
                <Sparkles size={14} />
                <span>Next-Gen 3D Multilingual Speech Intelligence</span>
              </div>

              <h1 className="hero-title">
                Your Voice. Every Language.{' '}
                <span className="hero-title-accent">One Intelligence.</span>
              </h1>

              <p className="hero-subtitle">
                Turn your voice into text with AI — accurate, intelligent, and multilingual
                speech-to-text technology with speaker separation, Romanized scripts, and instant
                exports.
              </p>

              <div className="hero-actions">
                <Link to="/dashboard" className="btn btn-primary btn-lg">
                  <Mic size={18} />
                  Get Started
                  <ArrowRight size={16} />
                </Link>
                <a href="#features" className="btn btn-secondary btn-lg">
                  Explore Features
                </a>
              </div>

              <div className="hero-metrics">
                <div className="hero-metric-item">
                  <CheckCircle2 size={16} />
                  <span>MP3, WAV, M4A, FLAC, OGG</span>
                </div>
                <div className="hero-metric-item">
                  <CheckCircle2 size={16} />
                  <span>{languages.length}+ Supported Languages</span>
                </div>
                <div className="hero-metric-item">
                  <CheckCircle2 size={16} />
                  <span>
                    {apiStatus
                      ? `Backend Connected (${apiStatus.default_model})`
                      : 'Online Cloud AI Architecture'}
                  </span>
                </div>
              </div>
            </div>

            <Suspense
              fallback={
                <div className="hero-visual card" aria-label="VoiceText AI interface preview">
                  <div className="hero-visual-header">
                    <div className="hero-visual-dots" aria-hidden="true">
                      <span />
                      <span />
                      <span />
                    </div>
                    <span className="hero-visual-label">VoiceText AI 3D Engine</span>
                    <span className="status-pill status-pill-online">Online Engine</span>
                  </div>
                  <div className="waveform-bars" aria-hidden="true">
                    {Array.from({ length: 16 }).map((_, idx) => (
                      <span key={idx} className="waveform-bar" />
                    ))}
                  </div>
                </div>
              }
            >
              <HeroSoundWave3D
                modelLabel={apiStatus?.default_model || 'gemini-3.5-transcribe'}
                apiConnected={Boolean(apiStatus)}
              />
            </Suspense>
          </div>
        </section>

        {/* 3. Product Introduction */}
        <section id="intro" className="section section-alt">
          <div className="container">
            <div className="intro-layout">
              <div className="intro-lead">
                <span className="section-eyebrow">Meet VoiceText AI</span>
                <h2 className="section-title">
                  Built for clarity, speed, and global multilingual teams.
                </h2>
                <p className="section-description">
                  VoiceText AI combines a responsive React workspace with a secure Python FastAPI
                  backend powered by Google Gemini&apos;s online multimodal audio models. Capture microphone speech
                  or upload audio recordings without installing local models or worrying about device
                  hardware limits.
                </p>
              </div>

              <div className="intro-cards">
                <Tilt3DCard as="article" className="intro-mini-card" intensity={5}>
                  <AudioLines size={22} className="accent-icon" />
                  <h3>Zero Local Overhead</h3>
                  <p>
                    100% cloud-processed transcription keeps your browser light and responsive on
                    laptops, tablets, and mobile devices.
                  </p>
                </Tilt3DCard>
                <Tilt3DCard as="article" className="intro-mini-card" intensity={5}>
                  <Search size={22} className="accent-icon" />
                  <h3>Actionable Transcripts</h3>
                  <p>
                    Go beyond raw text with language detection, optional translation, summaries,
                    keyword extraction, and document exports.
                  </p>
                </Tilt3DCard>
              </div>
            </div>
          </div>
        </section>

        {/* 4. Speech-to-Text Demonstration */}
        <section id="demo" className="section">
          <div className="container">
            <div className="section-header-center">
              <span className="section-eyebrow">Speech-to-Text Demonstration</span>
              <h2 className="section-title">Explore Multilingual Output Workflows</h2>
              <p className="section-description">
                Switch between sample language formats below to preview how VoiceText AI structures
                detected language metadata and transcripts. Upload real audio in the workspace to
                transcribe live.
              </p>
            </div>

            <div className="demo-container card">
              <div className="demo-tabs" role="tablist" aria-label="Sample language scenarios">
                {DEMO_SCENARIOS.map((scenario) => (
                  <button
                    key={scenario.id}
                    type="button"
                    role="tab"
                    aria-selected={activeDemoId === scenario.id}
                    className={`demo-tab ${activeDemoId === scenario.id ? 'active' : ''}`}
                    onClick={() => setActiveDemoId(scenario.id)}
                  >
                    {scenario.label}
                  </button>
                ))}
              </div>

              <div className="demo-body">
                <div className="demo-meta-row">
                  <span className="demo-badge">{activeDemo.badge}</span>
                  <span className="demo-info">
                    {activeDemo.format} &bull; Model: <code>{activeDemo.model}</code>
                  </span>
                </div>

                <blockquote className="demo-transcript-box">{activeDemo.text}</blockquote>

                <div className="demo-footer">
                  <div className="demo-tags">
                    {activeDemo.tags.map((tag) => (
                      <span key={tag} className="demo-tag">
                        {tag}
                      </span>
                    ))}
                  </div>
                  <Link to="/transcribe" className="btn btn-primary btn-sm">
                    Try With Your Audio
                    <ArrowRight size={15} />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 5. Main Features */}
        <section id="features" className="section section-alt">
          <div className="container">
            <div className="section-header-center">
              <span className="section-eyebrow">Main Features</span>
              <h2 className="section-title">Everything You Need to Turn Speech Into Work</h2>
              <p className="section-description">
                Designed as a complete SaaS productivity platform with secure API orchestration and
                clean workflows.
              </p>
            </div>

            <div className="features-grid">
              {FEATURE_ITEMS.map((feature) => {
                const Icon = feature.icon;
                return (
                  <Tilt3DCard
                    as="article"
                    key={feature.title}
                    className="feature-card"
                    intensity={6}
                  >
                    <div className="feature-icon-box" aria-hidden="true">
                      <Icon size={22} />
                    </div>
                    <h3 className="feature-card-title">{feature.title}</h3>
                    <p className="feature-card-text">{feature.description}</p>
                  </Tilt3DCard>
                );
              })}
            </div>
          </div>
        </section>

        {/* 6. Supported Languages */}
        <section id="languages" className="section">
          <div className="container">
            <div className="section-header-center">
              <span className="section-eyebrow">Supported Languages</span>
              <h2 className="section-title">Multilingual Recognition Across Global &amp; Indian Scripts</h2>
              <p className="section-description">
                Automatic language detection and explicit ISO-639-1 selection across{' '}
                {languages.length}+ supported languages.
              </p>
            </div>

            <div className="languages-grid">
              {languages.slice(0, 12).map((lang) => (
                <Tilt3DCard key={lang.code} className="language-card" intensity={5}>
                  <div className="language-card-top">
                    <span className="language-name">{lang.name}</span>
                    <span className="language-code">{lang.code.toUpperCase()}</span>
                  </div>
                  <p className="language-native">{lang.native_name}</p>
                  <span className="language-region">{lang.region}</span>
                </Tilt3DCard>
              ))}
            </div>

            <p className="languages-disclaimer">{languageDisclaimer}</p>
          </div>
        </section>

        {/* 7. How It Works */}
        <section id="how-it-works" className="section section-alt">
          <div className="container">
            <div className="section-header-center">
              <span className="section-eyebrow">How It Works</span>
              <h2 className="section-title">From Spoken Audio to Clean Text in Four Steps</h2>
            </div>

            <div className="steps-grid">
              {WORKFLOW_STEPS.map((item) => (
                <Tilt3DCard as="article" key={item.step} className="step-card" intensity={5}>
                  <span className="step-number">{item.step}</span>
                  <h3 className="step-title">{item.title}</h3>
                  <p className="step-description">{item.description}</p>
                </Tilt3DCard>
              ))}
            </div>
          </div>
        </section>

        {/* 8. Why VoiceText AI */}
        <section id="why-voicetext" className="section">
          <div className="container">
            <div className="section-header-center">
              <span className="section-eyebrow">Why VoiceText AI</span>
              <h2 className="section-title">Architected for Security, Accuracy &amp; Scale</h2>
              <p className="section-description">
                Every layer is built with production engineering standards—never shortcuts or
                exposed browser keys.
              </p>
            </div>

            <div className="why-grid">
              {WHY_PILLARS.map((pillar) => {
                const Icon = pillar.icon;
                return (
                  <Tilt3DCard as="article" key={pillar.title} className="why-card" intensity={5}>
                    <div className="why-icon-wrap" aria-hidden="true">
                      <Icon size={22} />
                    </div>
                    <div>
                      <h3 className="why-card-title">{pillar.title}</h3>
                      <p className="why-card-text">{pillar.description}</p>
                    </div>
                  </Tilt3DCard>
                );
              })}
            </div>
          </div>
        </section>

        {/* 9. Frequently Asked Questions */}
        <section id="faq" className="section section-alt">
          <div className="container faq-container">
            <div className="section-header-center">
              <span className="section-eyebrow">FAQ</span>
              <h2 className="section-title">Frequently Asked Questions</h2>
            </div>

            <div className="faq-list">
              {FAQ_ITEMS.map((item, idx) => {
                const isOpen = openFaqIndex === idx;
                return (
                  <div key={item.question} className={`card faq-item ${isOpen ? 'open' : ''}`}>
                    <button
                      type="button"
                      className="faq-question"
                      aria-expanded={isOpen}
                      onClick={() => setOpenFaqIndex(isOpen ? -1 : idx)}
                    >
                      <span>{item.question}</span>
                      <ChevronDown size={18} className="faq-chevron" />
                    </button>
                    {isOpen && <p className="faq-answer">{item.answer}</p>}
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </main>

      {/* 10. Footer */}
      <Footer />
    </div>
  );
}
