import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

try:
    from google import genai

    GENAI_AVAILABLE = True
except Exception:  # pragma: no cover - dependency may be absent in some dev environments.
    genai = None
    GENAI_AVAILABLE = False


BASE_DIR = Path(__file__).resolve().parent
SIGNALS_FILE = BASE_DIR / "crisis_signals.json"
SOP_FILE = BASE_DIR / "disaster_sop.txt"
CACHE_FILE = BASE_DIR / "analysis_cache.json"

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
MAX_SIGNALS_STORED = int(os.getenv("MAX_SIGNALS_STORED", "30"))
ELEVENLABS_BASE_URL = os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io")
ELEVENLABS_DEFAULT_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")
ELEVENLABS_DEFAULT_MODEL = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")
ELEVENLABS_MAX_CONCURRENT = max(1, int(os.getenv("ELEVENLABS_MAX_CONCURRENT", "1")))
ELEVENLABS_SEMAPHORE = asyncio.Semaphore(ELEVENLABS_MAX_CONCURRENT)

LOCATION_COORDS = {
    "North Bridge": (12.9716, 79.1590),
    "Vengadamangalam Area": (12.8328, 80.0420),
    "Riverbank Colony": (12.8452, 80.0284),
    "Old Bus Depot": (12.9218, 79.9851),
    "City Hospital Junction": (12.9346, 79.9977),
    "Industrial Estate Sector 4": (12.8879, 80.0188),
}

SEVERITY_ORDER = {
    "Low": 1,
    "Medium": 2,
    "High": 3,
    "Critical": 4,
    "Misinformation": 2,
}

TRANSLATION_CACHE: Dict[str, str] = {}
ENGLISH_CODES = {"english", "en", "eng"}
LANGUAGE_FALLBACK_PHRASES = {
    "tamil": {
        "வெள்ளம் வீட்டிற்குள் நுழைகிறது, தயவுசெய்து எங்களை காப்பாற்றுங்கள்!":
            "Flood water is entering our house, please rescue us immediately!",
    },
    "hindi": {
        "बाढ़ का पानी घर में घुस रहा है, कृपया हमें बचाइए!":
            "Flood water is entering the house, please rescue us immediately!",
    },
    "malayalam": {
        "വെള്ളം വീട്ടിലേക്ക് കയറുന്നു, ദയവായി ഞങ്ങളെ രക്ഷിക്കൂ!":
            "Flood water is entering the house, please rescue us immediately!",
    },
    "telugu": {
        "వరద నీరు ఇంట్లోకి వస్తోంది, దయచేసి మమ్మల్ని రక్షించండి!":
            "Flood water is entering the house, please rescue us immediately!",
    },
}

LANGUAGE_TEMPLATE_TRANSLATIONS = {
    "tamil": [
        (
            "{location} பகுதியில் வெள்ள நீர் வேகமாக உயர்கிறது, உடனடி உதவி வேண்டும்.",
            "Flood water is rapidly rising in {location}; immediate help is needed.",
        ),
        (
            "வெள்ள நீர் {location} பகுதியில் வேகமாக உயர்கிறது, உடனடி உதவி வேண்டும்.",
            "Flood water is rapidly rising in {location}; immediate help is needed.",
        ),
    ],
    "hindi": [
        (
            "{location} क्षेत्र में बाढ़ का पानी तेज़ी से बढ़ रहा है, तुरंत मदद चाहिए।",
            "Flood water is rapidly rising in {location}; immediate help is needed.",
        ),
    ],
    "malayalam": [
        (
            "{location} പ്രദേശത്ത് പ്രളയജലം വേഗത്തിൽ ഉയരുന്നു, അടിയന്തര സഹായം വേണം.",
            "Flood water is rapidly rising in {location}; immediate help is needed.",
        ),
    ],
    "telugu": [
        (
            "{location} ప్రాంతంలో వరద నీరు వేగంగా పెరుగుతోంది, వెంటనే సహాయం కావాలి.",
            "Flood water is rapidly rising in {location}; immediate help is needed.",
        ),
    ],
}

LANGUAGE_FALLBACK_REPLACEMENTS = {
    "tamil": {
        "வெள்ள நீர்": "Flood water",
        "வெள்ளம்": "Flood",
        "பகுதியில்": "in the area",
        "வேகமாக உயர்கிறது": "is rising rapidly",
        "உடனடி உதவி வேண்டும்": "immediate help is needed",
        "வீட்டிற்குள்": "inside the house",
        "தயவுசெய்து எங்களை காப்பாற்றுங்கள்": "please rescue us",
    },
    "hindi": {
        "बाढ़ का पानी": "Flood water",
        "बाढ़": "Flood",
        "क्षेत्र में": "in the area",
        "इलाके में": "in the area",
        "तेज़ी से बढ़ रहा है": "is rising rapidly",
        "तेजी से बढ़ रहा है": "is rising rapidly",
        "तुरंत मदद चाहिए": "immediate help is needed",
        "तुरंत सहायता चाहिए": "immediate assistance is needed",
        "घर में घुस रहा है": "is entering the house",
        "कृपया हमें बचाइए": "please rescue us",
        "कृपया मदद भेजिए": "please send help",
    },
    "malayalam": {
        "പ്രളയജലം": "Flood water",
        "വെള്ളം": "Flood water",
        "പ്രദേശത്ത്": "in the area",
        "വേഗത്തിൽ ഉയരുന്നു": "is rising rapidly",
        "അടിയന്തര സഹായം വേണം": "immediate help is needed",
        "വീട്ടിലേക്ക് കയറുന്നു": "is entering the house",
        "ദയവായി ഞങ്ങളെ രക്ഷിക്കൂ": "please rescue us",
    },
    "telugu": {
        "వరద నీరు": "Flood water",
        "వరద": "Flood",
        "ప్రాంతంలో": "in the area",
        "వేగంగా పెరుగుతోంది": "is rising rapidly",
        "వెంటనే సహాయం కావాలి": "immediate help is needed",
        "ఇంట్లోకి వస్తోంది": "is entering the house",
        "దయచేసి మమ్మల్ని రక్షించండి": "please rescue us",
    },
}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("crisis-intel")

app = FastAPI(title="Global Crisis Intelligence Network")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


class Signal(BaseModel):
    source: str
    message: str
    language: str
    timestamp: str
    location: str
    lat: Optional[float] = None
    lng: Optional[float] = None


class AnalyzeRequest(BaseModel):
    force_refresh: bool = Field(default=False)
    signals: Optional[List[Signal]] = None


class IngestRequest(BaseModel):
    signals: List[Signal]
    run_analysis: bool = Field(default=True)
    mode: str = Field(default="append")
    keep_latest: Optional[int] = Field(default=None)


class VoiceAlertRequest(BaseModel):
    text: str
    voice_id: Optional[str] = None
    model_id: str = Field(default=ELEVENLABS_DEFAULT_MODEL)
    stability: float = Field(default=0.4)
    similarity_boost: float = Field(default=0.8)


class MobileSOSRequest(BaseModel):
    message: str
    language: str = Field(default="English")
    incident_type: str = Field(default="Flood")
    location: Optional[str] = None
    lat: Optional[Any] = None
    lng: Optional[Any] = None
    caller_name: Optional[str] = None
    contact: Optional[str] = None
    run_analysis: bool = Field(default=True)
    keep_latest: Optional[int] = Field(default=None)


def load_env_file() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def clamp_score(value: Any, lower: int = 0, upper: int = 100) -> int:
    try:
        numeric = int(float(value))
    except Exception:
        numeric = lower
    return max(lower, min(upper, numeric))


def normalize_severity(value: Any) -> str:
    if not isinstance(value, str):
        return "Medium"
    normalized = value.strip().lower()
    mapping = {
        "low": "Low",
        "medium": "Medium",
        "high": "High",
        "critical": "Critical",
        "misinformation": "Misinformation",
    }
    return mapping.get(normalized, "Medium")


def extract_protocols(reasoning_text: str) -> List[str]:
    if not reasoning_text:
        return []
    return sorted(set(re.findall(r"([A-Z][A-Z\s]+PROTOCOL)", reasoning_text)))


def parse_coordinates(value: str) -> Optional[tuple[float, float]]:
    if not isinstance(value, str):
        return None
    match = re.search(r"(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)", value)
    if not match:
        return None
    lat = float(match.group(1))
    lng = float(match.group(2))
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None


def to_float_or_default(value: Any, default: float) -> float:
    if value is None:
        return float(default)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return float(default)
        cleaned = cleaned.replace(",", ".")
        try:
            return float(cleaned)
        except Exception:
            return float(default)
    try:
        return float(value)
    except Exception:
        return float(default)


def parse_optional_coordinate(value: Any, minimum: float, maximum: float) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        cleaned = cleaned.replace(",", ".")
        try:
            parsed = float(cleaned)
        except Exception:
            return None
    else:
        try:
            parsed = float(value)
        except Exception:
            return None
    if parsed < minimum or parsed > maximum:
        return None
    return parsed


def get_coordinates(location: str) -> tuple[float, float]:
    if location in LOCATION_COORDS:
        return LOCATION_COORDS[location]
    parsed = parse_coordinates(location)
    if parsed:
        return parsed
    return 20.0, 0.0


def parse_json_payload(text: str) -> Dict[str, Any]:
    clean = text.strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?", "", clean).strip()
        clean = re.sub(r"```$", "", clean).strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", clean)
        if not match:
            raise
        return json.loads(match.group(0))


def clean_model_text(value: str) -> str:
    text = value.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    return " ".join(text.split())


def is_english_language(language: Any) -> bool:
    if not isinstance(language, str):
        return False
    return normalize_language(language) in ENGLISH_CODES


def has_non_ascii(text: str) -> bool:
    return any(ord(char) > 127 for char in text)


def get_genai_client() -> Any:
    if not GENAI_AVAILABLE:
        raise RuntimeError("google-genai package not installed")
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing")
    return genai.Client(api_key=api_key)


def normalize_language(language: str) -> str:
    lang = (language or "").strip().lower()
    aliases = {
        "ta": "tamil",
        "hi": "hindi",
        "ml": "malayalam",
        "te": "telugu",
        "en": "english",
    }
    return aliases.get(lang, lang)


def translate_with_fallback_map(message: str, language: str, location: str) -> str:
    if not message:
        return message

    lang = normalize_language(language)
    phrase_map = LANGUAGE_FALLBACK_PHRASES.get(lang, {})
    if message in phrase_map:
        return phrase_map[message].format(location=location)

    for template_source, template_target in LANGUAGE_TEMPLATE_TRANSLATIONS.get(lang, []):
        pattern = re.escape(template_source).replace(r"\{location\}", r"(?P<location>.+?)")
        match = re.fullmatch(pattern, message.strip())
        if match:
            detected_location = match.groupdict().get("location", location).strip() or location
            return template_target.format(location=detected_location)

    normalized = message.replace("{location}", location)
    replacements = LANGUAGE_FALLBACK_REPLACEMENTS.get(lang, {})
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)

    # Normalize punctuation and spacing for readability after replacements.
    normalized = normalized.replace("।", ".")
    normalized = normalized.replace(" ,", ",").replace(" .", ".").strip()
    normalized = re.sub(r"\s{2,}", " ", normalized)
    return normalized


def translate_to_english(message: str, language: str, location: str = "") -> str:
    if not message:
        return message
    if is_english_language(language) and not has_non_ascii(message):
        return message

    normalized_language = normalize_language(language)
    cache_key = f"{normalized_language}|{message}"
    if cache_key in TRANSLATION_CACHE:
        return TRANSLATION_CACHE[cache_key]

    prompt = (
        "Translate this crisis message to clear English. "
        "Preserve location names, numbers, and urgency. "
        "Return only the translated sentence.\n"
        f"Language: {normalized_language}\n"
        f"Message: {message}"
    )

    translated = ""
    try:
        client = get_genai_client()
        response = client.models.generate_content(model=DEFAULT_MODEL, contents=prompt)
        translated = clean_model_text(getattr(response, "text", ""))
    except Exception as exc:
        logger.warning("Translation call failed, using fallback map: %s", exc)

    if not translated:
        translated = translate_with_fallback_map(message, normalized_language, location)

    TRANSLATION_CACHE[cache_key] = translated
    return translated


def ensure_english_translation(
    original_message: str,
    candidate_translation: str,
    language: str,
    location: str = "",
) -> str:
    candidate = clean_model_text(candidate_translation) if candidate_translation else ""

    if is_english_language(language):
        return candidate or original_message

    if candidate and not has_non_ascii(candidate) and candidate.lower() != original_message.lower():
        return candidate

    translated = translate_to_english(original_message, language, location)
    return translated or candidate or original_message


def load_signals() -> List[Dict[str, Any]]:
    if not SIGNALS_FILE.exists():
        raise FileNotFoundError(f"Missing signals file: {SIGNALS_FILE}")
    with SIGNALS_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_signals(signals: List[Dict[str, Any]]) -> None:
    with SIGNALS_FILE.open("w", encoding="utf-8") as file:
        json.dump(signals, file, indent=2, ensure_ascii=False)


def append_signals(
    new_signals: List[Dict[str, Any]],
    keep_latest: Optional[int] = None,
) -> List[Dict[str, Any]]:
    existing = load_signals()
    merged = existing + new_signals

    limit = resolve_signal_limit(keep_latest)
    if limit is not None and len(merged) > limit:
        merged = merged[-limit:]

    save_signals(merged)
    return merged


def resolve_signal_limit(keep_latest: Optional[int]) -> Optional[int]:
    if keep_latest is None:
        return None if MAX_SIGNALS_STORED <= 0 else MAX_SIGNALS_STORED
    parsed = int(keep_latest)
    return None if parsed <= 0 else parsed


def load_sop() -> str:
    if not SOP_FILE.exists():
        return ""
    return SOP_FILE.read_text(encoding="utf-8")


def load_cached_analysis() -> Optional[Dict[str, Any]]:
    if not CACHE_FILE.exists():
        return None
    try:
        with CACHE_FILE.open("r", encoding="utf-8") as file:
            cached = json.load(file)
        if "command_center" in cached and "signals" in cached["command_center"]:
            return enrich_cached_analysis(cached)
    except Exception as exc:  # pragma: no cover - fallback path
        logger.warning("Failed to read cache: %s", exc)
    return None


def enrich_cached_analysis(cached: Dict[str, Any]) -> Dict[str, Any]:
    command_center = cached.setdefault("command_center", {})
    signals = command_center.setdefault("signals", [])

    for signal in signals:
        location = signal.get("location", "Unknown")
        lat, lng = get_coordinates(location)
        signal["lat"] = to_float_or_default(signal.get("lat"), lat)
        signal["lng"] = to_float_or_default(signal.get("lng"), lng)

        ai_analysis = signal.setdefault("ai_analysis", {})
        original_message = str(signal.get("message", ""))
        signal_language = str(signal.get("language", "English"))
        ai_analysis["translated_message"] = ensure_english_translation(
            original_message=original_message,
            candidate_translation=str(ai_analysis.get("translated_message", original_message)),
            language=signal_language,
            location=str(location),
        )
        ai_analysis["trust_score"] = clamp_score(ai_analysis.get("trust_score", 50))
        ai_analysis["risk_index"] = clamp_score(ai_analysis.get("risk_index", 50))
        ai_analysis["severity_level"] = normalize_severity(ai_analysis.get("severity_level", "Medium"))
        ai_analysis.setdefault("misinformation_detected", ai_analysis["severity_level"] == "Misinformation")
        ai_analysis.setdefault("reasoning_log", "Loaded from cached analysis.")

        signal.setdefault("triggered_protocols", extract_protocols(ai_analysis["reasoning_log"]))
        signal.setdefault("deployment", deployment_message(ai_analysis["severity_level"]))

    if "operational_decisions" not in command_center:
        locations = [s.get("location", "Unknown") for s in signals]
        command_center["operational_decisions"] = normalize_decisions([], locations)
    if "global_summary" not in command_center:
        command_center["global_summary"] = "Cached analysis loaded for quick startup."

    cached.setdefault("analysis_source", "cache")
    cached.setdefault("model", DEFAULT_MODEL)
    cached.setdefault("timestamp_utc", datetime.now(timezone.utc).isoformat())
    return cached


def save_analysis_cache(analysis: Dict[str, Any]) -> None:
    with CACHE_FILE.open("w", encoding="utf-8") as file:
        json.dump(analysis, file, indent=2, ensure_ascii=False)


def build_prompt(signals: List[Dict[str, Any]], sop_text: str) -> str:
    payload = json.dumps(signals, ensure_ascii=False, indent=2)
    return f"""
You are an emergency operations reasoning layer for disaster response.
Fuse these noisy multi-source signals and return only valid JSON.

Return this exact schema:
{{
  "signals": [
    {{
      "signal_id": 0,
      "source": "string",
      "location": "string",
      "ai_analysis": {{
        "translated_message": "string",
        "trust_score": 0,
        "severity_level": "Low|Medium|High|Critical|Misinformation",
        "risk_index": 0,
        "misinformation_detected": false,
        "reasoning_log": "string"
      }}
    }}
  ],
  "operational_decisions": [
    {{
      "location": "string",
      "priority": "Low|Medium|High|Critical",
      "rescue_units": 0,
      "medical_units": 0,
      "action": "string",
      "explanation": "string"
    }}
  ],
  "global_summary": "string"
}}

Constraints:
- Keep trust_score and risk_index between 0 and 100.
- translated_message MUST be in clear English, even when source message is Tamil or any other language.
- Use the SOP text as ground truth for conflict resolution and deployment.
- Always provide one operational decision per impacted location.
- Reasoning_log should explain evidence fusion and why that action is chosen.
- No markdown, no code fences, JSON only.

SOP:
{sop_text}

Signals:
{payload}
"""


def run_gemini_analysis(signals: List[Dict[str, Any]], sop_text: str) -> Dict[str, Any]:
    client = get_genai_client()
    prompt = build_prompt(signals, sop_text)
    response = client.models.generate_content(model=DEFAULT_MODEL, contents=prompt)
    raw_text = getattr(response, "text", "")
    if not raw_text:
        raise RuntimeError("Gemini response was empty")
    return parse_json_payload(raw_text)


def fallback_analysis(signals: List[Dict[str, Any]], reason: str) -> Dict[str, Any]:
    normalized: List[Dict[str, Any]] = []
    decisions: Dict[str, Dict[str, Any]] = {}

    for index, signal in enumerate(signals):
        source = signal.get("source", "Unknown")
        message = str(signal.get("message", ""))
        language = str(signal.get("language", "English"))
        location = signal.get("location", "Unknown")
        source_lower = str(source).lower()
        message_lower = message.lower()

        trust = 60
        risk = 45
        severity = "Medium"
        misinformation = False
        reasoning = (
            "Fallback heuristic analysis used because Gemini was unavailable. "
            "Confidence is lower than model-based output."
        )

        if "social media" in source_lower and "collapse" in message_lower:
            trust = 30
            risk = 25
            severity = "Misinformation"
            misinformation = True
            reasoning = (
                "Marked as potential misinformation due to unverified social-media-only "
                "infrastructure collapse claim."
            )
        elif "satellite" in source_lower:
            trust = 90
            risk = 20
            severity = "Low"
            reasoning = "Satellite feed indicates infrastructure stability."
        elif "emergency call" in source_lower or "sos" in source_lower:
            trust = 95
            risk = 90
            severity = "Critical"
            reasoning = "Direct SOS call from impacted area indicates immediate life threat."

        lat_default, lng_default = get_coordinates(location)
        lat = to_float_or_default(signal.get("lat"), lat_default)
        lng = to_float_or_default(signal.get("lng"), lng_default)
        translated_message = ensure_english_translation(
            original_message=message,
            candidate_translation=message,
            language=language,
            location=str(location),
        )
        normalized.append(
            {
                "signal_id": index,
                "source": source,
                "location": location,
                "timestamp": signal.get("timestamp", ""),
                "language": language,
                "message": message,
                "lat": lat,
                "lng": lng,
                "ai_analysis": {
                    "translated_message": translated_message,
                    "trust_score": trust,
                    "severity_level": severity,
                    "risk_index": risk,
                    "misinformation_detected": misinformation,
                    "reasoning_log": reasoning,
                },
                "triggered_protocols": extract_protocols(reasoning),
            }
        )

        if location not in decisions:
            decisions[location] = {
                "location": location,
                "priority": "Low",
                "rescue_units": 1,
                "medical_units": 0,
                "action": "Continue monitoring and verify with local teams.",
                "explanation": "No high-confidence severe signals yet.",
            }

        current_priority = decisions[location]["priority"]
        if SEVERITY_ORDER[severity] >= SEVERITY_ORDER.get(current_priority, 1):
            if severity == "Critical":
                decisions[location].update(
                    {
                        "priority": "Critical",
                        "rescue_units": 3,
                        "medical_units": 2,
                        "action": "Dispatch rescue and medical teams immediately.",
                        "explanation": "Life-threatening distress signal detected.",
                    }
                )
            elif severity == "High":
                decisions[location].update(
                    {
                        "priority": "High",
                        "rescue_units": 2,
                        "medical_units": 1,
                        "action": "Dispatch rescue units and keep medical support on standby.",
                        "explanation": "High risk inferred from available evidence.",
                    }
                )
            elif severity == "Misinformation":
                decisions[location].update(
                    {
                        "priority": "Medium",
                        "rescue_units": 1,
                        "medical_units": 0,
                        "action": "Hold deployment and verify through trusted channels.",
                        "explanation": "Potential misinformation requires cross-validation.",
                    }
                )

    return {
        "signals": normalized,
        "operational_decisions": list(decisions.values()),
        "global_summary": (
            "Fallback heuristic output generated. "
            f"Gemini call failed due to: {reason}"
        ),
    }


def normalize_decisions(
    decisions: List[Dict[str, Any]],
    default_locations: List[str],
) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    seen_locations: set[str] = set()

    for decision in decisions:
        location = str(decision.get("location", "Unknown"))
        seen_locations.add(location)
        normalized.append(
            {
                "location": location,
                "priority": normalize_severity(decision.get("priority")),
                "rescue_units": max(0, int(decision.get("rescue_units", 0))),
                "medical_units": max(0, int(decision.get("medical_units", 0))),
                "action": str(
                    decision.get(
                        "action",
                        "Continue monitoring and validate additional evidence.",
                    )
                ),
                "explanation": str(decision.get("explanation", "No explanation provided.")),
            }
        )

    for location in default_locations:
        if location in seen_locations:
            continue
        normalized.append(
            {
                "location": location,
                "priority": "Low",
                "rescue_units": 1,
                "medical_units": 0,
                "action": "Continue monitoring and local verification.",
                "explanation": "No explicit deployment decision from model.",
            }
        )

    return normalized


def normalize_analysis_output(
    raw_output: Dict[str, Any],
    source_signals: List[Dict[str, Any]],
) -> Dict[str, Any]:
    raw_signals = raw_output.get("signals", [])
    signal_map = {
        int(item.get("signal_id", idx)): item for idx, item in enumerate(raw_signals)
    }
    normalized_signals: List[Dict[str, Any]] = []

    for idx, original in enumerate(source_signals):
        model_signal = signal_map.get(idx, {})
        analysis = model_signal.get("ai_analysis", {})
        location = str(model_signal.get("location", original.get("location", "Unknown")))
        language = str(original.get("language", "English"))
        original_message = str(original.get("message", ""))
        lat_default, lng_default = get_coordinates(location)
        lat_from_original = original.get("lat", lat_default)
        lng_from_original = original.get("lng", lng_default)
        severity = normalize_severity(analysis.get("severity_level"))

        reasoning = str(analysis.get("reasoning_log", "No reasoning log returned."))
        translated_message = ensure_english_translation(
            original_message=original_message,
            candidate_translation=str(
                analysis.get("translated_message", original_message)
            ),
            language=language,
            location=location,
        )
        normalized_signal = {
            "signal_id": idx,
            "source": str(model_signal.get("source", original.get("source", "Unknown"))),
            "location": location,
            "timestamp": original.get("timestamp", ""),
            "language": language,
            "message": original_message,
            "lat": to_float_or_default(model_signal.get("lat"), to_float_or_default(lat_from_original, lat_default)),
            "lng": to_float_or_default(model_signal.get("lng"), to_float_or_default(lng_from_original, lng_default)),
            "ai_analysis": {
                "translated_message": translated_message,
                "trust_score": clamp_score(analysis.get("trust_score", 50)),
                "severity_level": severity,
                "risk_index": clamp_score(analysis.get("risk_index", 50)),
                "misinformation_detected": bool(
                    analysis.get("misinformation_detected", severity == "Misinformation")
                ),
                "reasoning_log": reasoning,
            },
            "triggered_protocols": extract_protocols(reasoning),
        }
        normalized_signal["deployment"] = deployment_message(severity)
        normalized_signals.append(normalized_signal)

    decisions = normalize_decisions(
        raw_output.get("operational_decisions", []),
        default_locations=[sig["location"] for sig in normalized_signals],
    )
    for signal in normalized_signals:
        signal.setdefault("deployment", deployment_message(signal["ai_analysis"]["severity_level"]))

    return {
        "signals": normalized_signals,
        "operational_decisions": decisions,
        "global_summary": str(
            raw_output.get(
                "global_summary",
                "Fused multi-modal signals into operational deployment recommendations.",
            )
        ),
    }


def deployment_message(severity: str) -> str:
    if severity == "Critical":
        return "Dispatch rescue + medical units immediately."
    if severity == "High":
        return "Dispatch rescue unit and prepare medical standby."
    if severity == "Misinformation":
        return "Hold deployment; verify through trusted channels."
    if severity == "Low":
        return "Monitor continuously and keep local team informed."
    return "Validate with another source before escalation."


def alert_message_for_level(level: str) -> str:
    if level == "Critical":
        return "Critical emergency detected. Dispatch rescue and medical units now."
    if level == "High":
        return "High risk signal detected. Rescue team should move immediately."
    if level == "Low":
        return "Low risk signal. Continue monitoring."
    if level == "Misinformation":
        return "Potential misinformation signal. Verify through trusted channels before deployment."
    return "Signal received. Monitoring ongoing."


def build_mobile_signal(payload: MobileSOSRequest) -> Dict[str, Any]:
    timestamp_utc = datetime.now(timezone.utc).isoformat()
    clean_message = payload.message.strip()
    if not clean_message:
        raise HTTPException(status_code=400, detail="message must not be empty")

    lat_value = parse_optional_coordinate(payload.lat, -90.0, 90.0)
    lng_value = parse_optional_coordinate(payload.lng, -180.0, 180.0)

    location = (payload.location or "").strip()
    if not location and lat_value is not None and lng_value is not None:
        location = f"GPS ({lat_value:.5f}, {lng_value:.5f})"
    if not location:
        location = "Unknown Mobile Location"

    metadata_parts = []
    if payload.caller_name:
        metadata_parts.append(f"Caller: {payload.caller_name.strip()}")
    if payload.contact:
        metadata_parts.append(f"Contact: {payload.contact.strip()}")
    if lat_value is not None and lng_value is not None:
        metadata_parts.append(f"GPS: {lat_value:.5f}, {lng_value:.5f}")

    full_message = clean_message
    if metadata_parts:
        full_message = f"{clean_message} ({' | '.join(metadata_parts)})"

    signal = {
        "source": "Mobile SOS (iPhone)",
        "message": full_message,
        "language": payload.language or "English",
        "timestamp": timestamp_utc,
        "location": location,
        "incident_type": payload.incident_type,
    }
    if lat_value is not None:
        signal["lat"] = lat_value
    if lng_value is not None:
        signal["lng"] = lng_value
    return signal


def generate_analysis(custom_signals: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    source_signals = custom_signals if custom_signals is not None else load_signals()
    sop_text = load_sop()

    try:
        raw_output = run_gemini_analysis(source_signals, sop_text)
        normalized = normalize_analysis_output(raw_output, source_signals)
        source = "gemini"
    except Exception as exc:
        logger.warning("Gemini failed. Falling back to heuristic analysis: %s", exc)
        normalized = fallback_analysis(source_signals, str(exc))
        for signal in normalized["signals"]:
            severity = signal["ai_analysis"]["severity_level"]
            signal["deployment"] = deployment_message(severity)
        source = "fallback"

    result = {
        "command_center": normalized,
        "analysis_source": source,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "model": DEFAULT_MODEL,
    }
    save_analysis_cache(result)
    return result


def load_or_generate_analysis(force_refresh: bool = False) -> Dict[str, Any]:
    if not force_refresh:
        cached = load_cached_analysis()
        if cached:
            return cached
    return generate_analysis()


def render_page(request: Request, page: str) -> Any:
    analysis = load_or_generate_analysis(force_refresh=False)
    command_center = analysis["command_center"]
    signals = command_center.get("signals", [])
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "page": page,
            "analysis": analysis,
            "signals": signals,
            "decisions": command_center.get("operational_decisions", []),
            "summary": command_center.get("global_summary", ""),
        },
    )


@app.get("/")
async def dashboard(request: Request) -> Any:
    return render_page(request, "dashboard")


@app.get("/map")
async def map_view(request: Request) -> Any:
    return render_page(request, "map")


@app.get("/ai")
async def ai_engine(request: Request) -> Any:
    return render_page(request, "ai")


@app.get("/about")
async def about(request: Request) -> Any:
    return render_page(request, "about")


@app.get("/sos")
async def sos_page(request: Request) -> Any:
    return templates.TemplateResponse("sos.html", {"request": request})


@app.get("/api/analysis")
async def get_analysis(force_refresh: bool = False) -> JSONResponse:
    analysis = load_or_generate_analysis(force_refresh=force_refresh)
    return JSONResponse(analysis)


@app.post("/api/analyze")
async def analyze(payload: Optional[AnalyzeRequest] = None) -> JSONResponse:
    payload = payload or AnalyzeRequest()
    custom_signals = None
    if payload.signals:
        custom_signals = [item.model_dump() for item in payload.signals]
    analysis = generate_analysis(custom_signals=custom_signals)
    return JSONResponse(analysis)


@app.post("/api/ingest")
async def ingest(payload: IngestRequest) -> JSONResponse:
    incoming = [item.model_dump() for item in payload.signals]
    if not incoming:
        raise HTTPException(status_code=400, detail="signals must contain at least one item")

    mode = payload.mode.strip().lower()
    if mode not in {"append", "replace"}:
        raise HTTPException(status_code=400, detail="mode must be either 'append' or 'replace'")

    if mode == "replace":
        limit = resolve_signal_limit(payload.keep_latest)
        merged_signals = incoming[-limit:] if limit is not None else incoming
        save_signals(merged_signals)
    else:
        merged_signals = append_signals(incoming, keep_latest=payload.keep_latest)

    if payload.run_analysis:
        analysis = generate_analysis(custom_signals=merged_signals)
    else:
        analysis = load_or_generate_analysis(force_refresh=False)

    return JSONResponse(
        {
            "ingested": len(incoming),
            "total_signals": len(merged_signals),
            "analysis_source": analysis.get("analysis_source"),
            "timestamp_utc": analysis.get("timestamp_utc"),
            "model": analysis.get("model"),
            "command_center": analysis.get("command_center", {}),
        }
    )


@app.post("/api/sos")
async def mobile_sos(payload: MobileSOSRequest) -> JSONResponse:
    try:
        mobile_signal = build_mobile_signal(payload)
        merged_signals = append_signals([mobile_signal], keep_latest=payload.keep_latest)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to ingest mobile SOS payload")
        raise HTTPException(status_code=500, detail=f"SOS ingestion failed: {exc}") from exc

    try:
        if payload.run_analysis:
            analysis = generate_analysis(custom_signals=merged_signals)
        else:
            analysis = load_or_generate_analysis(force_refresh=False)
    except Exception as exc:
        logger.exception("SOS analysis failed; returning with cached analysis")
        try:
            analysis = load_or_generate_analysis(force_refresh=False)
        except Exception:
            analysis = {
                "analysis_source": "error",
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }
        return JSONResponse(
            {
                "status": "received_with_analysis_error",
                "ingested": 1,
                "total_signals": len(merged_signals),
                "analysis_source": analysis.get("analysis_source"),
                "timestamp_utc": analysis.get("timestamp_utc"),
                "signal": mobile_signal,
                "warning": f"Analysis fallback used due to error: {exc}",
            }
        )

    return JSONResponse(
        {
            "status": "received",
            "ingested": 1,
            "total_signals": len(merged_signals),
            "analysis_source": analysis.get("analysis_source"),
            "timestamp_utc": analysis.get("timestamp_utc"),
            "signal": mobile_signal,
        }
    )


@app.get("/api/signals")
async def get_signals() -> JSONResponse:
    return JSONResponse({"signals": load_signals()})


@app.post("/api/voice-alert")
async def voice_alert(payload: VoiceAlertRequest) -> Response:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="ELEVENLABS_API_KEY is missing. Add it to .env to enable voice alerts.",
        )

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text must not be empty")

    voice_id = (payload.voice_id or ELEVENLABS_DEFAULT_VOICE_ID).strip()
    url = f"{ELEVENLABS_BASE_URL.rstrip('/')}/v1/text-to-speech/{voice_id}"

    request_payload = {
        "text": text,
        "model_id": payload.model_id or ELEVENLABS_DEFAULT_MODEL,
        "voice_settings": {
            "stability": max(0.0, min(1.0, float(payload.stability))),
            "similarity_boost": max(0.0, min(1.0, float(payload.similarity_boost))),
        },
    }
    headers = {
        "xi-api-key": api_key,
        "Accept": "audio/mpeg",
        "Content-Type": "application/json",
    }

    try:
        async with ELEVENLABS_SEMAPHORE:
            async with httpx.AsyncClient(timeout=45.0) as client:
                response = await client.post(url, headers=headers, json=request_payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs request failed: {exc}") from exc

    if response.status_code >= 400:
        details = response.text[:500] if response.text else "unknown error"
        raise HTTPException(
            status_code=502,
            detail=f"ElevenLabs API error ({response.status_code}): {details}",
        )

    return Response(content=response.content, media_type="audio/mpeg")


@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "timestamp_utc": datetime.now(timezone.utc).isoformat()})


load_env_file()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=True,
    )
