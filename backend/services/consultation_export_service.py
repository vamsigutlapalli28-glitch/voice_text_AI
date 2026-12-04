"""Clinical consultation export generator supporting PDF (ReportLab), DOCX, and TXT."""

from html import escape
import io
import re
from typing import Tuple

from docx import Document
from fastapi import HTTPException, status
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from database.models import Consultation


def _safe_stem(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw or "consultation").strip()).strip("-")
    return cleaned or "consultation"


def _doctor_names(consultation: Consultation) -> str:
    doctors = [
        p.display_name
        for p in consultation.participants
        if p.role in {"primary_doctor", "additional_doctor"}
    ]
    return ", ".join(doctors) if doctors else "Attending Physician"


def _build_txt(consultation: Consultation) -> bytes:
    lines = [
        "VoiceText AI — Medical Consultation Transcript",
        f"Consultation Code: {consultation.consultation_code}",
        f"Title: {consultation.title}",
        f"Patient: {consultation.patient.full_name} ({consultation.patient.patient_code})",
        f"Doctor(s): {_doctor_names(consultation)}",
        f"Status: {consultation.status.replace('_', ' ').title()}",
        f"Date: {consultation.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
    ]
    if consultation.approved_at:
        lines.append(f"Approved At: {consultation.approved_at.strftime('%Y-%m-%d %H:%M UTC')}")
    if consultation.chief_complaint:
        lines.append(f"Chief Complaint: {consultation.chief_complaint}")
    lines.append("=" * 56)
    lines.append("")

    if consultation.summary_notes:
        lines.extend(["Clinical Summary Notes", "-" * 28, consultation.summary_notes.strip(), ""])

    lines.extend(["Consultation Transcript", "-" * 28])
    for seg in consultation.segments:
        time_label = (
            f"[{seg.start_time:.1f}s - {seg.end_time:.1f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        lang_tag = f" ({seg.detected_language_name or seg.detected_language})" if seg.detected_language else ""
        lines.append(f"{time_label}{seg.speaker_display_name}{lang_tag}: {seg.original_text}")
        if seg.romanized_text and seg.romanized_text.strip() != seg.original_text.strip():
            lines.append(f"  Romanized: {seg.romanized_text}")
        if seg.translated_text and seg.translated_text.strip() != seg.original_text.strip():
            lines.append(f"  Translated ({consultation.target_language.upper()}): {seg.translated_text}")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _build_pdf(consultation: Consultation) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=LETTER,
        title=f"Consultation {consultation.consultation_code}",
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("VoiceText AI — Medical Consultation Report", styles["Title"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Consultation Code:</b> {escape(consultation.consultation_code)}<br/>"
            f"<b>Patient:</b> {escape(consultation.patient.full_name)} ({escape(consultation.patient.patient_code)})<br/>"
            f"<b>Doctor(s):</b> {escape(_doctor_names(consultation))}<br/>"
            f"<b>Status:</b> {escape(consultation.status.replace('_', ' ').title())}<br/>"
            f"<b>Date:</b> {escape(consultation.created_at.strftime('%Y-%m-%d %H:%M UTC'))}",
            styles["Normal"],
        ),
        Spacer(1, 10),
    ]
    if consultation.chief_complaint:
        story.append(
            Paragraph(f"<b>Chief Complaint:</b> {escape(consultation.chief_complaint)}", styles["Normal"])
        )
        story.append(Spacer(1, 8))

    if consultation.summary_notes:
        story.extend(
            [
                Paragraph("Clinical Summary Notes", styles["Heading2"]),
                Paragraph(escape(consultation.summary_notes.strip()).replace("\n", "<br/>"), styles["Normal"]),
                Spacer(1, 12),
            ]
        )

    story.append(Paragraph("Speaker-Separated Transcript", styles["Heading2"]))
    for seg in consultation.segments:
        time_label = (
            f"[{seg.start_time:.1f}s - {seg.end_time:.1f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        story.append(
            Paragraph(
                f"<b>{escape(time_label)}{escape(seg.speaker_display_name)}:</b> {escape(seg.original_text)}",
                styles["Normal"],
            )
        )
        if seg.romanized_text and seg.romanized_text.strip() != seg.original_text.strip():
            story.append(Paragraph(f"<i>Romanized:</i> {escape(seg.romanized_text)}", styles["Normal"]))
        if seg.translated_text and seg.translated_text.strip() != seg.original_text.strip():
            story.append(
                Paragraph(
                    f"<i>Translated ({escape(consultation.target_language.upper())}):</i> {escape(seg.translated_text)}",
                    styles["Normal"],
                )
            )
        story.append(Spacer(1, 4))

    doc.build(story)
    return buffer.getvalue()


def _build_docx(consultation: Consultation) -> bytes:
    doc = Document()
    doc.add_heading("VoiceText AI — Medical Consultation Report", level=1)
    doc.add_paragraph(
        f"Consultation Code: {consultation.consultation_code}\n"
        f"Patient: {consultation.patient.full_name} ({consultation.patient.patient_code})\n"
        f"Doctor(s): {_doctor_names(consultation)}\n"
        f"Status: {consultation.status.replace('_', ' ').title()}\n"
        f"Date: {consultation.created_at.strftime('%Y-%m-%d %H:%M UTC')}"
    )
    if consultation.chief_complaint:
        doc.add_paragraph(f"Chief Complaint: {consultation.chief_complaint}")
    if consultation.summary_notes:
        doc.add_heading("Clinical Summary Notes", level=2)
        doc.add_paragraph(consultation.summary_notes.strip())

    doc.add_heading("Speaker-Separated Transcript", level=2)
    for seg in consultation.segments:
        time_label = (
            f"[{seg.start_time:.1f}s - {seg.end_time:.1f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        p = doc.add_paragraph()
        run = p.add_run(f"{time_label}{seg.speaker_display_name}: ")
        run.bold = True
        p.add_run(seg.original_text)
        if seg.romanized_text and seg.romanized_text.strip() != seg.original_text.strip():
            doc.add_paragraph(f"Romanized: {seg.romanized_text}")
        if seg.translated_text and seg.translated_text.strip() != seg.original_text.strip():
            doc.add_paragraph(f"Translated ({consultation.target_language.upper()}): {seg.translated_text}")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def generate_consultation_export(consultation: Consultation, fmt: str) -> Tuple[bytes, str, str]:
    """Build export bytes, content-type, and safe filename for a consultation."""
    normalized = (fmt or "pdf").strip().lower()
    stem = _safe_stem(f"{consultation.consultation_code}-{consultation.patient.full_name}")
    if normalized == "pdf":
        return _build_pdf(consultation), "application/pdf", f"{stem}.pdf"
    if normalized == "txt":
        return _build_txt(consultation), "text/plain; charset=utf-8", f"{stem}.txt"
    if normalized == "docx":
        return (
            _build_docx(consultation),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{stem}.docx",
        )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported consultation export format. Allowed formats: pdf, docx, txt.",
    )
