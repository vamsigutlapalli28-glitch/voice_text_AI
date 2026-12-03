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

from fastapi import HTTPException, status

from schemas.advanced import ExportTranscriptRequest
from schemas.multilingual import ConversationDetailResponse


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


def _format_subtitle_time(seconds: float, *, vtt: bool = False) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hours = total_ms // 3600000
    minutes = (total_ms % 3600000) // 60000
    secs = (total_ms % 60000) // 1000
    millis = total_ms % 1000
    sep = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{millis:03d}"


def _pick_segment_translation(seg, preferred_target: str) -> str:
    for tr in seg.translations or []:
        if tr.target_language == preferred_target and tr.translated_text:
            return tr.translated_text
    if seg.translations:
        return seg.translations[0].translated_text or ""
    return ""


def _build_conversation_txt(detail: ConversationDetailResponse) -> bytes:
    lines = [
        f"VoiceText AI Multilingual Conversation: {detail.title}",
        f"Source Audio: {detail.source_filename}",
        f"Speakers Detected: {detail.speaker_count}",
        f"Target Translation Language: {detail.target_language}",
        "=" * 60,
        "",
    ]
    for seg in detail.segments:
        time_part = (
            f"[{seg.start_time:.2f}s - {seg.end_time:.2f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        lang_part = f" ({seg.detected_language_name or seg.detected_language})" if seg.detected_language else ""
        lines.append(f"{time_part}{seg.speaker_display_name}{lang_part}:")
        lines.append(f"  Original: {seg.original_text}")
        if getattr(seg, "romanized_text", None):
            lines.append(f"  Romanized: {seg.romanized_text}")
        tr_text = _pick_segment_translation(seg, detail.target_language)
        if tr_text:
            lines.append(f"  Translation ({detail.target_language}): {tr_text}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def _build_conversation_pdf(detail: ConversationDetailResponse) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=LETTER, title=f"VoiceText AI - {detail.title}")
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"VoiceText AI Conversation: {escape(detail.title)}", styles["Title"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Source Audio:</b> {escape(detail.source_filename)}<br/>"
            f"<b>Speakers Detected:</b> {detail.speaker_count}<br/>"
            f"<b>Target Language:</b> {escape(detail.target_language)}",
            styles["Normal"],
        ),
        Spacer(1, 14),
        Paragraph("Chronological Speaker Transcript", styles["Heading2"]),
        Spacer(1, 6),
    ]
    for seg in detail.segments:
        time_part = (
            f"[{seg.start_time:.2f}s - {seg.end_time:.2f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        lang_part = (
            f" ({escape(seg.detected_language_name or seg.detected_language)})"
            if seg.detected_language
            else ""
        )
        story.append(
            Paragraph(
                f"<b>{escape(time_part)}{escape(seg.speaker_display_name)}</b>{lang_part}",
                styles["Normal"],
            )
        )
        story.append(Paragraph(escape(seg.original_text).replace("\n", "<br/>"), styles["Normal"]))
        if getattr(seg, "romanized_text", None):
            story.append(
                Paragraph(
                    f"<i>Romanized: {escape(seg.romanized_text)}</i>",
                    styles["Normal"],
                )
            )
        tr_text = _pick_segment_translation(seg, detail.target_language)
        if tr_text:
            story.append(
                Paragraph(
                    f"<i>Translation ({escape(detail.target_language)}): {escape(tr_text)}</i>",
                    styles["Normal"],
                )
            )
        story.append(Spacer(1, 8))

    doc.build(story)
    return buffer.getvalue()


def _build_conversation_docx(detail: ConversationDetailResponse) -> bytes:
    document = Document()
    document.add_heading(f"VoiceText AI Conversation: {detail.title}", level=1)
    document.add_paragraph(
        f"Source Audio: {detail.source_filename}\n"
        f"Speakers Detected: {detail.speaker_count}\n"
        f"Target Translation Language: {detail.target_language}"
    )
    document.add_heading("Chronological Speaker Transcript", level=2)
    for seg in detail.segments:
        time_part = (
            f"[{seg.start_time:.2f}s - {seg.end_time:.2f}s] "
            if seg.start_time is not None and seg.end_time is not None
            else ""
        )
        lang_part = f" ({seg.detected_language_name or seg.detected_language})" if seg.detected_language else ""
        p = document.add_paragraph()
        run = p.add_run(f"{time_part}{seg.speaker_display_name}{lang_part}\n")
        run.bold = True
        p.add_run(f"Original: {seg.original_text}")
        if getattr(seg, "romanized_text", None):
            p.add_run(f"\nRomanized: {seg.romanized_text}")
        tr_text = _pick_segment_translation(seg, detail.target_language)
        if tr_text:
            p.add_run(f"\nTranslation ({detail.target_language}): {tr_text}")

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _build_conversation_subtitles(detail: ConversationDetailResponse, *, vtt: bool = False) -> bytes:
    timed = [
        seg
        for seg in detail.segments
        if seg.start_time is not None and seg.end_time is not None and seg.end_time > seg.start_time
    ]
    if not timed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subtitle export (SRT/VTT) requires segment timestamps, which are unavailable for this recording.",
        )

    lines = ["WEBVTT", ""] if vtt else []
    for idx, seg in enumerate(timed, start=1):
        start_str = _format_subtitle_time(seg.start_time, vtt=vtt)
        end_str = _format_subtitle_time(seg.end_time, vtt=vtt)
        if not vtt:
            lines.append(str(idx))
        lines.append(f"{start_str} --> {end_str}")
        lines.append(f"[{seg.speaker_display_name}] {seg.original_text}")
        tr_text = _pick_segment_translation(seg, detail.target_language)
        if tr_text and tr_text.strip() != seg.original_text.strip():
            lines.append(tr_text.strip())
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def generate_conversation_export_document(
    detail: ConversationDetailResponse,
    fmt: str,
) -> Tuple[bytes, str, str]:
    """Export a multi-speaker multilingual conversation as TXT, PDF, DOCX, SRT, or VTT."""
    stem = _safe_export_stem(detail.title or detail.source_filename)
    cleaned_fmt = (fmt or "txt").strip().lower()

    if cleaned_fmt == "pdf":
        return _build_conversation_pdf(detail), "application/pdf", f"{stem}-conversation.pdf"
    if cleaned_fmt == "docx":
        return (
            _build_conversation_docx(detail),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{stem}-conversation.docx",
        )
    if cleaned_fmt == "srt":
        return _build_conversation_subtitles(detail, vtt=False), "application/x-subrip; charset=utf-8", f"{stem}.srt"
    if cleaned_fmt == "vtt":
        return _build_conversation_subtitles(detail, vtt=True), "text/vtt; charset=utf-8", f"{stem}.vtt"
    return _build_conversation_txt(detail), "text/plain; charset=utf-8", f"{stem}-conversation.txt"
