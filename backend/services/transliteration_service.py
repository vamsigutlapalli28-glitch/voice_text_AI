"""Independent online phonetic transliteration service for Indian languages."""

from datetime import datetime, timezone
import json
import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException, status
import openai
from openai import OpenAI

from config import Settings
from schemas.transliteration import TransliterationLanguageItem, TransliterationResponse

logger = logging.getLogger("voicetext_ai.transliteration")

TranslitClientFactory = Callable[[Settings], OpenAI]


def create_transliteration_openai_client(settings: Settings) -> OpenAI:
    """Instantiate an independent OpenAI client for transliteration requests."""
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=float(settings.openai_timeout_seconds),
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
    client_factory: TranslitClientFactory = create_transliteration_openai_client,
) -> TransliterationResponse:
    """
    Convert Indian script text into readable Latin/Roman letters without translating meaning.

    Independent from transcription and translation services.
    """
    spec = resolve_transliteration_language(language)

    if not settings.openai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OpenAI API key is not configured on the backend. Online transliteration requires OPENAI_API_KEY.",
        )

    system_prompt = (
        f"You are an expert phonetic transliterator for {spec['name']} ({spec['native_name']}). "
        "Convert the user's input text into natural, readable Roman/Latin letters.\n"
        "STRICT RULES:\n"
        "1. NEVER translate the meaning into English. Keep the exact original spoken words in Latin letters.\n"
        f"2. Follow {spec['name']} rules: {spec['rules']}\n"
        "3. Preserve all punctuation, numbers, line breaks, and any already-English/Latin words verbatim.\n"
        "4. Respond strictly as a JSON object with a single key \"romanized_text\"."
    )

    client = client_factory(settings)
    try:
        completion = client.chat.completions.create(
            model=settings.openai_chat_model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        )
    except openai.AuthenticationError as exc:
        logger.error("OpenAI authentication failed during transliteration.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream AI provider rejected the configured API credentials.",
        ) from exc
    except openai.RateLimitError as exc:
        logger.warning("OpenAI rate limit reached during transliteration.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Online AI transliteration rate limit reached. Please try again shortly.",
        ) from exc
    except openai.APITimeoutError as exc:
        logger.warning("OpenAI transliteration request timed out.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Online AI transliteration request timed out.",
        ) from exc
    except openai.APIConnectionError as exc:
        logger.error("Could not connect to OpenAI API during transliteration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach the online AI transliteration provider.",
        ) from exc
    except openai.APIError as exc:
        logger.error("OpenAI API error during transliteration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream online AI transliteration service error.",
        ) from exc

    choices: Any = getattr(completion, "choices", None) or []
    if not choices:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online AI transliteration provider returned an empty response.",
        )

    raw_content = (getattr(choices[0].message, "content", "") or "").strip()
    try:
        parsed = json.loads(raw_content)
        romanized = str(parsed.get("romanized_text") or "").strip()
    except (json.JSONDecodeError, AttributeError) as exc:
        logger.warning("Transliteration returned non-JSON payload: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online AI transliteration returned an invalid structured response.",
        ) from exc

    if not romanized:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online AI transliteration returned empty text.",
        )

    return TransliterationResponse(
        transcription_id=transcription_id,
        language_code=spec["code"],
        language_name=spec["name"],
        native_name=spec["native_name"],
        original_text=text,
        romanized_text=romanized,
        model_used=settings.openai_chat_model,
        created_at=datetime.now(timezone.utc),
    )
