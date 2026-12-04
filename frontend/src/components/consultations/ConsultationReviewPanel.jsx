import { useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  Edit3,
  Eye,
  History,
  Loader2,
  Save,
  ShieldCheck,
  Users,
} from 'lucide-react';
import {
  approveConsultation,
  bulkReassignConsultationSpeaker,
  exportConsultationReport,
  extractApiErrorMessage,
  updateConsultationSegment,
} from '../../services/api.js';

function formatTimeRange(start, end) {
  if (start === null || start === undefined || end === null || end === undefined) return '';
  const fmt = (sec) => {
    const mins = Math.floor(sec / 60);
    const rem = Math.floor(sec % 60);
    return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
  };
  return `${fmt(start)} - ${fmt(end)}`;
}

export default function ConsultationReviewPanel({ consultation, onUpdated }) {
  const [viewMode, setViewMode] = useState('conversation'); // conversation | speakers | patient_preview
  const [textLayer, setTextLayer] = useState('all'); // original | romanized | translated | all
  const [editingSegId, setEditingSegId] = useState(null);
  const [editOriginal, setEditOriginal] = useState('');
  const [editTranslated, setEditTranslated] = useState('');
  const [editRomanized, setEditRomanized] = useState('');
  const [editParticipantId, setEditParticipantId] = useState('');
  const [summaryNotes, setSummaryNotes] = useState(consultation?.summary_notes || '');
  const [shareWithPatient, setShareWithPatient] = useState(true);
  const [bulkRawLabel, setBulkRawLabel] = useState('');
  const [bulkTargetParticipantId, setBulkTargetParticipantId] = useState('');
  const [savingSeg, setSavingSeg] = useState(false);
  const [approving, setApproving] = useState(false);
  const [exportingFmt, setExportingFmt] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const rawLabels = useMemo(() => {
    const set = new Set((consultation?.segments || []).map((s) => s.raw_gemini_speaker_label));
    return Array.from(set);
  }, [consultation]);

  const speakerGroups = useMemo(() => {
    const groups = new Map();
    for (const seg of consultation?.segments || []) {
      const key = `${seg.speaker_display_name}::${seg.speaker_role}`;
      if (!groups.has(key)) {
        groups.set(key, {
          name: seg.speaker_display_name,
          role: seg.speaker_role,
          turns: [],
        });
      }
      groups.get(key).turns.push(seg);
    }
    return Array.from(groups.values());
  }, [consultation]);

  if (!consultation) return null;

  const startEdit = (seg) => {
    setEditingSegId(seg.id);
    setEditOriginal(seg.original_text || '');
    setEditTranslated(seg.translated_text || '');
    setEditRomanized(seg.romanized_text || '');
    setEditParticipantId(seg.participant_id ? String(seg.participant_id) : '');
    setError('');
    setNotice('');
  };

  const handleSaveSegment = async (segId) => {
    setSavingSeg(true);
    setError('');
    setNotice('');
    try {
      const updated = await updateConsultationSegment(consultation.id, segId, {
        original_text: editOriginal,
        translated_text: editTranslated || null,
        romanized_text: editRomanized || null,
        participant_id: editParticipantId ? Number(editParticipantId) : null,
      });
      onUpdated(updated);
      setEditingSegId(null);
      setNotice('Transcript turn updated and saved as new doctor draft version.');
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSavingSeg(false);
    }
  };

  const handleBulkReassign = async (event) => {
    event.preventDefault();
    if (!bulkRawLabel || !bulkTargetParticipantId) return;
    const participant = consultation.participants.find(
      (p) => String(p.id) === String(bulkTargetParticipantId)
    );
    if (!participant) return;

    const mappedRole =
      participant.role === 'primary_doctor' || participant.role === 'additional_doctor'
        ? 'doctor'
        : participant.role === 'patient'
          ? 'patient'
          : 'unknown';

    setSavingSeg(true);
    setError('');
    setNotice('');
    try {
      const updated = await bulkReassignConsultationSpeaker(consultation.id, {
        raw_gemini_speaker_label: bulkRawLabel,
        participant_id: participant.id,
        speaker_display_name: participant.display_name,
        speaker_role: mappedRole,
      });
      onUpdated(updated);
      setNotice(`Assigned all "${bulkRawLabel}" turns to ${participant.display_name}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSavingSeg(false);
    }
  };

  const handleApprove = async () => {
    setApproving(true);
    setError('');
    setNotice('');
    try {
      const updated = await approveConsultation(consultation.id, {
        summary_notes: summaryNotes,
        share_with_patient: shareWithPatient,
      });
      onUpdated(updated);
      setNotice(
        'Consultation approved and saved! Temporary consultation audio has been permanently purged.'
      );
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setApproving(false);
    }
  };

  const handleExport = async (fmt) => {
    setExportingFmt(fmt);
    setError('');
    try {
      await exportConsultationReport(consultation.id, fmt, consultation.consultation_code);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setExportingFmt('');
    }
  };

  const isApproved =
    consultation.status === 'approved' || consultation.status === 'shared_with_patient';

  return (
    <section className="panel-card mva-card" aria-label="Doctor transcript review panel">
      <div className="panel-header">
        <div>
          <h2>
            {consultation.consultation_code} &mdash; {consultation.patient_name}
          </h2>
          <p className="field-hint">
            Patient Code: {consultation.patient_code} &middot; Status:{' '}
            <strong>{consultation.status.replace(/_/g, ' ')}</strong> &middot;{' '}
            {consultation.audio_retained
              ? 'Temporary audio held strictly until approval'
              : 'Temporary audio purged'}
          </p>
        </div>

        <div className="consult-tabs">
          <span className={`consult-badge ${isApproved ? 'approved' : 'review'}`}>
            {consultation.status.replace(/_/g, ' ')}
          </span>
        </div>
      </div>

      {consultation.warning_message && (
        <div className="alert-warning" role="status">
          <AlertCircle size={18} />
          <span>{consultation.warning_message}</span>
        </div>
      )}

      {/* Participating Speakers & Bulk Reassignment */}
      <div className="consult-participant-chips">
        {consultation.participants.map((p) => (
          <span
            key={p.id}
            className={`consult-badge ${
              p.role.includes('doctor') ? 'doctor' : p.role === 'patient' ? 'patient' : 'unknown'
            }`}
          >
            {p.display_name} ({p.role.replace(/_/g, ' ')})
          </span>
        ))}
      </div>

      {rawLabels.length > 0 && consultation.participants.length > 0 && (
        <form onSubmit={handleBulkReassign} className="consult-tabs" aria-label="Bulk speaker reassignment">
          <select
            className="form-control"
            style={{ maxWidth: 190 }}
            value={bulkRawLabel}
            onChange={(e) => setBulkRawLabel(e.target.value)}
          >
            <option value="">Raw Gemini label...</option>
            {rawLabels.map((lbl) => (
              <option key={lbl} value={lbl}>
                {lbl}
              </option>
            ))}
          </select>
          <select
            className="form-control"
            style={{ maxWidth: 230 }}
            value={bulkTargetParticipantId}
            onChange={(e) => setBulkTargetParticipantId(e.target.value)}
          >
            <option value="">Assign to participant...</option>
            {consultation.participants.map((p) => (
              <option key={p.id} value={p.id}>
                {p.display_name}
              </option>
            ))}
          </select>
          <button
            type="submit"
            className="btn btn-secondary"
            disabled={!bulkRawLabel || !bulkTargetParticipantId || savingSeg}
          >
            Apply Speaker Label
          </button>
        </form>
      )}

      {/* View Mode & Text Script Switcher */}
      <div className="panel-header">
        <div className="consult-tabs" role="tablist" aria-label="Transcript presentation views">
          <button
            type="button"
            className={`btn ${viewMode === 'conversation' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setViewMode('conversation')}
          >
            Conversation View
          </button>
          <button
            type="button"
            className={`btn ${viewMode === 'speakers' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setViewMode('speakers')}
          >
            <Users size={15} />
            Speaker-wise View
          </button>
          <button
            type="button"
            className={`btn ${viewMode === 'patient_preview' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setViewMode('patient_preview')}
          >
            <Eye size={15} />
            Patient View Preview
          </button>
        </div>

        <div className="consult-tabs">
          {['original', 'romanized', 'translated', 'all'].map((layer) => (
            <button
              key={layer}
              type="button"
              className={`btn ${textLayer === layer ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setTextLayer(layer)}
            >
              {layer === 'all' ? 'Show All Three' : layer[0].toUpperCase() + layer.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {viewMode === 'conversation' && (
        <div className="mva-stack">
          {(consultation.segments || []).map((seg) => (
            <article
              key={seg.id}
              className={`consult-segment-card role-${seg.speaker_role}`}
            >
              <div className="consult-segment-header">
                <div className="consult-tabs">
                  <span className={`consult-badge ${seg.speaker_role}`}>
                    {seg.speaker_display_name}
                  </span>
                  <span className="field-hint">
                    {seg.raw_gemini_speaker_label}
                    {seg.start_time !== null ? ` · ${formatTimeRange(seg.start_time, seg.end_time)}` : ''}
                  </span>
                  {seg.voice_match_status && (
                    <span className="consult-badge">
                      {seg.voice_match_status.replace(/_/g, ' ')}
                      {seg.match_confidence !== null && seg.match_confidence !== undefined
                        ? ` (${Math.round(seg.match_confidence * 100)}%)`
                        : ''}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => startEdit(seg)}
                >
                  <Edit3 size={14} />
                  Edit Turn
                </button>
              </div>

              {editingSegId === seg.id ? (
                <div className="mva-stack">
                  <select
                    className="form-control"
                    value={editParticipantId}
                    onChange={(e) => setEditParticipantId(e.target.value)}
                  >
                    <option value="">Keep current speaker ({seg.speaker_display_name})</option>
                    {consultation.participants.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.display_name}
                      </option>
                    ))}
                  </select>
                  <textarea
                    rows={2}
                    className="form-control"
                    value={editOriginal}
                    onChange={(e) => setEditOriginal(e.target.value)}
                    placeholder="Original transcript text"
                  />
                  <textarea
                    rows={2}
                    className="form-control"
                    value={editRomanized}
                    onChange={(e) => setEditRomanized(e.target.value)}
                    placeholder="Romanized script (optional)"
                  />
                  <textarea
                    rows={2}
                    className="form-control"
                    value={editTranslated}
                    onChange={(e) => setEditTranslated(e.target.value)}
                    placeholder="Translated text (optional)"
                  />
                  <div className="consult-tabs">
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={savingSeg}
                      onClick={() => handleSaveSegment(seg.id)}
                    >
                      {savingSeg ? <Loader2 size={14} className="spin" /> : <Save size={14} />}
                      Save Turn
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setEditingSegId(null)}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  {(textLayer === 'original' || textLayer === 'all') && (
                    <p className="consult-text-block">{seg.original_text}</p>
                  )}
                  {(textLayer === 'romanized' || textLayer === 'all') && seg.romanized_text && (
                    <div className="consult-subtext">
                      <strong>Romanized:</strong> {seg.romanized_text}
                    </div>
                  )}
                  {(textLayer === 'translated' || textLayer === 'all') && seg.translated_text && (
                    <div className="consult-subtext">
                      <strong>Translated ({consultation.target_language.toUpperCase()}):</strong>{' '}
                      {seg.translated_text}
                    </div>
                  )}
                </>
              )}
            </article>
          ))}
        </div>
      )}

      {viewMode === 'speakers' && (
        <div className="consult-speaker-columns">
          {speakerGroups.map((group) => (
            <div key={`${group.name}-${group.role}`} className="consult-speaker-group">
              <div className="panel-header">
                <span className={`consult-badge ${group.role}`}>{group.name}</span>
                <span className="field-hint">{group.turns.length} turns</span>
              </div>
              {group.turns.map((seg) => (
                <div key={seg.id} className="consult-subtext">
                  <div className="field-hint">
                    #{seg.sequence_number}{' '}
                    {seg.start_time !== null ? formatTimeRange(seg.start_time, seg.end_time) : ''}
                  </div>
                  {(textLayer === 'original' || textLayer === 'all') && <p>{seg.original_text}</p>}
                  {(textLayer === 'romanized' || textLayer === 'all') && seg.romanized_text && (
                    <p>
                      <em>Romanized:</em> {seg.romanized_text}
                    </p>
                  )}
                  {(textLayer === 'translated' || textLayer === 'all') && seg.translated_text && (
                    <p>
                      <em>Translated:</em> {seg.translated_text}
                    </p>
                  )}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}

      {viewMode === 'patient_preview' && (
        <div className="consult-speaker-group">
          <div className="panel-header">
            <h3>Patient View Preview</h3>
            <span className={`consult-badge ${isApproved ? 'approved' : 'unknown'}`}>
              {isApproved ? 'Accessible to Patient' : 'Locked until Approved'}
            </span>
          </div>
          {!isApproved && (
            <p className="field-hint">
              Patients cannot view this consultation until you click <strong>Approve &amp; Save</strong>.
            </p>
          )}
          {(consultation.segments || []).map((seg) => (
            <div key={seg.id} className="consult-subtext">
              <strong>{seg.speaker_display_name}:</strong> {seg.translated_text || seg.original_text}
            </div>
          ))}
        </div>
      )}

      {/* Summary & Clinical Approval */}
      <div className="form-field">
        <label htmlFor="clinical-summary-notes">Clinical Summary / Doctor Review Notes</label>
        <textarea
          id="clinical-summary-notes"
          rows={3}
          className="form-control"
          placeholder="Diagnosis summary, follow-up instructions, medication advice..."
          value={summaryNotes}
          onChange={(e) => setSummaryNotes(e.target.value)}
        />
      </div>

      <label className="mva-checkbox-row">
        <input
          type="checkbox"
          checked={shareWithPatient}
          onChange={(e) => setShareWithPatient(e.target.checked)}
        />
        <span>
          Share approved report immediately in the Patient Portal (linked patient can read and download PDF).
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

      <div className="panel-header">
        <div className="consult-tabs">
          <button
            type="button"
            className="btn btn-primary"
            disabled={approving || !(consultation.segments || []).length}
            onClick={handleApprove}
          >
            {approving ? <Loader2 size={16} className="spin" /> : <ShieldCheck size={16} />}
            Approve &amp; Save
          </button>

          {['pdf', 'docx', 'txt'].map((fmt) => (
            <button
              key={fmt}
              type="button"
              className="btn btn-secondary"
              disabled={Boolean(exportingFmt)}
              onClick={() => handleExport(fmt)}
            >
              {exportingFmt === fmt ? <Loader2 size={14} className="spin" /> : <Download size={14} />}
              {fmt.toUpperCase()}
            </button>
          ))}
        </div>

        {(consultation.versions || []).length > 0 && (
          <span className="consult-badge">
            <History size={14} />
            Versions saved: {consultation.versions.length}
          </span>
        )}
      </div>
    </section>
  );
}
