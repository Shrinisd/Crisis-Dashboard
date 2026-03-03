document.addEventListener("DOMContentLoaded", () => {
    animateGaugeBars();
    bindReasoningToggles();
    startClock();
    initMap();
    bindAnalyzeButton();
    bindLivePolling();
});

function animateGaugeBars() {
    const bars = document.querySelectorAll(".gauge-bar");
    bars.forEach((bar) => {
        const width = bar.getAttribute("data-width");
        if (!width) return;
        setTimeout(() => {
            bar.style.width = width + "%";
        }, 200);
    });
}

function bindReasoningToggles() {
    const reasonButtons = document.querySelectorAll(".reason-btn");
    reasonButtons.forEach((btn) => {
        btn.addEventListener("click", () => {
            const id = btn.getAttribute("data-id");
            const panel = document.getElementById("reasoning-" + id);
            if (!panel) return;
            panel.style.display = panel.style.display === "block" ? "none" : "block";
        });
    });
}

function startClock() {
    const clock = document.getElementById("live-clock");
    if (!clock) return;

    const options = {
        timeZone: "Asia/Kolkata",
        weekday: "short",
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
    };

    const updateClock = () => {
        clock.innerText = new Date().toLocaleString("en-IN", options) + " IST";
    };

    updateClock();
    setInterval(updateClock, 1000);
}

function severityStyle(severity) {
    switch (severity) {
        case "Critical":
            return { color: "#ff4f4f", radius: 14 };
        case "High":
            return { color: "#ff9f43", radius: 12 };
        case "Medium":
            return { color: "#46d7c8", radius: 10 };
        case "Low":
            return { color: "#55d66b", radius: 9 };
        case "Misinformation":
            return { color: "#f6c453", radius: 10 };
        default:
            return { color: "#3ea7ff", radius: 9 };
    }
}

function initMap() {
    const mapContainer = document.getElementById("map");
    const signalDataElement = document.getElementById("signal-data");
    if (!mapContainer || !signalDataElement) return;

    let signals = [];
    try {
        signals = JSON.parse(signalDataElement.textContent || "[]");
    } catch (error) {
        console.error("Failed to parse signal JSON:", error);
    }

    const map = L.map("map").setView([20, 0], 2);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);

    signals.forEach((signal) => {
        const severity = signal.ai_analysis?.severity_level || "Medium";
        const style = severityStyle(severity);

        L.circleMarker([signal.lat, signal.lng], {
            color: style.color,
            fillColor: style.color,
            fillOpacity: 0.75,
            radius: style.radius
        })
            .addTo(map)
            .bindPopup(
                "<strong>" + signal.source + "</strong><br>" +
                "Location: " + signal.location + "<br>" +
                "Severity: " + severity + "<br>" +
                "Trust: " + (signal.ai_analysis?.trust_score ?? "-") + "%<br>" +
                "Risk: " + (signal.ai_analysis?.risk_index ?? "-") + "/100"
            );
    });
}

function bindAnalyzeButton() {
    const button = document.getElementById("run-analysis-btn");
    const status = document.getElementById("analysis-status");
    if (!button || !status) return;

    button.addEventListener("click", async () => {
        button.disabled = true;
        status.textContent = "Running Gemini fusion...";

        try {
            const response = await fetch("/api/analyze", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ force_refresh: true })
            });

            if (!response.ok) {
                throw new Error("HTTP " + response.status);
            }

            const payload = await response.json();
            status.textContent =
                payload.analysis_source === "gemini"
                    ? "Gemini analysis complete. Refreshing..."
                    : "Gemini unavailable. Fallback analysis generated. Refreshing...";
            setTimeout(() => location.reload(), 600);
        } catch (error) {
            console.error(error);
            status.textContent = "Analysis request failed. Check API key/server logs.";
            button.disabled = false;
        }
    });
}

function bindLivePolling() {
    const meta = document.getElementById("analysis-meta");
    if (!meta) return;

    const status = document.getElementById("analysis-status");
    let currentTimestamp = meta.dataset.timestamp || "";
    let currentSignalCount = Number(meta.dataset.signalCount || "0");

    setInterval(async () => {
        try {
            const response = await fetch("/api/analysis", { cache: "no-store" });
            if (!response.ok) return;

            const payload = await response.json();
            const latestTimestamp = payload.timestamp_utc || "";
            const latestSignals = payload.command_center?.signals || [];
            const latestSignalCount = latestSignals.length;

            const changedByTimestamp = currentTimestamp && latestTimestamp && latestTimestamp !== currentTimestamp;
            const changedByCount = latestSignalCount !== currentSignalCount;

            if (changedByTimestamp || changedByCount) {
                if (status) {
                    status.textContent = "New signal ingested. Refreshing dashboard...";
                }
                setTimeout(() => location.reload(), 500);
                return;
            }
            currentTimestamp = latestTimestamp || currentTimestamp;
            currentSignalCount = latestSignalCount;
        } catch (error) {
            console.error("Live polling failed:", error);
        }
    }, 7000);
}

let currentAlertAudio = null;
let alertRequestInFlight = false;

function buildAlertMessage(level) {
    if (level === "Critical") {
        return "Critical emergency detected. Dispatch rescue and medical units now.";
    }
    if (level === "High") {
        return "High risk signal detected. Rescue team should move immediately.";
    }
    if (level === "Low") {
        return "Low risk signal. Continue monitoring.";
    }
    if (level === "Misinformation") {
        return "Potential misinformation signal. Verify through trusted channels before deployment.";
    }
    return "Signal received. Monitoring ongoing.";
}

function playFallbackSpeech(message, level) {
    const speech = new SpeechSynthesisUtterance(message);
    speech.rate = 1;
    speech.pitch = level === "Critical" ? 0.92 : 1;
    speech.volume = 1;

    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
}

async function playAlert(level) {
    const message = buildAlertMessage(level);
    const status = document.getElementById("analysis-status");
    if (alertRequestInFlight) {
        if (status) {
            status.textContent = "Voice alert already generating. Please wait...";
        }
        return;
    }
    alertRequestInFlight = true;

    try {
        if (status) {
            status.textContent = "Generating ElevenLabs voice alert...";
        }
        const response = await fetch("/api/voice-alert", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: message })
        });

        if (!response.ok) {
            let detail = "ElevenLabs unavailable";
            try {
                const errBody = await response.json();
                if (errBody && errBody.detail) {
                    detail = String(errBody.detail);
                }
            } catch (_) {
                // Ignore parse issues and keep generic message.
            }
            throw new Error(detail);
        }

        const blob = await response.blob();
        if (currentAlertAudio) {
            currentAlertAudio.pause();
        }

        const audioUrl = URL.createObjectURL(blob);
        currentAlertAudio = new Audio(audioUrl);
        currentAlertAudio.onended = () => URL.revokeObjectURL(audioUrl);
        await currentAlertAudio.play();
        if (status) {
            status.textContent = "Voice alert played.";
        }
    } catch (error) {
        if (status) {
            status.textContent = `${error.message}. Using browser voice alert.`;
        }
        playFallbackSpeech(message, level);
    } finally {
        alertRequestInFlight = false;
    }
}
