"""Document export service supporting TXT, PDF (ReportLab), and DOCX (python-docx)."""

from html import escape
import io
from pathlib import Path
import re
from typing import Tuple

from docx import Document
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from schemas.advanced import ExportTranscriptRequest


def _safe_export_stem(raw_filename: str) -> str:
    """Create a safe filesystem-friendly download filename stem."""
    stem = Path((raw_filename or "transcript").replace("\\", "/").split("/")[-1]).stem
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-")
    return cleaned or "transcript"


def _build_txt_bytes(payload: ExportTranscriptRequest) -> bytes:
    lines = [
        "VoiceText AI Transcript",
        f"Source File: {payload.filename}",
        f"Language: {payload.detected_language_name or payload.detected_language or 'Auto'}",
        f"Model: {payload.selected_model or 'N/A'}",
    ]
    if payload.audio_duration is not None:
        lines.append(f"Duration: {payload.audio_duration}s")
    lines.extend(["=" * 48, "", payload.transcript_text.strip(), ""])

    if payload.segments:
        lines.extend(["Segments", "-" * 24])
        for seg in payload.segments:
            time_label = (
                f"[{seg.start:.1f}s - {seg.end:.1f}s] "
                if seg.start is not None and seg.end is not None
                else ""
            )
            speaker_label = f"{seg.speaker}: " if seg.speaker else ""
            lines.append(f"{time_label}{speaker_label}{seg.text}")
        lines.append("")

    if payload.summary_text:
        lines.extend(["Summary", "-" * 24, payload.summary_text.strip(), ""])

    if payload.keywords:
        lines.extend(["Keywords", "-" * 24, ", ".join(payload.keywords), ""])

    if payload.romanized_text:
        lines.extend(["Romanized Script", "-" * 24, payload.romanized_text.strip(), ""])

    if payload.translated_text:
        lines.extend(
            [
                f"Translation ({payload.translated_language or 'Target'})",
                "-" * 24,
                payload.translated_text.strip(),
                "",
            ]
        )

    return "\n".join(lines).encode("utf-8")


def _build_pdf_bytes(payload: ExportTranscriptRequest) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=LETTER, title=f"VoiceText AI - {payload.filename}")
    styles = getSampleStyleSheet()
    story = [
        Paragraph("VoiceText AI Transcript", styles["Title"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Source File:</b> {escape(payload.filename)}<br/>"
            f"<b>Language:</b> {escape(payload.detected_language_name or payload.detected_language or 'Auto')}<br/>"
            f"<b>Model:</b> {escape(payload.selected_model or 'N/A')}",
            styles["Normal"],
        ),
        Spacer(1, 14),
        Paragraph("Transcript", styles["Heading2"]),
        Paragraph(escape(payload.transcript_text.strip()).replace("\n", "<br/>"), styles["Normal"]),
    ]

    if payload.segments:
        story.extend([Spacer(1, 12), Paragraph("Segments", styles["Heading2"])])
        for seg in payload.segments:
            time_label = (
                f"[{seg.start:.1f}s - {seg.end:.1f}s] "
                if seg.start is not None and seg.end is not None
                else ""
            )
            speaker_label = f"<b>{escape(seg.speaker)}:</b> " if seg.speaker else ""
            story.append(
                Paragraph(f"{escape(time_label)}{speaker_label}{escape(seg.text)}", styles["Normal"])
            )

    if payload.summary_text:
        story.extend(
            [
                Spacer(1, 12),
                Paragraph("Summary", styles["Heading2"]),
                Paragraph(escape(payload.summary_text.strip()), styles["Normal"]),
            ]
        )

    if payload.keywords:
        story.extend(
            [
                Spacer(1, 12),
                Paragraph("Keywords", styles["Heading2"]),
                Paragraph(escape(", ".join(payload.keywords)), styles["Normal"]),
            ]
        )

    if payload.romanized_text:
        story.extend(
            [
                Spacer(1, 12),
                Paragraph("Romanized Script", styles["Heading2"]),
                Paragraph(escape(payload.romanized_text.strip()).replace("\n", "<br/>"), styles["Normal"]),
            ]
        )

    if payload.translated_text:
        story.extend(
            [
                Spacer(1, 12),
                Paragraph(
                    f"Translation ({escape(payload.translated_language or 'Target')})",
                    styles["Heading2"],
                ),
                Paragraph(escape(payload.translated_text.strip()).replace("\n", "<br/>"), styles["Normal"]),
            ]
        )

    doc.build(story)
    return buffer.getvalue()


def _build_docx_bytes(payload: ExportTranscriptRequest) -> bytes:
    document = Document()
    document.add_heading("VoiceText AI Transcript", level=1)
    document.add_paragraph(
        f"Source File: {payload.filename}\n"
        f"Language: {payload.detected_language_name or payload.detected_language or 'Auto'}\n"
        f"Model: {payload.selected_model or 'N/A'}"
    )

    document.add_heading("Transcript", level=2)
    document.add_paragraph(payload.transcript_text.strip())

    if payload.segments:
        document.add_heading("Segments", level=2)
        for seg in payload.segments:
            time_label = (
                f"[{seg.start:.1f}s - {seg.end:.1f}s] "
                if seg.start is not None and seg.end is not None
                else ""
            )
            speaker_label = f"{seg.speaker}: " if seg.speaker else ""
            document.add_paragraph(f"{time_label}{speaker_label}{seg.text}")

    if payload.summary_text:
        document.add_heading("Summary", level=2)
        document.add_paragraph(payload.summary_text.strip())

    if payload.keywords:
        document.add_heading("Keywords", level=2)
        document.add_paragraph(", ".join(payload.keywords))

    if payload.romanized_text:
        document.add_heading("Romanized Script", level=2)
        document.add_paragraph(payload.romanized_text.strip())

    if payload.translated_text:
        document.add_heading(
            f"Translation ({payload.translated_language or 'Target'})",
            level=2,
        )
        document.add_paragraph(payload.translated_text.strip())

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def generate_export_document(payload: ExportTranscriptRequest) -> Tuple[bytes, str, str]:
    """Generate TXT, PDF, or DOCX bytes along with MIME type and download filename."""
    stem = _safe_export_stem(payload.filename)
    fmt = payload.format.lower()

    if fmt == "pdf":
        return _build_pdf_bytes(payload), "application/pdf", f"{stem}-transcript.pdf"
    if fmt == "docx":
        return (
            _build_docx_bytes(payload),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{stem}-transcript.docx",
        )
    return _build_txt_bytes(payload), "text/plain; charset=utf-8", f"{stem}-transcript.txt"
