"""Language catalog service for multilingual online AI speech recognition."""

from typing import List, Optional

from schemas.common import LanguageItem

SUPPORTED_LANGUAGES: List[LanguageItem] = [
    LanguageItem(
        code="en",
        name="English",
        native_name="English",
        region="Global",
        notes="Broad coverage across accents; clarity depends on background noise.",
    ),
    LanguageItem(
        code="te",
        name="Telugu",
        native_name="తెలుగు",
        region="India",
        notes="Supported via online AI transcription; accuracy may vary with regional dialects or code-mixing.",
    ),
    LanguageItem(
        code="hi",
        name="Hindi",
        native_name="हिन्दी",
        region="India",
        notes="Supported via online AI transcription; mixed Hindi-English speech may affect script consistency.",
    ),
    LanguageItem(
        code="ta",
        name="Tamil",
        native_name="தமிழ்",
        region="India",
        notes="Supported via online AI transcription; accuracy varies with speaking pace and audio clarity.",
    ),
    LanguageItem(
        code="kn",
        name="Kannada",
        native_name="ಕನ್ನಡ",
        region="India",
        notes="Supported via online AI transcription; clearer studio/mic audio improves recognition.",
    ),
    LanguageItem(
        code="ml",
        name="Malayalam",
        native_name="മലയാളം",
        region="India",
        notes="Supported via online AI transcription; accuracy depends on dialect and recording quality.",
    ),
    LanguageItem(
        code="bn",
        name="Bengali",
        native_name="বাংলা",
        region="India / Bangladesh",
        notes="Supported via online AI transcription; dialectal variations may affect accuracy.",
    ),
    LanguageItem(
        code="mr",
        name="Marathi",
        native_name="मराठी",
        region="India",
        notes="Supported via online AI transcription; accuracy varies with background noise and vocabulary.",
    ),
    LanguageItem(
        code="gu",
        name="Gujarati",
        native_name="ગુજરાતી",
        region="India",
    ),
    LanguageItem(
        code="pa",
        name="Punjabi",
        native_name="ਪੰਜਾਬੀ",
        region="India / Pakistan",
    ),
    LanguageItem(
        code="ur",
        name="Urdu",
        native_name="اردو",
        region="South Asia",
    ),
    LanguageItem(
        code="es",
        name="Spanish",
        native_name="Español",
        region="Global",
    ),
    LanguageItem(
        code="fr",
        name="French",
        native_name="Français",
        region="Global",
    ),
    LanguageItem(
        code="de",
        name="German",
        native_name="Deutsch",
        region="Europe",
    ),
    LanguageItem(
        code="pt",
        name="Portuguese",
        native_name="Português",
        region="Global",
    ),
    LanguageItem(
        code="ar",
        name="Arabic",
        native_name="العربية",
        region="Middle East & North Africa",
    ),
    LanguageItem(
        code="ja",
        name="Japanese",
        native_name="日本語",
        region="East Asia",
    ),
    LanguageItem(
        code="ko",
        name="Korean",
        native_name="한국어",
        region="East Asia",
    ),
    LanguageItem(
        code="zh",
        name="Chinese (Mandarin)",
        native_name="中文",
        region="East Asia",
    ),
]

LANGUAGE_DISCLAIMER = (
    "Recognition quality depends on audio clarity, microphone quality, speaking speed, "
    "code-switching, and model coverage for each language. Supplying an explicit ISO-639-1 "
    "language code improves accuracy and latency when the spoken language is known."
)


def list_supported_languages() -> List[LanguageItem]:
    """Return the supported multilingual transcription catalog."""
    return SUPPORTED_LANGUAGES


def get_language_by_code(code: str) -> Optional[LanguageItem]:
    """Look up a supported language by its ISO-639-1 code."""
    normalized = (code or "").strip().lower()
    for item in SUPPORTED_LANGUAGES:
        if item.code == normalized:
            return item
    return None


def resolve_language_metadata(value: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """
    Resolve a language code or full name into (iso_code, display_name).

    Returns (None, None) when value is empty or 'auto'.
    """
    if not value:
        return None, None
    normalized = value.strip().lower()
    if normalized.endswith("-roman"):
        normalized = normalized[:-6].strip()
    if normalized.endswith("(roman)"):
        normalized = normalized[:-7].strip()
    if not normalized or normalized == "auto":
        return None, None

    for item in SUPPORTED_LANGUAGES:
        if item.code == normalized or item.name.lower() == normalized:
            return item.code, item.name

    # Preserve unknown ISO code if model detected a language outside our featured list
    return normalized, normalized.upper() if len(normalized) <= 3 else normalized.title()

