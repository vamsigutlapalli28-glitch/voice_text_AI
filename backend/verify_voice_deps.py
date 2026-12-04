"""Build-time verification (and optional VoxCeleb model pre-fetch) for Render."""

import os
from pathlib import Path
import sys


def verify_voice_runtime() -> int:
    prefetch = "--prefetch-model" in sys.argv[1:]
    print(f"Python runtime: {sys.version.split()[0]}")
    if sys.version_info >= (3, 14) or sys.version_info < (3, 11):
        print(
            f"ERROR: Unsupported Python version {sys.version.split()[0]} for PyTorch + SpeechBrain. "
            "Configure PYTHON_VERSION=3.12.11 or .python-version=3.12.11.",
            file=sys.stderr,
        )
        return 1

    try:
        import torch
        import torchaudio
        import huggingface_hub
        import numpy
        import scipy
        import soundfile
        import speechbrain
        from speechbrain.inference.speaker import EncoderClassifier
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: Missing or incompatible voice ML dependency: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if getattr(torch.version, "cuda", None):
        print(f"WARNING: CUDA build detected ({torch.version.cuda}); CPU-only wheels are preferred on Render.")

    print(
        "Voice ID build verification PASSED | "
        f"torch={torch.__version__} | torchaudio={torchaudio.__version__} | "
        f"speechbrain={speechbrain.__version__} | huggingface_hub={huggingface_hub.__version__} | "
        f"numpy={numpy.__version__} | scipy={scipy.__version__} | soundfile={soundfile.__version__}"
    )

    if prefetch:
        source = os.environ.get("SPEECHBRAIN_MODEL_SOURCE", "speechbrain/spkrec-ecapa-voxceleb").strip()
        if source == "speechbrain/spkrec-ecapa-tdnn":
            source = "speechbrain/spkrec-ecapa-voxceleb"
        savedir = Path(os.environ.get("SPEECHBRAIN_SAVEDIR", "pretrained_models/spkrec-ecapa-voxceleb"))
        savedir.mkdir(parents=True, exist_ok=True)
        print(f"Pre-fetching SpeechBrain model '{source}' into '{savedir}'...")
        EncoderClassifier.from_hparams(
            source=source,
            savedir=str(savedir),
            run_opts={"device": "cpu"},
        )
        print("SpeechBrain VoxCeleb weights cached successfully.")

    return 0


if __name__ == "__main__":
    raise SystemExit(verify_voice_runtime())
