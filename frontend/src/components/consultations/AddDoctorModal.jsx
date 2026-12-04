import { useState } from 'react';
import { Loader2, UserPlus, X } from 'lucide-react';

export default function AddDoctorModal({
  enrolledDoctors = [],
  existingDoctorIds = [],
  elapsedSeconds = 0,
  onClose,
  onAddDoctor,
}) {
  const [selectedDoctorId, setSelectedDoctorId] = useState('');
  const [guestDoctorName, setGuestDoctorName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const availableEnrolled = enrolledDoctors.filter(
    (doc) => !existingDoctorIds.includes(doc.doctor_user_id)
  );

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError('');

    if (!selectedDoctorId && !guestDoctorName.trim()) {
      setError('Select an enrolled doctor or enter a guest doctor name.');
      return;
    }

    setSubmitting(true);
    try {
      await onAddDoctor({
        doctor_user_id: selectedDoctorId ? Number(selectedDoctorId) : null,
        display_name: selectedDoctorId ? null : guestDoctorName.trim(),
        joined_at_offset_seconds: Number(elapsedSeconds.toFixed(1)),
      });
      onClose();
    } catch (err) {
      setError(err?.message || 'Failed to add doctor participant.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="consult-modal-backdrop" role="dialog" aria-modal="true" aria-label="Add attending doctor">
      <form className="consult-modal-card" onSubmit={handleSubmit}>
        <div className="panel-header">
          <div className="panel-title-group">
            <UserPlus size={18} className="accent-icon" />
            <h3>Add Doctor Mid-Consultation</h3>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onClose} aria-label="Close modal">
            <X size={16} />
          </button>
        </div>

        <p className="field-hint">
          Microphone recording stays uninterrupted at {elapsedSeconds.toFixed(1)}s. Voice identification immediately
          includes enrolled doctors added here.
        </p>

        <div className="form-field">
          <label htmlFor="add-enrolled-doctor">Enrolled Clinic Doctor (with Voiceprint)</label>
          <select
            id="add-enrolled-doctor"
            className="form-control"
            value={selectedDoctorId}
            onChange={(e) => setSelectedDoctorId(e.target.value)}
          >
            <option value="">-- Choose enrolled doctor (optional) --</option>
            {availableEnrolled.map((doc) => (
              <option key={doc.doctor_user_id} value={doc.doctor_user_id}>
                {doc.display_name}
                {doc.specialty ? ` (${doc.specialty})` : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="form-field">
          <label htmlFor="add-guest-doctor">Or Guest Attending Doctor Name</label>
          <input
            id="add-guest-doctor"
            type="text"
            className="form-control"
            placeholder="e.g. Dr. Arjun Rao"
            value={guestDoctorName}
            disabled={Boolean(selectedDoctorId)}
            onChange={(e) => setGuestDoctorName(e.target.value)}
          />
        </div>

        {error && <div className="alert-error">{error}</div>}

        <div className="consult-tabs">
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? <Loader2 size={16} className="spin" /> : <UserPlus size={16} />}
            Add Doctor Without Stopping Mic
          </button>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}
