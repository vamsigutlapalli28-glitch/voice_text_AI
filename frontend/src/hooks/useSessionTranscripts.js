import { useCallback, useEffect, useMemo, useState } from 'react';

const STORAGE_KEY = 'voicetext_session_transcripts_v1';

function readStoredTranscripts() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function useSessionTranscripts() {
  const [transcripts, setTranscripts] = useState(readStoredTranscripts);

  useEffect(() => {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(transcripts));
    } catch {
      // Ignore storage quota errors cleanly
    }
  }, [transcripts]);

  const addTranscript = useCallback((record) => {
    if (!record || !record.transcript_text) return;
    const entry = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      ...record,
    };
    setTranscripts((prev) => [entry, ...prev]);
  }, []);

  const clearTranscripts = useCallback(() => {
    setTranscripts([]);
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage removal errors
    }
  }, []);

  const stats = useMemo(() => {
    const totalTranscriptions = transcripts.length;
    const totalAudioSeconds = transcripts.reduce(
      (sum, item) => sum + (Number(item.audio_duration_seconds) || 0),
      0
    );

    const languageCounts = {};
    for (const item of transcripts) {
      const label = item.detected_language_name || item.detected_language || 'Unknown';
      languageCounts[label] = (languageCounts[label] || 0) + 1;
    }

    const languageStats = Object.entries(languageCounts)
      .map(([language, count]) => ({
        language,
        count,
        percent: totalTranscriptions ? Math.round((count / totalTranscriptions) * 100) : 0,
      }))
      .sort((a, b) => b.count - a.count);

    return {
      totalTranscriptions,
      totalAudioSeconds: Math.round(totalAudioSeconds * 10) / 10,
      languageStats,
    };
  }, [transcripts]);

  return {
    transcripts,
    stats,
    addTranscript,
    clearTranscripts,
  };
}
