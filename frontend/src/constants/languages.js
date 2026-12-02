export const DEFAULT_GEMINI_MODEL = 'gemini-3.5-transcribe';

export const GEMINI_MODEL_OPTIONS = [
  { value: 'gemini-3.5-transcribe', label: 'gemini-3.5-transcribe (Recommended • Dedicated Speech-to-Text)' },
  { value: 'gemini-3.8-flash', label: 'gemini-3.8-flash (Multimodal Audio & Fast Reasoning)' },
];

const SUPPORTED_GEMINI_SET = new Set(GEMINI_MODEL_OPTIONS.map((item) => item.value));

export function normalizeGeminiModel(model) {
  if (model && SUPPORTED_GEMINI_SET.has(model)) {
    return model;
  }
  return DEFAULT_GEMINI_MODEL;
}

export const INDIAN_SCRIPT_LANGUAGES = [
  { code: 'te', romanCode: 'te-roman', name: 'Telugu', nativeName: 'తెలుగు' },
  { code: 'hi', romanCode: 'hi-roman', name: 'Hindi', nativeName: 'हिन्दी' },
  { code: 'ta', romanCode: 'ta-roman', name: 'Tamil', nativeName: 'தமிழ்' },
  { code: 'kn', romanCode: 'kn-roman', name: 'Kannada', nativeName: 'ಕನ್ನಡ' },
  { code: 'ml', romanCode: 'ml-roman', name: 'Malayalam', nativeName: 'മലയാളം' },
  { code: 'bn', romanCode: 'bn-roman', name: 'Bengali', nativeName: 'বাংলা' },
  { code: 'mr', romanCode: 'mr-roman', name: 'Marathi', nativeName: 'मराठी' },
  { code: 'gu', romanCode: 'gu-roman', name: 'Gujarati', nativeName: 'ગુજરાતી' },
];

export const INDIAN_CODES_SET = new Set(INDIAN_SCRIPT_LANGUAGES.map((item) => item.code));

export function isRomanLanguageChoice(value) {
  return typeof value === 'string' && value.toLowerCase().endsWith('-roman');
}

export function stripRomanSuffix(value) {
  if (!value) return 'auto';
  return value.toLowerCase().endsWith('-roman') ? value.slice(0, -6) : value;
}

export function buildSpeechLanguageOptions(apiLanguages = []) {
  const options = [{ value: 'auto', label: 'Automatic Language Detection' }];

  for (const item of INDIAN_SCRIPT_LANGUAGES) {
    options.push({
      value: item.code,
      label: `${item.name} (${item.nativeName})`,
    });
    options.push({
      value: item.romanCode,
      label: `${item.name} (Roman)`,
    });
  }

  const seen = new Set(INDIAN_SCRIPT_LANGUAGES.map((i) => i.code));
  const fallbackOthers = [
    { code: 'en', name: 'English', native_name: 'English' },
    { code: 'pa', name: 'Punjabi', native_name: 'ਪੰਜਾਬੀ' },
    { code: 'ur', name: 'Urdu', native_name: 'اردو' },
    { code: 'es', name: 'Spanish', native_name: 'Español' },
    { code: 'fr', name: 'French', native_name: 'Français' },
    { code: 'de', name: 'German', native_name: 'Deutsch' },
  ];

  const sourceList = apiLanguages.length ? apiLanguages : fallbackOthers;
  for (const lang of sourceList) {
    if (!seen.has(lang.code)) {
      seen.add(lang.code);
      options.push({
        value: lang.code,
        label: `${lang.name} (${lang.native_name}) [${lang.code}]`,
      });
    }
  }

  return options;
}
