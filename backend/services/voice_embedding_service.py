"""SpeechBrain ECAPA-TDNN voice embedding extraction, audio quality validation, and encrypted storage."""

import base64
from dataclasses import dataclass
import gc
import hashlib
import io
import json
import logging
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple
import wave

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status

from config import Settings

logger = logging.getLogger("voicetext_ai.voice_id")

TARGET_SAMPLE_RATE = 16000


class VoiceModelUnavailableError(RuntimeError):
    """Raised when SpeechBrain / PyTorch speaker verification runtime is unavailable."""


class AudioQualityError(ValueError):
    """Raised when uploaded audio fails duration, energy, clipping, or SNR quality checks."""


@dataclass(frozen=True)
class DecodedPcmAudio:
    """Normalized mono float samples in [-1.0, 1.0] at TARGET_SAMPLE_RATE."""

    samples: List[float]
    sample_rate: int
    duration_seconds: float


@dataclass(frozen=True)
class AudioQualityMetrics:
    """Acoustic quality metrics computed before running speaker embedding extraction."""

    duration_seconds: float
    active_speech_seconds: float
    rms_level: float
    peak_level: float
    clipping_ratio: float
    snr_db: float
    quality_score: float
    is_overlapping_suspected: bool = False


@dataclass(frozen=True)
class ExtractedVoiceEmbedding:
    """Extracted L2-normalized speaker embedding vector with model metadata."""

    vector: List[float]
    model_name: str
    model_version: str
    sample_rate: int


class VoiceEmbeddingExtractor(Protocol):
    """Protocol implemented by SpeechBrain ECAPA-TDNN extractor (and injectable in tests)."""

    model_name: str
    model_version: str

    def extract_embedding(
        self,
        samples: Sequence[float],
        sample_rate: int = TARGET_SAMPLE_RATE,
    ) -> ExtractedVoiceEmbedding:
        """Compute an L2-normalized embedding from 16kHz mono float audio samples."""
        ...


def validate_voice_encryption_key_configured(settings: Settings) -> None:
    """Reject missing VOICE_EMBEDDING_KEY in production cleanly instead of falling back to SECRET_KEY."""
    dedicated_key = (settings.voice_embedding_key or "").strip()
    is_prod = (settings.app_env or "").strip().lower() == "production"
    if not dedicated_key or dedicated_key == "replace-with-voice-embedding-key":
        if is_prod:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "VOICE_EMBEDDING_KEY is not configured in production. "
                    "Configure VOICE_EMBEDDING_KEY on Render before enrolling or matching doctor voices."
                ),
            )


def derive_fernet_key(settings: Settings) -> bytes:
    """Derive a valid 32-byte URL-safe Fernet key from VOICE_EMBEDDING_KEY (dev fallback to SECRET_KEY only)."""
    validate_voice_encryption_key_configured(settings)
    dedicated_key = (settings.voice_embedding_key or "").strip()
    raw_secret = dedicated_key if dedicated_key else settings.secret_key
    digest = hashlib.sha256(f"voicetext-voiceprint-v1:{raw_secret}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_embedding(vector: Sequence[float], settings: Settings) -> str:
    """Serialize and encrypt a voiceprint vector at rest using Fernet (AES-128-CBC + HMAC)."""
    fernet = Fernet(derive_fernet_key(settings))
    payload = json.dumps([round(float(x), 7) for x in vector], separators=(",", ":")).encode("utf-8")
    return fernet.encrypt(payload).decode("utf-8")


def decrypt_embedding(encrypted_blob: str, settings: Settings) -> List[float]:
    """Decrypt a stored Fernet-encrypted voiceprint vector."""
    fernet = Fernet(derive_fernet_key(settings))
    try:
        raw = fernet.decrypt(encrypted_blob.encode("utf-8"))
        values = json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored doctor voiceprint could not be decrypted with the current server key.",
        ) from exc
    if not isinstance(values, list) or not values:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored doctor voiceprint payload is corrupted.",
        )
    return [float(x) for x in values]


def normalize_vector(vector: Sequence[float]) -> List[float]:
    """Return unit L2-normalized float vector."""
    norm = math.sqrt(sum(float(x) * float(x) for x in vector))
    if norm <= 1e-12:
        raise AudioQualityError("Voice embedding vector has zero norm and cannot be used.")
    return [float(x) / norm for x in vector]


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute exact cosine similarity in [-1.0, 1.0] between two embeddings."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(sum(float(b) * float(b) for b in vec_b))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    score = dot / (norm_a * norm_b)
    return max(-1.0, min(1.0, score))


def _resample_linear(samples: Sequence[float], src_rate: int, dst_rate: int = TARGET_SAMPLE_RATE) -> List[float]:
    """Resample mono float PCM using linear interpolation without heavy external runtime requirements."""
    if src_rate <= 0 or not samples:
        return list(samples)
    if src_rate == dst_rate:
        return list(samples)
    src_len = len(samples)
    dst_len = max(1, int(round(src_len * (dst_rate / float(src_rate)))))
    if src_len == 1:
        return [float(samples[0])] * dst_len
    ratio = (src_len - 1) / float(max(1, dst_len - 1))
    out: List[float] = []
    for i in range(dst_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        if idx + 1 < src_len:
            val = samples[idx] * (1.0 - frac) + samples[idx + 1] * frac
        else:
            val = samples[idx]
        out.append(float(val))
    return out


def _decode_wav_bytes(wav_bytes: bytes, target_rate: int = TARGET_SAMPLE_RATE) -> DecodedPcmAudio:
    """Decode uncompressed PCM WAV bytes using stdlib wave + struct cleanly."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            frame_count = wf.getnframes()
            raw_frames = wf.readframes(frame_count)
    except (wave.Error, EOFError, ValueError) as exc:
        raise AudioQualityError("Uploaded WAV file could not be parsed.") from exc

    if channels < 1 or framerate <= 0 or frame_count < 1:
        raise AudioQualityError("Audio recording contains no valid PCM frames.")

    if sampwidth == 2:
        total_ints = len(raw_frames) // 2
        ints = struct.unpack(f"<{total_ints}h", raw_frames[: total_ints * 2])
        mono = [
            sum(ints[i : i + channels]) / (channels * 32768.0)
            for i in range(0, len(ints), channels)
        ]
    elif sampwidth == 1:
        mono = [
            sum((raw_frames[i + c] - 128) for c in range(channels)) / (channels * 128.0)
            for i in range(0, len(raw_frames) - channels + 1, channels)
        ]
    elif sampwidth == 4:
        total_ints = len(raw_frames) // 4
        ints = struct.unpack(f"<{total_ints}i", raw_frames[: total_ints * 4])
        mono = [
            sum(ints[i : i + channels]) / (channels * 2147483648.0)
            for i in range(0, len(ints), channels)
        ]
    elif sampwidth == 3:
        mono = []
        step = 3 * channels
        for i in range(0, len(raw_frames) - step + 1, step):
            ch_sum = 0.0
            for c in range(channels):
                b0, b1, b2 = raw_frames[i + c * 3 : i + c * 3 + 3]
                val = b0 | (b1 << 8) | (b2 << 16)
                if val & 0x800000:
                    val -= 0x1000000
                ch_sum += val / 8388608.0
            mono.append(ch_sum / channels)
    else:
        raise AudioQualityError(f"Unsupported WAV sample width ({sampwidth * 8}-bit).")

    duration_seconds = frame_count / float(framerate)
    resampled = _resample_linear(mono, framerate, target_rate)
    return DecodedPcmAudio(
        samples=resampled,
        sample_rate=target_rate,
        duration_seconds=duration_seconds,
    )


def _convert_to_wav_with_ffmpeg(raw_bytes: bytes, source_ext: str) -> bytes:
    """Convert non-WAV audio streams to 16kHz mono PCM WAV via ffmpeg if installed."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioQualityError(
            f"Cannot decode '.{source_ext}' chunk for voice biometrics without ffmpeg on the server. "
            "Please upload WAV audio or enable 16kHz WAV capture."
        )
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / f"input.{source_ext}"
        dst = Path(tmpdir) / "converted.wav"
        src.write_bytes(raw_bytes)
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                str(TARGET_SAMPLE_RATE),
                "-sample_fmt",
                "s16",
                str(dst),
            ],
            capture_output=True,
            timeout=25,
            check=False,
        )
        if proc.returncode != 0 or not dst.exists():
            raise AudioQualityError(
                "Uploaded audio stream could not be decoded into PCM audio for speaker identification."
            )
        return dst.read_bytes()


def decode_audio_bytes_to_pcm(
    raw_bytes: bytes,
    extension: str,
    target_rate: int = TARGET_SAMPLE_RATE,
) -> DecodedPcmAudio:
    """Decode WAV natively or transcode compressed audio to 16kHz mono float PCM."""
    if not raw_bytes:
        raise AudioQualityError("Uploaded audio payload is empty.")
    ext = extension.strip().lower().lstrip(".")
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
        return _decode_wav_bytes(raw_bytes, target_rate=target_rate)
    if ext == "wav":
        return _decode_wav_bytes(raw_bytes, target_rate=target_rate)

    # Try soundfile directly for FLAC/OGG/WAV variants when installed in voice runtime
    try:
        import soundfile as sf  # type: ignore

        data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32", always_2d=True)
        mono = [float(sum(row) / len(row)) for row in data]
        duration_seconds = len(mono) / float(sr) if sr > 0 else 0.0
        if mono and sr > 0:
            return DecodedPcmAudio(
                samples=_resample_linear(mono, int(sr), target_rate),
                sample_rate=target_rate,
                duration_seconds=duration_seconds,
            )
    except Exception:  # noqa: BLE001
        pass

    wav_bytes = _convert_to_wav_with_ffmpeg(raw_bytes, ext or "webm")
    return _decode_wav_bytes(wav_bytes, target_rate=target_rate)


def slice_pcm_segment(
    decoded: DecodedPcmAudio,
    start_seconds: Optional[float],
    end_seconds: Optional[float],
) -> DecodedPcmAudio:
    """Slice a decoded PCM buffer to a [start_seconds, end_seconds] window."""
    if not decoded.samples or start_seconds is None or end_seconds is None:
        return DecodedPcmAudio(samples=[], sample_rate=decoded.sample_rate, duration_seconds=0.0)
    start_idx = max(0, int(round(start_seconds * decoded.sample_rate)))
    end_idx = min(len(decoded.samples), int(round(end_seconds * decoded.sample_rate)))
    if end_idx <= start_idx:
        return DecodedPcmAudio(samples=[], sample_rate=decoded.sample_rate, duration_seconds=0.0)
    sliced = decoded.samples[start_idx:end_idx]
    return DecodedPcmAudio(
        samples=sliced,
        sample_rate=decoded.sample_rate,
        duration_seconds=len(sliced) / float(decoded.sample_rate),
    )


def analyze_audio_quality(decoded: DecodedPcmAudio) -> AudioQualityMetrics:
    """Compute acoustic duration, RMS, clipping, active speech, SNR, and overlap heuristics."""
    samples = decoded.samples
    sr = max(1, decoded.sample_rate)
    if not samples:
        raise AudioQualityError("Recording contains no audio samples.")

    n = len(samples)
    sum_sq = 0.0
    peak = 0.0
    clipped = 0
    for s in samples:
        a = abs(s)
        sum_sq += s * s
        if a > peak:
            peak = a
        if a >= 0.99:
            clipped += 1

    rms = math.sqrt(sum_sq / n)
    clipping_ratio = clipped / float(n)

    frame_len = max(1, int(0.02 * sr))  # 20ms frames
    frame_rms_list: List[float] = []
    for i in range(0, n - frame_len + 1, frame_len):
        frame = samples[i : i + frame_len]
        f_rms = math.sqrt(sum(v * v for v in frame) / frame_len)
        frame_rms_list.append(f_rms)

    if not frame_rms_list:
        frame_rms_list = [rms]

    sorted_rms = sorted(frame_rms_list)
    noise_idx = max(0, min(len(sorted_rms) - 1, int(0.15 * len(sorted_rms))))
    speech_idx = max(0, min(len(sorted_rms) - 1, int(0.85 * len(sorted_rms))))
    noise_floor = max(1e-5, sorted_rms[noise_idx])
    speech_level = max(noise_floor, sorted_rms[speech_idx])
    snr_db = 20.0 * math.log10(speech_level / noise_floor)

    vad_threshold = max(0.008, noise_floor * 2.2)
    voiced_frames = [r for r in frame_rms_list if r >= vad_threshold]
    active_speech_seconds = len(voiced_frames) * 0.02

    # High variance across voiced zero-crossings / energy bursts can indicate noisy crosstalk
    if len(voiced_frames) >= 5:
        mean_v = sum(voiced_frames) / len(voiced_frames)
        std_v = math.sqrt(sum((v - mean_v) ** 2 for v in voiced_frames) / len(voiced_frames))
        cv = std_v / max(mean_v, 1e-6)
        is_overlapping_suspected = cv > 1.35 and snr_db < 10.0
    else:
        is_overlapping_suspected = False

    duration_score = min(1.0, active_speech_seconds / 8.0)
    snr_score = max(0.0, min(1.0, (snr_db - 4.0) / 18.0))
    clip_penalty = max(0.0, 1.0 - clipping_ratio * 5.0)
    quality_score = round(max(0.0, min(1.0, 0.45 * snr_score + 0.4 * duration_score + 0.15 * clip_penalty)), 3)

    return AudioQualityMetrics(
        duration_seconds=round(decoded.duration_seconds, 3),
        active_speech_seconds=round(active_speech_seconds, 3),
        rms_level=round(rms, 5),
        peak_level=round(peak, 5),
        clipping_ratio=round(clipping_ratio, 5),
        snr_db=round(snr_db, 2),
        quality_score=quality_score,
        is_overlapping_suspected=is_overlapping_suspected,
    )


def validate_enrollment_audio(
    decoded: DecodedPcmAudio,
    settings: Settings,
) -> AudioQualityMetrics:
    """Validate 10-15s doctor voice registration sample quality strictly."""
    metrics = analyze_audio_quality(decoded)
    min_sec = settings.voice_enrollment_min_seconds
    max_sec = settings.voice_enrollment_max_seconds

    if metrics.duration_seconds < min_sec:
        raise AudioQualityError(
            f"Voice sample is too short ({metrics.duration_seconds:.1f}s). "
            f"Please record between {min_sec:.0f} and {max_sec:.0f} seconds of clear speech."
        )
    if metrics.duration_seconds > max_sec + 0.5:
        raise AudioQualityError(
            f"Voice sample exceeds the {max_sec:.0f}-second enrollment limit ({metrics.duration_seconds:.1f}s)."
        )
    if metrics.rms_level < 0.005 or metrics.active_speech_seconds < max(3.0, min_sec * 0.3):
        raise AudioQualityError(
            "Voice sample is silent or contains insufficient continuous speech. Please speak clearly near your microphone."
        )
    if metrics.clipping_ratio > 0.12:
        raise AudioQualityError(
            "Microphone input is heavily distorted or clipped. Lower input gain and record again."
        )
    if metrics.snr_db < 5.0:
        raise AudioQualityError(
            f"Background noise is too high (estimated SNR {metrics.snr_db:.1f} dB). Please record in a quieter room."
        )
    return metrics


class SpeechBrainEcapaExtractor:
    """Thread-safe lazy-loading SpeechBrain ECAPA-TDNN speaker embedding extractor (zero fake fallbacks)."""

    _cached_classifier = None
    _cached_source: Optional[str] = None
    _last_load_error: Optional[str] = None
    _model_lock = threading.Lock()

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.effective_speechbrain_model_source
        self.model_version = "ecapa-voxceleb-v1"
        self.savedir = self._resolve_savedir(settings)

    @staticmethod
    def _is_cache_complete(savedir: Path) -> bool:
        """Return True when real readable model config and weights exist (not broken symlinks)."""
        return (savedir / "hyperparams.yaml").is_file() and (
            (savedir / "embedding_model.ckpt").is_file() or any(p.is_file() for p in savedir.glob("*.ckpt"))
        )

    @classmethod
    def _resolve_savedir(cls, settings: Settings) -> Path:
        backend_dir = Path(__file__).resolve().parent.parent
        raw = Path(settings.speechbrain_savedir)
        configured = raw if raw.is_absolute() else (backend_dir / raw).resolve()

        candidates = [
            configured,
            (backend_dir / "pretrained_models" / "spkrec-ecapa-voxceleb").resolve(),
            (backend_dir.parent / "pretrained_models" / "spkrec-ecapa-voxceleb").resolve(),
        ]
        for candidate in candidates:
            if cls._is_cache_complete(candidate):
                return candidate
        return configured

    @staticmethod
    def is_torch_available() -> bool:
        try:
            import torch  # noqa: F401
            return True
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def is_speechbrain_available() -> bool:
        try:
            try:
                from speechbrain.inference.speaker import EncoderClassifier  # noqa: F401
            except ImportError:
                from speechbrain.pretrained import EncoderClassifier  # type: ignore  # noqa: F401
            return True
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def get_runtime_diagnostics(cls, settings: Settings) -> Dict[str, Any]:
        """Inspect voice AI runtime and cache state without triggering model downloads."""
        torch_ok = cls.is_torch_available()
        sb_ok = cls.is_speechbrain_available()
        model_source = settings.effective_speechbrain_model_source
        savedir = cls._resolve_savedir(settings)
        cache_ready = cls._is_cache_complete(savedir)
        loaded = cls._cached_classifier is not None and cls._cached_source == model_source
        return {
            "pytorch_available": torch_ok,
            "speechbrain_available": sb_ok,
            "voice_model_loaded": loaded,
            "voice_model_cache_ready": cache_ready,
            "voice_model_source": model_source,
            "last_load_error": cls._last_load_error,
        }

    def _load_classifier(self):
        with SpeechBrainEcapaExtractor._model_lock:
            if (
                SpeechBrainEcapaExtractor._cached_classifier is not None
                and SpeechBrainEcapaExtractor._cached_source == self.model_name
            ):
                return SpeechBrainEcapaExtractor._cached_classifier

            try:
                import torch
            except Exception as exc:  # noqa: BLE001
                err = f"PyTorch unavailable ({type(exc).__name__})."
                SpeechBrainEcapaExtractor._last_load_error = err
                raise VoiceModelUnavailableError(
                    "PyTorch is not installed in this backend environment. "
                    "Install CPU PyTorch and requirements-voice.txt to enable SpeechBrain ECAPA-TDNN speaker verification."
                ) from exc

            try:
                import torchaudio  # noqa: F401
                if not hasattr(torchaudio, "list_audio_backends"):
                    # Compatibility shim only if torchaudio >=2.9 is installed unintentionally
                    torchaudio.list_audio_backends = lambda: ["soundfile"]  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

            try:
                try:
                    from speechbrain.inference.speaker import EncoderClassifier
                except ImportError:
                    from speechbrain.pretrained import EncoderClassifier  # type: ignore
            except Exception as exc:  # noqa: BLE001
                err = f"SpeechBrain unavailable ({type(exc).__name__})."
                SpeechBrainEcapaExtractor._last_load_error = err
                raise VoiceModelUnavailableError(
                    "SpeechBrain is not installed in this backend environment. "
                    "Install requirements-voice.txt to enable SpeechBrain ECAPA-TDNN speaker verification."
                ) from exc

            try:
                torch.set_num_threads(1)
            except Exception:  # noqa: BLE001
                pass

            try:
                try:
                    from speechbrain.utils.fetching import LocalStrategy
                    from_hparams_kwargs: Dict[str, Any] = {"local_strategy": LocalStrategy.COPY}
                except Exception:  # noqa: BLE001
                    from_hparams_kwargs = {}

                try:
                    self.savedir.mkdir(parents=True, exist_ok=True)
                except OSError:
                    self.savedir = Path(tempfile.gettempdir()) / "voicetext_speechbrain_cache"
                    self.savedir.mkdir(parents=True, exist_ok=True)

                classifier = EncoderClassifier.from_hparams(
                    source=self.model_name,
                    savedir=str(self.savedir),
                    run_opts={"device": "cpu"},
                    **from_hparams_kwargs,
                )
                classifier.eval()
                gc.collect()
            except Exception as exc:  # noqa: BLE001
                safe_msg = str(exc).replace("\n", " ")[:180]
                err = f"{type(exc).__name__}: {safe_msg}" if safe_msg else type(exc).__name__
                SpeechBrainEcapaExtractor._last_load_error = err
                logger.warning("Failed to initialize SpeechBrain model '%s': %s", self.model_name, err)
                raise VoiceModelUnavailableError(
                    f"Unable to load SpeechBrain model '{self.model_name}' ({err}). "
                    "Verify HuggingFace access, compatible torch/torchaudio/huggingface_hub pins, and CPU RAM capacity."
                ) from exc

            SpeechBrainEcapaExtractor._cached_classifier = classifier
            SpeechBrainEcapaExtractor._cached_source = self.model_name
            SpeechBrainEcapaExtractor._last_load_error = None
            logger.info("SpeechBrain ECAPA-TDNN initialized cleanly on CPU | savedir=%s", self.savedir)
            return classifier

    def is_available(self) -> bool:
        """Return True if PyTorch and SpeechBrain runtime packages are importable."""
        return self.is_torch_available() and self.is_speechbrain_available()

    def extract_embedding(
        self,
        samples: Sequence[float],
        sample_rate: int = TARGET_SAMPLE_RATE,
    ) -> ExtractedVoiceEmbedding:
        """Run CPU SpeechBrain ECAPA-TDNN inference in memory-bounded 4s windows and L2-normalize."""
        try:
            import torch
        except Exception as exc:  # noqa: BLE001
            raise VoiceModelUnavailableError(
                "PyTorch is not installed in this backend environment. "
                "Install requirements-voice.txt to enable SpeechBrain speaker verification."
            ) from exc

        classifier = self._load_classifier()
        if sample_rate != TARGET_SAMPLE_RATE:
            samples = _resample_linear(samples, sample_rate, TARGET_SAMPLE_RATE)
        if not samples:
            raise AudioQualityError("Empty audio buffer passed to voice embedding extractor.")

        window_samples = TARGET_SAMPLE_RATE * 4  # 4s windows keep peak ECAPA activation RAM low on Render
        step_samples = TARGET_SAMPLE_RATE * 3
        chunks: List[Sequence[float]] = []
        if len(samples) <= window_samples:
            chunks.append(samples)
        else:
            pos = 0
            while pos < len(samples):
                end = min(len(samples), pos + window_samples)
                seg = samples[pos:end]
                if len(seg) >= TARGET_SAMPLE_RATE:
                    chunks.append(seg)
                if end >= len(samples):
                    break
                pos += step_samples

        try:
            vectors: List[List[float]] = []
            with torch.inference_mode():
                for chunk in chunks:
                    tensor = torch.tensor(list(chunk), dtype=torch.float32).unsqueeze(0)
                    emb = classifier.encode_batch(tensor)
                    flat = emb.squeeze().detach().cpu().tolist()
                    if isinstance(flat, float):
                        flat = [flat]
                    vectors.append(normalize_vector([float(v) for v in flat]))
            del chunks
            gc.collect()
        except Exception as exc:  # noqa: BLE001
            logger.warning("SpeechBrain encode_batch failed: %s", type(exc).__name__)
            raise VoiceModelUnavailableError(
                f"SpeechBrain speaker inference failed ({type(exc).__name__})."
            ) from exc

        if len(vectors) == 1:
            averaged = vectors[0]
        else:
            dim = len(vectors[0])
            averaged = [sum(vec[i] for vec in vectors) / float(len(vectors)) for i in range(dim)]
        normalized = normalize_vector(averaged)
        return ExtractedVoiceEmbedding(
            vector=normalized,
            model_name=self.model_name,
            model_version=self.model_version,
            sample_rate=TARGET_SAMPLE_RATE,
        )


VoiceExtractorFactory = Callable[[Settings], VoiceEmbeddingExtractor]


def get_voice_embedding_extractor(settings: Settings) -> VoiceEmbeddingExtractor:
    """FastAPI dependency returning the configured SpeechBrain ECAPA-TDNN extractor."""
    return SpeechBrainEcapaExtractor(settings)
