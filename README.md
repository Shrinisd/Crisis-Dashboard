<<<<<<< HEAD
# Crisis-Dashboard
cd /Users/shrini/Desktop/Geminathon_Main uvicorn main:app --host 0.0.0.0 --port 8000
=======
# Crisis Fusion Command Center (Gemini + FastAPI)

This webapp solves **crisis data chaos** by fusing noisy disaster signals (social media, satellite feeds, emergency calls) into real-time, explainable operational decisions.

## Stack
- FastAPI backend (reasoning + APIs)
- Gemini API for multi-modal signal fusion
- Lightweight HTML/CSS/JS frontend
- Leaflet map for geospatial awareness

## Run
1. Create and activate a virtual environment.
2. Install deps:
   ```bash
   pip install -r requirements.txt
   ```
3. Set your Gemini key in `.env`:
   ```env
   GOOGLE_API_KEY=your_key_here
   GEMINI_MODEL=gemini-2.0-flash
   ELEVENLABS_API_KEY=your_elevenlabs_key_here
   ELEVENLABS_VOICE_ID=EXAVITQu4vr4xnSDxMaL
   ```
4. Start server:
   ```bash
   uvicorn main:app --reload --port 8000
   ```
5. Open [http://localhost:8000](http://localhost:8000)

## API endpoints
- `GET /api/analysis` - returns cached/latest analysis
- `POST /api/analyze` - triggers fresh Gemini reasoning and updates cache
- `POST /api/ingest` - ingest live signals (`mode=append|replace`) and optionally re-run analysis
- `POST /api/sos` - mobile-friendly SOS ingest endpoint
- `GET /api/signals` - view raw ingested signals
- `POST /api/voice-alert` - generate voice alert audio via ElevenLabs
- `GET /health` - health check

## iPhone SOS intake
- Open `/sos` on your iPhone to submit SOS reports with optional GPS.
- Run server on LAN to access from phone:
  ```bash
  uvicorn main:app --host 0.0.0.0 --port 8000
  ```
- On Mac terminal, get local IP:
  ```bash
  ipconfig getifaddr en0
  ```
- Open on iPhone Safari:
  `http://<your-mac-ip>:8000/sos`

Signal retention:
- Default cap is latest 30 signals (`MAX_SIGNALS_STORED=30`)
- Set `MAX_SIGNALS_STORED=0` for no cap

### Live ingest example (real-time)
Push one signal:
```bash
curl -X POST http://127.0.0.1:8000/api/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "signals": [
      {
        "source": "Emergency Call (SOS)",
        "message": "Flood water has entered ground floor, need immediate rescue",
        "language": "English",
        "timestamp": "2026-03-03T08:30:00Z",
        "location": "Vengadamangalam Area"
      }
    ],
    "run_analysis": true,
    "mode": "append",
    "keep_latest": 12
  }'
```

Simulate a continuous stream:
```bash
python3 simulate_stream.py
```

## Data flow
1. Ingest raw signals from `crisis_signals.json`
2. Ground logic with SOP knowledge from `disaster_sop.txt`
3. Ask Gemini to return structured JSON analysis + deployment decisions
4. Render explainable recommendations in dashboard/map/AI views

If Gemini is unavailable, backend produces a heuristic fallback so live demo does not break.
>>>>>>> 127f923 (Add deployment files and SOS/mobile ingest)
