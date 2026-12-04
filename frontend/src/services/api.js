import axios from 'axios';

export function resolveApiBaseUrl() {
  const configured = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '');
  if (configured) {
    return configured;
  }
  if (typeof window !== 'undefined') {
    const hostname = (window.location?.hostname || '').toLowerCase();
    if (hostname && hostname !== 'localhost' && hostname !== '127.0.0.1') {
      return 'https://voice-text-ai-dh6i.onrender.com';
    }
  }
  return 'http://localhost:8000';
}

const API_BASE_URL = resolveApiBaseUrl();
const TOKEN_STORAGE_KEY = 'voicetext_access_token';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function setStoredToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota errors
  }
}

apiClient.interceptors.request.use((config) => {
  const token = getStoredToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const reqUrl = String(error?.config?.url || '');
    if (
      status === 401 &&
      !reqUrl.includes('/api/auth/login') &&
      !reqUrl.includes('/api/auth/register') &&
      typeof window !== 'undefined'
    ) {
      window.dispatchEvent(new CustomEvent('voicetext:unauthorized'));
    }
    return Promise.reject(error);
  }
);

export async function fetchHealth() {
  const response = await apiClient.get('/api/health');
  return response.data;
}

export async function fetchSupportedLanguages(search = '') {
  const params = search ? { search } : undefined;
  const response = await apiClient.get('/api/languages', { params });
  return response.data;
}

const AUTH_TIMEOUT_MS = 45000;

export async function registerAccount({ name, email, password }) {
  const response = await apiClient.post(
    '/api/auth/register',
    { name: name.trim(), email: email.trim(), password },
    { timeout: AUTH_TIMEOUT_MS }
  );
  return response.data;
}

export async function loginAccount({ email, password }) {
  const response = await apiClient.post(
    '/api/auth/login',
    { email: email.trim(), password },
    { timeout: AUTH_TIMEOUT_MS }
  );
  return response.data;
}

export async function logoutAccount() {
  const response = await apiClient.post('/api/auth/logout', undefined, {
    timeout: AUTH_TIMEOUT_MS,
  });
  return response.data;
}

export async function fetchCurrentUser() {
  const response = await apiClient.get('/api/auth/me', { timeout: AUTH_TIMEOUT_MS });
  return response.data;
}

export async function updateUserSettings(payload) {
  const response = await apiClient.patch('/api/auth/me', payload, { timeout: AUTH_TIMEOUT_MS });
  return response.data;
}

export async function fetchDashboardStats() {
  const response = await apiClient.get('/api/dashboard/stats');
  return response.data;
}

export async function fetchTranscriptions({
  search = '',
  language = '',
  dateFrom = '',
  dateTo = '',
  limit = 20,
  offset = 0,
} = {}) {
  const params = { limit, offset };
  if (search.trim()) params.search = search.trim();
  if (language && language !== 'all') params.language = language;
  if (dateFrom) params.date_from = dateFrom;
  if (dateTo) params.date_to = dateTo;
  const response = await apiClient.get('/api/transcriptions', { params });
  return response.data;
}

export async function fetchTranscriptionDetail(id) {
  const response = await apiClient.get(`/api/transcriptions/${id}`);
  return response.data;
}

export async function deleteTranscription(id) {
  const response = await apiClient.delete(`/api/transcriptions/${id}`);
  return response.data;
}

export async function translateTranscript({
  text,
  sourceLanguage = 'auto',
  targetLanguage,
  transcriptionId = null,
}) {
  const payload = {
    text,
    source_language: sourceLanguage || 'auto',
    target_language: targetLanguage,
  };
  if (transcriptionId) {
    payload.transcription_id = transcriptionId;
  }
  const response = await apiClient.post('/api/translate', payload);
  return response.data;
}

export async function transliterateText({ text, language, transcriptionId = null }) {
  const payload = { text, language };
  if (transcriptionId) {
    payload.transcription_id = transcriptionId;
  }
  const response = await apiClient.post('/api/transliterate', payload);
  return response.data;
}

export async function analyzeTranscript({
  text,
  transcriptionId = null,
  includePunctuation = true,
  includeSummary = true,
  includeKeywords = true,
}) {
  const payload = {
    text,
    include_punctuation: includePunctuation,
    include_summary: includeSummary,
    include_keywords: includeKeywords,
  };
  if (transcriptionId) {
    payload.transcription_id = transcriptionId;
  }
  const response = await apiClient.post('/api/analyze', payload);
  return response.data;
}

function triggerBlobDownload(blobData, filename) {
  const url = URL.createObjectURL(blobData);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

export async function exportTranscriptDocument(payload) {
  const response = await apiClient.post('/api/export', payload, {
    responseType: 'blob',
  });
  const stem = (payload.filename || 'transcript').replace(/\.[^/.]+$/, '');
  triggerBlobDownload(response.data, `${stem}-transcript.${payload.format}`);
}

export async function exportSavedTranscription(id, format, filename = 'transcript') {
  const response = await apiClient.get(`/api/transcriptions/${id}/export`, {
    params: { format },
    responseType: 'blob',
  });
  const stem = (filename || 'transcript').replace(/\.[^/.]+$/, '');
  triggerBlobDownload(response.data, `${stem}-transcript.${format}`);
}

async function postAudioTranscription(
  endpoint,
  { file, filename, language = 'auto', model = 'gemini-3.5-transcribe', prompt = '', onUploadProgress }
) {
  const formData = new FormData();
  if (filename) {
    formData.append('file', file, filename);
  } else {
    formData.append('file', file);
  }
  formData.append('language', language && language !== 'auto' ? language : 'auto');
  if (model) {
    formData.append('model', model);
  }
  if (prompt && prompt.trim()) {
    formData.append('prompt', prompt.trim());
  }

  const response = await apiClient.post(endpoint, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (progressEvent) => {
      if (onUploadProgress && progressEvent.total) {
        const percent = Math.round((progressEvent.loaded * 100) / progressEvent.total);
        onUploadProgress(percent);
      }
    },
  });
  return response.data;
}

export async function transcribeAudioFile(options) {
  return postAudioTranscription('/api/transcribe', options);
}

export async function transcribeLiveAudio(options) {
  return postAudioTranscription('/api/transcribe/live', options);
}

// =========================================================================
// Multilingual Voice Assistant & Multi-Speaker Conversations API
// =========================================================================

export async function createMultilingualConversation({
  file,
  filename,
  title = '',
  targetLanguage = 'en',
  languageMode = 'auto',
  autoTranslate = true,
  durationSeconds = null,
  model = '',
  idempotencyKey = '',
  onUploadProgress,
}) {
  const formData = new FormData();
  if (filename) {
    formData.append('file', file, filename);
  } else {
    formData.append('file', file);
  }
  if (title && title.trim()) {
    formData.append('title', title.trim());
  }
  formData.append('target_language', targetLanguage || 'en');
  formData.append('language_mode', languageMode || 'auto');
  formData.append('auto_translate', String(Boolean(autoTranslate)));
  if (durationSeconds != null && Number.isFinite(Number(durationSeconds)) && Number(durationSeconds) >= 0) {
    formData.append('duration_seconds', String(Number(durationSeconds)));
  }
  if (model && model.trim()) {
    formData.append('model', model.trim());
  }
  if (idempotencyKey) {
    formData.append('idempotency_key', idempotencyKey);
  }

  const headers = { 'Content-Type': 'multipart/form-data' };
  if (idempotencyKey) {
    headers['Idempotency-Key'] = idempotencyKey;
  }

  const response = await apiClient.post('/api/multilingual/conversations', formData, {
    headers,
    onUploadProgress: (progressEvent) => {
      if (onUploadProgress && progressEvent.total) {
        const percent = Math.round((progressEvent.loaded * 100) / progressEvent.total);
        onUploadProgress(percent);
      }
    },
  });
  return response.data;
}

export async function fetchMultilingualConversations() {
  const response = await apiClient.get('/api/multilingual/conversations');
  return response.data;
}

export async function fetchMultilingualConversationDetail(conversationId) {
  const response = await apiClient.get(`/api/multilingual/conversations/${conversationId}`);
  return response.data;
}

export async function fetchMultilingualConversationStatus(conversationId) {
  const response = await apiClient.get(`/api/multilingual/conversations/${conversationId}/status`);
  return response.data;
}

export async function fetchConversationAudioBlobUrl(conversationId) {
  const response = await apiClient.get(`/api/multilingual/conversations/${conversationId}/audio`, {
    responseType: 'blob',
  });
  return URL.createObjectURL(response.data);
}

export async function retryMultilingualConversation(conversationId) {
  const response = await apiClient.post(`/api/multilingual/conversations/${conversationId}/retry`);
  return response.data;
}

export async function deleteMultilingualConversation(conversationId) {
  const response = await apiClient.delete(`/api/multilingual/conversations/${conversationId}`);
  return response.data;
}

export async function updateConversationSpeaker(speakerId, payload) {
  const response = await apiClient.patch(`/api/multilingual/speakers/${speakerId}`, payload);
  return response.data;
}

export async function updateConversationSegment(segmentId, payload) {
  const response = await apiClient.patch(`/api/multilingual/segments/${segmentId}`, payload);
  return response.data;
}

export async function updateConversationSegmentLanguage(segmentId, language) {
  const response = await apiClient.patch(`/api/multilingual/segments/${segmentId}/language`, {
    language,
  });
  return response.data;
}

export async function translateMultilingualConversation(
  conversationId,
  { targetLanguage = 'en', force = false } = {}
) {
  const response = await apiClient.post(
    `/api/multilingual/conversations/${conversationId}/translate`,
    { target_language: targetLanguage, force }
  );
  return response.data;
}

export async function translateConversationSegment(segmentId, targetLanguage = 'en') {
  const response = await apiClient.post(`/api/multilingual/segments/${segmentId}/translate`, {
    target_language: targetLanguage,
  });
  return response.data;
}

export async function romanizeMultilingualConversation(conversationId, { force = false } = {}) {
  const response = await apiClient.post(
    `/api/multilingual/conversations/${conversationId}/romanize`,
    { force }
  );
  return response.data;
}

export async function romanizeConversationSegment(segmentId, language = null) {
  const response = await apiClient.post(
    `/api/multilingual/segments/${segmentId}/romanize`,
    language ? { language } : {}
  );
  return response.data;
}

export async function exportMultilingualConversation(conversationId, format = 'txt', title = 'conversation') {
  const response = await apiClient.get(`/api/multilingual/conversations/${conversationId}/export`, {
    params: { format },
    responseType: 'blob',
  });
  const stem = (title || 'conversation').replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '') || 'conversation';
  const ext = format.toLowerCase();
  const suffix = ext === 'srt' || ext === 'vtt' ? `.${ext}` : `-conversation.${ext}`;
  triggerBlobDownload(response.data, `${stem}${suffix}`);
}

// ---------- Doctor Voice Profile & Patient Consultation APIs ----------

export async function fetchMyVoiceProfile() {
  const response = await apiClient.get('/api/voice-profile/me');
  return response.data;
}

export async function enrollMyVoiceProfile({ file, consentGiven, consentVersion = 'v1.0' }) {
  const formData = new FormData();
  formData.append('audio_file', file, file.name || 'doctor-enrollment.wav');
  formData.append('consent_given', consentGiven ? 'true' : 'false');
  formData.append('consent_version', consentVersion);
  const response = await apiClient.post('/api/voice-profile/enroll', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 90000,
  });
  return response.data;
}

export async function deleteMyVoiceProfile() {
  const response = await apiClient.delete('/api/voice-profile/me');
  return response.data;
}

export async function fetchEnrolledDoctors() {
  const response = await apiClient.get('/api/voice-profile/doctors');
  return response.data;
}

export async function searchPatients(search = '') {
  const response = await apiClient.get('/api/patients', { params: { search } });
  return response.data;
}

export async function createPatient(payload) {
  const response = await apiClient.post('/api/patients', payload);
  return response.data;
}

export async function fetchConsultations({ search = '', status = 'all' } = {}) {
  const response = await apiClient.get('/api/consultations', {
    params: { search, status },
  });
  return response.data;
}

export async function fetchPatientPortalConsultations() {
  const response = await apiClient.get('/api/consultations/patient-portal');
  return response.data;
}

export async function startConsultation(payload) {
  const response = await apiClient.post('/api/consultations', payload);
  return response.data;
}

export async function fetchConsultationDetail(consultationId) {
  const response = await apiClient.get(`/api/consultations/${consultationId}`);
  return response.data;
}

export async function addDoctorMidConsultation(consultationId, payload) {
  const response = await apiClient.post(
    `/api/consultations/${consultationId}/participants/add-doctor`,
    payload
  );
  return response.data;
}

export async function identifyConsultationChunk(
  consultationId,
  { file, chunkIndex = 0, startSeconds = null, endSeconds = null }
) {
  const formData = new FormData();
  formData.append('audio_chunk', file, file.name || `chunk-${chunkIndex}.wav`);
  formData.append('chunk_index', String(chunkIndex));
  if (startSeconds !== null && startSeconds !== undefined) {
    formData.append('start_seconds', String(startSeconds));
  }
  if (endSeconds !== null && endSeconds !== undefined) {
    formData.append('end_seconds', String(endSeconds));
  }
  const response = await apiClient.post(`/api/consultations/${consultationId}/identify-chunk`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 45000,
  });
  return response.data;
}

export async function completeConsultationRecording(
  consultationId,
  { audioBlob, filename = 'consultation.webm', durationSeconds = null, targetLanguage = 'en', languageMode = 'auto' }
) {
  const formData = new FormData();
  formData.append('audio_file', audioBlob, filename);
  if (durationSeconds !== null && durationSeconds !== undefined) {
    formData.append('duration_seconds', String(durationSeconds));
  }
  if (targetLanguage) {
    formData.append('target_language', targetLanguage);
  }
  if (languageMode) {
    formData.append('language_mode', languageMode);
  }
  const response = await apiClient.post(
    `/api/consultations/${consultationId}/complete-recording`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 180000,
    }
  );
  return response.data;
}

export async function updateConsultationSegment(consultationId, segmentId, payload) {
  const response = await apiClient.patch(
    `/api/consultations/${consultationId}/segments/${segmentId}`,
    payload
  );
  return response.data;
}

export async function bulkReassignConsultationSpeaker(consultationId, payload) {
  const response = await apiClient.post(
    `/api/consultations/${consultationId}/speakers/reassign`,
    payload
  );
  return response.data;
}

export async function approveConsultation(consultationId, payload) {
  const response = await apiClient.post(`/api/consultations/${consultationId}/approve`, payload);
  return response.data;
}

export async function abandonConsultation(consultationId) {
  const response = await apiClient.post(`/api/consultations/${consultationId}/abandon`);
  return response.data;
}

export async function deleteConsultation(consultationId) {
  const response = await apiClient.delete(`/api/consultations/${consultationId}`);
  return response.data;
}

export async function exportConsultationReport(consultationId, format = 'pdf', code = 'consultation') {
  const response = await apiClient.get(`/api/consultations/${consultationId}/export`, {
    params: { format },
    responseType: 'blob',
  });
  const stem = (code || 'consultation').replace(/[^A-Za-z0-9._-]+/g, '-');
  triggerBlobDownload(response.data, `${stem}.${format}`);
}

export function extractApiErrorMessage(error) {
  if (error?.code === 'ECONNABORTED' || /timeout/i.test(error?.message || '')) {
    return 'Request timed out while waiting for the server. Please try again with a shorter clip or wait for cold start to finish.';
  }
  if (!error?.response) {
    if (error?.code === 'ERR_NETWORK' || error?.message === 'Network Error') {
      return 'Unable to connect to the server. Please try again.';
    }
    return error?.message || 'Unable to connect to the server. Please try again.';
  }

  const status = error.response.status;
  const data = error.response.data;

  if (data?.detail) {
    const detail = data.detail;
    if (typeof detail === 'string' && detail.trim()) {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item) => (item.msg || JSON.stringify(item)).replace(/^Value error,\s*/i, ''))
        .join(', ');
    }
  }
  if (typeof data?.message === 'string' && data.message.trim()) {
    return data.message;
  }
  if (status === 504) {
    return 'Gateway timeout (504): The server took too long to process this request. Please try again.';
  }
  if (status === 503) {
    return 'Service unavailable (503): AI or voice recognition dependency is currently unavailable or warming up.';
  }
  if (status === 502) {
    return 'Bad gateway (502): Upstream AI provider returned a temporary error. Please try again shortly.';
  }
  if (status >= 500) {
    return `Server error (HTTP ${status}): The backend encountered an error while processing your request.`;
  }
  if (error?.message) {
    return error.message;
  }
  return `Request failed with HTTP ${status}.`;
}
