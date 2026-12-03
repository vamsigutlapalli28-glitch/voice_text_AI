"""Independent online phonetic transliteration service for Indian languages via Google Gemini."""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel

from config import Settings
from schemas.transliteration import TransliterationLanguageItem, TransliterationResponse
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_json,
)

ROMANIZATION_LANGUAGE_SPECS: Dict[str, Dict[str, str]] = {
    "te": {
        "code": "te",
        "roman_code": "te-roman",
        "name": "Telugu",
        "native_name": "తెలుగు",
        "roman_label": "Telugu (Roman)",
        "rules": (
            "Preserve Telugu vowel endings (-u, -a, -i, -e, -o), doubled consonants (nn, kk, tt, pp), "
            "and readable spoken phonetics without diacritics (e.g., 'నేను బాగున్నాను' -> 'Nenu bagunnanu')."
        ),
    },
    "hi": {
        "code": "hi",
        "roman_code": "hi-roman",
        "name": "Hindi",
        "native_name": "हिन्दी",
        "roman_label": "Hindi (Roman)",
        "rules": (
            "Apply natural spoken Hindi schwa deletion (e.g., 'नमस्ते' -> 'Namaste', 'भारत' -> 'Bharat', "
            "'मैं ठीक हूँ' -> 'Main theek hoon'), preserving nasalization and readable Latin spelling."
        ),
    },
    "ta": {
        "code": "ta",
        "roman_code": "ta-roman",
        "name": "Tamil",
        "native_name": "தமிழ்",
        "roman_label": "Tamil (Roman)",
        "rules": (
            "Follow natural Tamil spoken voicing and phonetics (e.g., 'வணக்கம்' -> 'Vanakkam', "
            "'நன்றி' -> 'Nandri', 'நான் நலமாக இருக்கிறேன்' -> 'Naan nalamaaga irukkiren')."
        ),
    },
    "kn": {
        "code": "kn",
        "roman_code": "kn-roman",
        "name": "Kannada",
        "native_name": "ಕನ್ನಡ",
        "roman_label": "Kannada (Roman)",
        "rules": (
            "Preserve Kannada vowel endings and consonant gemination clearly without diacritics "
            "(e.g., 'ನಮಸ್ಕಾರ, ನಾನು ಚೆನ್ನಾಗಿದ್ದೇನೆ' -> 'Namaskara, nanu chennagiddene')."
        ),
    },
    "ml": {
        "code": "ml",
        "roman_code": "ml-roman",
        "name": "Malayalam",
        "native_name": "മലയാളം",
        "roman_label": "Malayalam (Roman)",
        "rules": (
            "Follow natural Malayalam spoken phonetics including chillu consonants and 'zh' "
            "(e.g., 'നമസ്കാരം, എനിക്ക് സുഖമാണ്' -> 'Namaskaram, enikku sukhamanu')."
        ),
    },
    "bn": {
        "code": "bn",
        "roman_code": "bn-roman",
        "name": "Bengali",
        "native_name": "বাংলা",
        "roman_label": "Bengali (Roman)",
        "rules": (
            "Apply natural Bengali pronunciation including rounded 'o' vowels and 'sh' sounds "
            "(e.g., 'আমি ভালো আছি' -> 'Ami bhalo achi')."
        ),
    },
    "mr": {
        "code": "mr",
        "roman_code": "mr-roman",
        "name": "Marathi",
        "native_name": "मराठी",
        "roman_label": "Marathi (Roman)",
        "rules": (
            "Apply Marathi schwa deletion and natural spoken phonetics "
            "(e.g., 'मी ठीक आहे' -> 'Mi thik ahe', 'धन्यवाद' -> 'Dhanyavad')."
        ),
    },
    "gu": {
        "code": "gu",
        "roman_code": "gu-roman",
        "name": "Gujarati",
        "native_name": "ગુજરાતી",
        "roman_label": "Gujarati (Roman)",
        "rules": (
            "Apply Gujarati schwa deletion and natural spoken phonetics "
            "(e.g., 'કેમ છો, હું મજામાં છું' -> 'Kem cho, hu majama chu')."
        ),
    },
}

_LANGUAGE_ALIASES: Dict[str, str] = {}
for _code, _spec in ROMANIZATION_LANGUAGE_SPECS.items():
    _LANGUAGE_ALIASES[_code] = _code
    _LANGUAGE_ALIASES[_spec["roman_code"]] = _code
    _LANGUAGE_ALIASES[_spec["name"].lower()] = _code
    _LANGUAGE_ALIASES[_spec["roman_label"].lower()] = _code


class _GeminiTransliterationSchema(BaseModel):
    romanized_text: str


def list_romanization_languages() -> List[TransliterationLanguageItem]:
    """Return the supported Indian languages for Romanized transliteration."""
    return [
        TransliterationLanguageItem(
            code=spec["code"],
            roman_code=spec["roman_code"],
            name=spec["name"],
            native_name=spec["native_name"],
            roman_label=spec["roman_label"],
        )
        for spec in ROMANIZATION_LANGUAGE_SPECS.values()
    ]


def resolve_transliteration_language(language_input: str) -> Dict[str, str]:
    """Resolve code or name to a supported Indian transliteration spec, or raise HTTP 400."""
    normalized = (language_input or "").strip().lower()
    canonical = _LANGUAGE_ALIASES.get(normalized)
    if not canonical:
        supported = ", ".join(
            f"{spec['name']} ({spec['code']})" for spec in ROMANIZATION_LANGUAGE_SPECS.values()
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Romanized transliteration is not supported for '{language_input}'. "
                f"Supported languages: {supported}."
            ),
        )
    return ROMANIZATION_LANGUAGE_SPECS[canonical]


def transliterate_to_roman(
    text: str,
    language: str,
    settings: Settings,
    transcription_id: Optional[int] = None,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> TransliterationResponse:
    """
    Convert Indian script text into readable Latin/Roman letters without translating meaning.

    Independent from transcription and translation services.
    """
    spec = resolve_transliteration_language(language)
    system_instruction = (
        f"You are an expert phonetic transliterator for {spec['name']} ({spec['native_name']}). "
        "Convert the user's input text into natural, readable Roman/Latin letters.\n"
        "STRICT RULES:\n"
        "1. NEVER translate the meaning into English. Keep the exact original spoken words in Latin letters.\n"
        f"2. Follow {spec['name']} rules: {spec['rules']}\n"
        "3. Preserve all speaker labels (e.g. 'Speaker 1:', 'Speaker 2:'), punctuation, numbers, line breaks, and any already-English/Latin words verbatim.\n"
        "4. Respond strictly as a JSON object with a single key \"romanized_text\"."
    )

    model_used = settings.effective_text_model
    parsed = generate_gemini_json(
        settings=settings,
        model=model_used,
        system_instruction=system_instruction,
        user_prompt=text,
        response_schema=_GeminiTransliterationSchema,
        temperature=0.1,
        operation="transliteration",
        client_factory=client_factory,
    )

    romanized = str(parsed.get("romanized_text") or "").strip()
    if not romanized:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI transliteration returned empty text.",
        )

    return TransliterationResponse(
        transcription_id=transcription_id,
        language_code=spec["code"],
        language_name=spec["name"],
        native_name=spec["native_name"],
        original_text=text,
        romanized_text=romanized,
        model_used=model_used,
        created_at=datetime.now(timezone.utc),
    )
