"""Nada de telemetría: se apaga en todo lo que usamos, antes de importarlo. Los procesos hijos lo heredan."""

from __future__ import annotations

import os

OFF = {
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_HUB_DISABLE_UPDATE_CHECK": "1",
    "DO_NOT_TRACK": "1",
    "ANONYMIZED_TELEMETRY": "false",
    "OTEL_SDK_DISABLED": "true",
    "POSTHOG_DISABLED": "1",
    "ORT_DISABLE_TELEMETRY": "1",
    "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
}
# Un Chrome nuestro no manda métricas, ni fallos, ni sincroniza, ni llama a casa por su cuenta
CHROME = (
    "--disable-background-networking",
    "--disable-breakpad",
    "--disable-client-side-phishing-detection",
    "--disable-component-update",
    "--disable-crash-reporter",
    "--disable-default-apps",
    "--disable-domain-reliability",
    "--disable-features=OptimizationHints,MediaRouter,InterestFeedContentSuggestions,Translate",
    "--disable-sync",
    "--metrics-recording-only",
    "--no-pings",
)


def silence() -> None:
    os.environ.update(OFF)


def silence_onnx() -> None:
    """onnxruntime en Windows manda eventos de uso si no se le dice que no."""
    import onnxruntime

    onnxruntime.disable_telemetry_events()
