import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  Clock,
  FileAudio,
  FileText,
  Globe,
  Loader2,
  Mic,
  UploadCloud,
  Users,
} from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import { extractApiErrorMessage, fetchDashboardStats } from '../services/api.js';

function formatDuration(seconds) {
  const total = Math.round(Number(seconds) || 0);
  if (total < 60) {
    return `${total}s`;
  }
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}m ${secs}s`;
}

export default function DashboardPage() {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchDashboardStats()
      .then((data) => {
        if (active) {
          setStats(data);
          setError('');
        }
      })
      .catch((err) => {
        if (active) {
          setError(extractApiErrorMessage(err));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const totalTranscriptions = stats?.total_transcriptions ?? 0;
  const totalAudioSeconds = stats?.total_audio_seconds ?? 0;
  const averageAudioSeconds = stats?.average_audio_seconds ?? 0;
  const longestAudioSeconds = stats?.longest_audio_seconds ?? 0;
  const languageCount = stats?.language_count ?? 0;
  const recent = stats?.recent_transcriptions ?? [];
  const languageStats = stats?.language_stats ?? [];
  const modelUsage = stats?.model_usage ?? [];
  const dailyActivity = stats?.daily_activity ?? [];

  return (
    <DashboardLayout
      title="User Dashboard"
      subtitle="Monitor your PostgreSQL-persisted transcription activity, audio duration, and language stats."
      actions={
        <>
          <Link to="/assistant" className="btn btn-primary btn-sm">
            <Users size={16} />
            Voice Assistant
          </Link>
          <Link to="/transcribe" className="btn btn-secondary btn-sm">
            <UploadCloud size={16} />
            Quick Upload
          </Link>
          <Link to="/live" className="btn btn-secondary btn-sm">
            <Mic size={16} />
            Live Transcription
          </Link>
        </>
      }
    >
      {error && (
        <div className="alert-error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* Top KPI Cards */}
      <section className="kpi-grid" aria-label="Dashboard statistics">
        <article className="card kpi-card">
          <div className="kpi-icon kpi-icon-violet" aria-hidden="true">
            <FileText size={20} />
          </div>
          <div>
            <span className="kpi-label">Total Transcriptions</span>
            <p className="kpi-value">{loading ? '—' : totalTranscriptions}</p>
            <span className="kpi-hint">{stats?.total_words ?? 0} total words</span>
          </div>
        </article>

        <article className="card kpi-card">
          <div className="kpi-icon kpi-icon-blue" aria-hidden="true">
            <Clock size={20} />
          </div>
          <div>
            <span className="kpi-label">Total Audio Processed</span>
            <p className="kpi-value">{loading ? '—' : formatDuration(totalAudioSeconds)}</p>
            <span className="kpi-hint">
              Avg: {formatDuration(averageAudioSeconds)} &bull; Max: {formatDuration(longestAudioSeconds)}
            </span>
          </div>
        </article>

        <article className="card kpi-card">
          <div className="kpi-icon kpi-icon-emerald" aria-hidden="true">
            <Globe size={20} />
          </div>
          <div>
            <span className="kpi-label">Languages Detected</span>
            <p className="kpi-value">{loading ? '—' : languageCount}</p>
            <span className="kpi-hint">Multilingual online AI</span>
          </div>
        </article>
      </section>

      {/* Main Dashboard Two-Column Panels */}
      <div className="dashboard-panels">
        <section className="card panel-card" aria-label="Recent transcription activity">
          <div className="panel-header">
            <div className="panel-title-group">
              <Activity size={18} className="accent-icon" />
              <h2>Recent Transcription Activity</h2>
            </div>
            <Link to="/history" className="btn btn-secondary btn-sm">
              View All History
            </Link>
          </div>

          {loading ? (
            <div className="empty-state">
              <Loader2 size={26} className="spin accent-icon" />
              <p>Loading your dashboard...</p>
            </div>
          ) : recent.length === 0 ? (
            <div className="empty-state">
              <FileAudio size={34} className="empty-state-icon" />
              <h3>No transcriptions saved yet</h3>
              <p>
                Upload an MP3, WAV, M4A, FLAC, or OGG recording or record via microphone to save
                your first online AI transcript.
              </p>
              <Link to="/transcribe" className="btn btn-primary btn-sm">
                <UploadCloud size={16} />
                Upload Audio File
              </Link>
            </div>
          ) : (
            <div className="activity-list">
              {recent.map((item) => (
                <article key={item.id} className="activity-item">
                  <div className="activity-item-top">
                    <span className="activity-filename">{item.filename}</span>
                    <span className="activity-badge">
                      {item.detected_language_name || item.detected_language || 'Auto'}
                    </span>
                  </div>
                  <p className="activity-snippet">{item.transcript_preview}</p>
                  <div className="activity-meta">
                    <span>Model: {item.selected_model}</span>
                    <span>
                      Duration:{' '}
                      {item.audio_duration != null
                        ? formatDuration(item.audio_duration)
                        : 'N/A'}
                    </span>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

        <section className="card panel-card" aria-label="Language statistics">
          <div className="panel-header">
            <div className="panel-title-group">
              <Globe size={18} className="accent-icon" />
              <h2>Language Statistics</h2>
            </div>
          </div>

          {languageStats.length === 0 ? (
            <div className="empty-state empty-state-compact">
              <p>
                Language breakdown appears here once you transcribe audio files. VoiceText AI
                supports English, Telugu, Hindi, Tamil, Kannada, Malayalam, Bengali, Marathi, and
                more.
              </p>
            </div>
          ) : (
            <div className="language-stats-list">
              {languageStats.map((entry) => (
                <div key={entry.language_code} className="language-stat-row">
                  <div className="language-stat-labels">
                    <span>{entry.language_name}</span>
                    <span>
                      {entry.count} ({entry.percent}%)
                    </span>
                  </div>
                  <progress
                    className="language-stat-progress"
                    value={entry.percent}
                    max={100}
                  />
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Audio Duration Analytics & Model Usage Statistics */}
      {(modelUsage.length > 0 || dailyActivity.length > 0) && (
        <div className="dashboard-panels">
          <section className="card panel-card" aria-label="Model usage statistics">
            <div className="panel-header">
              <div className="panel-title-group">
                <Activity size={18} className="accent-icon" />
                <h2>Model Usage Statistics</h2>
              </div>
            </div>
            <div className="analytics-list">
              {modelUsage.map((item) => (
                <div key={item.model} className="analytics-row">
                  <span>
                    <code>{item.model}</code>
                  </span>
                  <span>
                    {item.count} runs &bull; {formatDuration(item.total_audio_seconds)}
                  </span>
                </div>
              ))}
            </div>
          </section>

          <section className="card panel-card" aria-label="Daily audio duration analytics">
            <div className="panel-header">
              <div className="panel-title-group">
                <Clock size={18} className="accent-icon" />
                <h2>Daily Audio Duration Analytics</h2>
              </div>
            </div>
            <div className="analytics-list">
              {dailyActivity.map((day) => (
                <div key={day.date} className="analytics-row">
                  <span>{day.date}</span>
                  <span>
                    {day.transcriptions} transcripts &bull; {formatDuration(day.audio_seconds)}
                  </span>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}
    </DashboardLayout>
  );
}
