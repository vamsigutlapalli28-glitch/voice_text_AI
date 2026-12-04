import { useEffect, useState } from 'react';
import { AlertCircle, Download, FileText, Loader2, ShieldCheck } from 'lucide-react';
import DashboardLayout from '../components/DashboardLayout.jsx';
import {
  exportConsultationReport,
  extractApiErrorMessage,
  fetchPatientPortalConsultations,
} from '../services/api.js';

export default function PatientPortalPage() {
  const [consultations, setConsultations] = useState([]);
  const [selected, setSelected] = useState(null);
  const [scriptView, setScriptView] = useState('translated'); // original | romanized | translated
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    fetchPatientPortalConsultations()
      .then((res) => {
        const list = res?.items || [];
        setConsultations(list);
        if (list.length > 0) setSelected(list[0]);
      })
      .catch((err) => setError(extractApiErrorMessage(err)))
      .finally(() => setLoading(false));
  }, []);

  const handleDownload = async (item, fmt) => {
    setDownloading(fmt);
    try {
      await exportConsultationReport(item.id, fmt, item.consultation_code);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDownloading('');
    }
  };

  return (
    <DashboardLayout
      title="Patient Consultation Portal"
      subtitle="View your doctor-approved consultation transcripts, clinical summaries, and download PDF reports."
    >
      <div className="mva-stack">
        {loading && (
          <div className="loading-inline">
            <Loader2 size={18} className="spin" />
            <span>Loading your approved consultation reports...</span>
          </div>
        )}

        {error && (
          <div className="alert-error" role="alert">
            <AlertCircle size={18} />
            <span>{error}</span>
          </div>
        )}

        {!loading && consultations.length === 0 && (
          <section className="panel-card mva-card">
            <div className="panel-title-group">
              <ShieldCheck size={20} className="accent-icon" />
              <div>
                <h2>No Approved Reports Yet</h2>
                <p className="field-hint">
                  Your consultation transcripts appear here only after your doctor has reviewed and clicked Approve &amp;
                  Save. Drafts and recordings awaiting review remain private.
                </p>
              </div>
            </div>
          </section>
        )}

        {consultations.length > 0 && (
          <div className="consult-grid">
            <section className="panel-card mva-card" aria-label="Approved patient consultations list">
              <h2>Approved Consultations</h2>
              <div className="consult-patient-list">
                {consultations.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`consult-patient-option ${selected?.id === item.id ? 'selected' : ''}`}
                    onClick={() => setSelected(item)}
                  >
                    <div>
                      <strong>{item.consultation_code}</strong>
                      <div className="field-hint">
                        {item.doctor_names.join(', ')} &middot;{' '}
                        {new Date(item.created_at).toLocaleDateString()}
                      </div>
                    </div>
                    <span className="consult-badge approved">Approved</span>
                  </button>
                ))}
              </div>
            </section>

            {selected && (
              <section className="panel-card mva-card" aria-label="Selected patient consultation report">
                <div className="panel-header">
                  <div>
                    <h2>{selected.title}</h2>
                    <p className="field-hint">
                      Patient: {selected.patient_name} ({selected.patient_code}) &middot; Doctors:{' '}
                      {selected.doctor_names.join(', ')}
                    </p>
                  </div>
                  <div className="consult-tabs">
                    {['pdf', 'txt'].map((fmt) => (
                      <button
                        key={fmt}
                        type="button"
                        className="btn btn-secondary"
                        disabled={Boolean(downloading)}
                        onClick={() => handleDownload(selected, fmt)}
                      >
                        {downloading === fmt ? (
                          <Loader2 size={14} className="spin" />
                        ) : (
                          <Download size={14} />
                        )}
                        Download {fmt.toUpperCase()}
                      </button>
                    ))}
                  </div>
                </div>

                {selected.summary_notes && (
                  <div className="consult-speaker-group">
                    <div className="panel-title-group">
                      <FileText size={16} className="accent-icon" />
                      <strong>Doctor&apos;s Clinical Summary</strong>
                    </div>
                    <p className="consult-text-block">{selected.summary_notes}</p>
                  </div>
                )}

                <div className="consult-tabs">
                  {[
                    { key: 'original', label: 'Original' },
                    { key: 'romanized', label: 'Romanized' },
                    { key: 'translated', label: 'Translated' },
                  ].map((opt) => (
                    <button
                      key={opt.key}
                      type="button"
                      className={`btn ${scriptView === opt.key ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() => setScriptView(opt.key)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                <div className="mva-stack">
                  {(selected.segments || []).map((seg) => (
                    <div key={seg.id} className={`consult-segment-card role-${seg.speaker_role}`}>
                      <span className={`consult-badge ${seg.speaker_role}`}>
                        {seg.speaker_display_name}
                      </span>
                      <p className="consult-text-block">
                        {scriptView === 'romanized'
                          ? seg.romanized_text || seg.original_text
                          : scriptView === 'translated'
                            ? seg.translated_text || seg.original_text
                            : seg.original_text}
                      </p>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
