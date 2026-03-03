import itertools
import json
import os
import random
import time
import urllib.request
from datetime import datetime, timezone

API_URL = os.getenv("INGEST_URL", "http://127.0.0.1:8000/api/ingest")
INTERVAL_SECONDS = int(os.getenv("STREAM_INTERVAL_SECONDS", "30"))
KEEP_LATEST = int(os.getenv("STREAM_KEEP_LATEST", "30"))

LOCATIONS = [
    "North Bridge",
    "Vengadamangalam Area",
    "Riverbank Colony",
    "Old Bus Depot",
    "City Hospital Junction",
    "Industrial Estate Sector 4",
]

WATER_LEVELS_CM = [40, 65, 85, 110, 135]
PEOPLE_COUNTS = [2, 4, 6, 9, 12]
WIND_SPEEDS = [32, 45, 58, 63]
POWER_OUTAGES = [1, 2, 3, 5]
MEDICAL_CASES = [3, 5, 8]
ROAD_BLOCKS = [1, 2, 4]

SIGNAL_TEMPLATES = [
    {
        "source": "Social Media (Twitter/X)",
        "message": (
            "Citizens report water rising to {water_cm} cm near {location}. "
            "{road_blocks} roads partially blocked."
        ),
        "language": "English",
    },
    {
        "source": "Emergency Call (SOS)",
        "message": (
            "{people} people trapped on upper floors near {location}. "
            "Flood current is getting stronger."
        ),
        "language": "English",
    },
    {
        "source": "Satellite Feed",
        "message": (
            "Thermal and optical scan at {location}: flood spread increased by "
            "{water_cm} cm in low-lying zone."
        ),
        "language": "English",
    },
    {
        "source": "IoT River Sensor",
        "message": (
            "River gauge near {location} crossed warning threshold with {water_cm} cm "
            "rise in 20 minutes."
        ),
        "language": "English",
    },
    {
        "source": "Emergency Call (SOS)",
        "message": "வெள்ள நீர் {location} பகுதியில் வேகமாக உயர்கிறது, உடனடி உதவி வேண்டும்.",
        "language": "Tamil",
    },
    {
        "source": "Emergency Call (SOS)",
        "message": "{location} क्षेत्र में बाढ़ का पानी तेज़ी से बढ़ रहा है, तुरंत मदद चाहिए।",
        "language": "Hindi",
    },
    {
        "source": "Emergency Call (SOS)",
        "message": "{location} പ്രദേശത്ത് പ്രളയജലം വേഗത്തിൽ ഉയരുന്നു, അടിയന്തര സഹായം വേണം.",
        "language": "Malayalam",
    },
    {
        "source": "Emergency Call (SOS)",
        "message": "{location} ప్రాంతంలో వరద నీరు వేగంగా పెరుగుతోంది, వెంటనే సహాయం కావాలి.",
        "language": "Telugu",
    },
    {
        "source": "Official Helpline",
        "message": (
            "{power_outages} feeders down around {location}; ambulance response delayed. "
            "{medical_cases} medical priority cases pending."
        ),
        "language": "English",
    },
    {
        "source": "Drone Recon Feed",
        "message": (
            "Drone footage over {location}: rooftop crowding visible; wind at "
            "{wind_kmh} km/h affecting rescue routes."
        ),
        "language": "English",
    },
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_signal(template: dict) -> dict:
    location = random.choice(LOCATIONS)
    payload = {
        "source": template["source"],
        "language": template["language"],
        "location": location,
        "timestamp": utc_now_iso(),
    }
    payload["message"] = template["message"].format(
        location=location,
        water_cm=random.choice(WATER_LEVELS_CM),
        people=random.choice(PEOPLE_COUNTS),
        wind_kmh=random.choice(WIND_SPEEDS),
        power_outages=random.choice(POWER_OUTAGES),
        medical_cases=random.choice(MEDICAL_CASES),
        road_blocks=random.choice(ROAD_BLOCKS),
    )
    return payload


def post_signal(signal: dict) -> dict:
    payload = {
        "signals": [signal],
        "run_analysis": True,
        "mode": "append",
        "keep_latest": KEEP_LATEST,
    }
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        API_URL,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read().decode("utf-8"))


if __name__ == "__main__":
    print(f"Streaming signals to {API_URL} every {INTERVAL_SECONDS} seconds")
    stream = itertools.cycle(SIGNAL_TEMPLATES)
    previous_key = None
    for index, template in enumerate(stream, start=1):
        signal = build_signal(template)

        # Prevent back-to-back duplicates in demo stream.
        if previous_key == (signal["source"], signal["location"]):
            signal = build_signal(template)
        previous_key = (signal["source"], signal["location"])

        try:
            result = post_signal(signal)
            print(
                f"[{index}] ingested={result.get('ingested')} total={result.get('total_signals')} "
                f"source={result.get('analysis_source')} at={result.get('timestamp_utc')}"
            )
            print(
                f"      {signal['source']} | {signal['location']} | "
                f"{signal['language']} | {signal['message']}"
            )
        except Exception as exc:
            print(f"[{index}] ingestion failed: {exc}")

        time.sleep(INTERVAL_SECONDS)
