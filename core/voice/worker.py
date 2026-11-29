"""Proceso de la voz: escucha, transcribe y habla. Lee órdenes JSON por la entrada y escribe eventos por la salida.

Órdenes: `escucha` (pulsar para hablar), `di` (texto), `calla`. Eventos: `listo`, `escuchando`, `transcribiendo`, `texto`
(con `pulsado`: si vino de pulsar la tecla o de oír «Diógenes»), `nada` y `error`. El audio no se guarda en disco.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from core import privacy
from core.voice.text import after_wake_word, sentences, speakable

RATE = 16000
BLOCK = 1600  # 0,1 s
SILENCE_SECONDS = 0.9
MAX_SECONDS = 20
WAIT_SECONDS = 6  # sin oír nada tras pulsar, se deja de escuchar
VOICES = Path("data/voces")
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx"


def emit(**event: Any) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def ensure_voice() -> Path:
    """La voz de Piper, descargada la primera vez (63 MB)."""
    import httpx

    VOICES.mkdir(parents=True, exist_ok=True)
    model = VOICES / VOICE_URL.rsplit("/", 1)[1]
    for url, file in ((VOICE_URL + ".json", Path(f"{model}.json")), (VOICE_URL, model)):
        if file.exists():
            continue
        part = file.with_suffix(".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response, part.open("wb") as out:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                out.write(chunk)
        part.replace(file)
    return model


class Ears:
    def __init__(self) -> None:
        from faster_whisper import WhisperModel

        size = os.environ.get("DIOGENES_STT", "small")
        # en la CPU a propósito: la gráfica es para el modelo que piensa
        self._model = WhisperModel(
            size, device="cpu", compute_type="int8", cpu_threads=6, download_root="data/voces/whisper"
        )

    def text(self, audio: Any) -> str:
        language = os.environ.get("DIOGENES_IDIOMA") or "es"
        segments, _ = self._model.transcribe(
            audio,
            language=None if language == "auto" else language,
            beam_size=3,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt="Diógenes, abre Spotify. Busca en YouTube. Cierra Steam.",
        )
        return " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.7).strip()


class Mouth:
    def __init__(self) -> None:
        from piper import PiperVoice

        self._voice = PiperVoice.load(str(ensure_voice()))
        self._queue: queue.Queue[tuple[int, str]] = queue.Queue()
        self._turn = 0
        self.speaking = False
        threading.Thread(target=self._loop, daemon=True).start()

    def say(self, text: str) -> None:
        for sentence in sentences(speakable(text)):
            self._queue.put((self._turn, sentence))

    def hush(self) -> None:
        self._turn += 1  # lo que hubiera en cola es de un turno viejo

    def synthesize(self, sentence: str) -> tuple[Any, int]:
        import numpy as np

        chunks = list(self._voice.synthesize(sentence))
        return np.concatenate([c.audio_int16_array for c in chunks]), chunks[0].sample_rate

    def _loop(self) -> None:
        import sounddevice as sd

        while True:
            turn, sentence = self._queue.get()
            if turn != self._turn:
                continue
            try:
                audio, rate = self.synthesize(sentence)
                self.speaking = True
                with sd.OutputStream(samplerate=rate, channels=1, dtype="int16") as out:
                    for i in range(0, len(audio), rate // 10):
                        if turn != self._turn:
                            out.abort()
                            break
                        out.write(audio[i : i + rate // 10].reshape(-1, 1))
            except Exception as exc:  # noqa: BLE001  sin altavoz se sigue sin voz
                emit(ev="error", texto=f"no puedo hablar ({type(exc).__name__})")
            finally:
                self.speaking = False


class Recorder:
    """Corta el audio en frases por volumen. Ignora lo que oye mientras Diogenes habla, para no contestarse solo."""

    def __init__(self, ears: Ears, mouth: Mouth, always: bool) -> None:
        self._ears, self._mouth, self._always = ears, mouth, always
        self._blocks: queue.Queue[Any] = queue.Queue(maxsize=600)
        self.pressed = threading.Event()

    def _callback(self, data: Any, _frames: int, _time: Any, _status: Any) -> None:
        if self._always or self.pressed.is_set():
            try:
                self._blocks.put_nowait(data[:, 0].copy())
            except queue.Full:
                pass

    def run(self) -> None:
        import sounddevice as sd

        while True:
            if not self._always:
                self.pressed.wait()
            try:
                with sd.InputStream(
                    samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=self._callback
                ):
                    self._phrase()
            except Exception as exc:  # noqa: BLE001  (se avisa y se sigue)
                emit(ev="error", texto=f"no puedo escuchar ({type(exc).__name__})")
                self.pressed.clear()
                time.sleep(2)

    def _phrase(self) -> None:
        import numpy as np

        while not self._blocks.empty():
            self._blocks.get_nowait()
        noise = 0.004
        kept: list[Any] = []
        before: list[Any] = []
        quiet, started, waited = 0, False, time.monotonic()
        announced = False
        while True:
            if self.pressed.is_set() and not announced:
                emit(ev="escuchando")
                announced, waited = True, time.monotonic()
            try:
                block = self._blocks.get(timeout=1)
            except queue.Empty:
                block = np.zeros(BLOCK, dtype="float32")
            if self._mouth.speaking:
                kept, started = [], False
                continue
            level = float(np.sqrt(np.mean(block**2)))
            loud = level > max(noise * 3, 0.008)
            if not started:
                noise = 0.95 * noise + 0.05 * level
                before = [*before[-4:], block]
                if loud:
                    started, kept, quiet = True, list(before), 0
                elif announced and time.monotonic() - waited > WAIT_SECONDS:
                    self.pressed.clear()
                    emit(ev="nada")
                    return
                continue
            kept.append(block)
            quiet = 0 if loud else quiet + 1
            if quiet >= SILENCE_SECONDS * 10 or len(kept) >= MAX_SECONDS * 10:
                break
        pressed = self.pressed.is_set()
        self.pressed.clear()
        if len(kept) - quiet < 3:
            if pressed:
                emit(ev="nada")
            return
        if pressed:
            emit(ev="transcribiendo")
        text = self._ears.text(np.concatenate(kept))
        order = text if pressed else after_wake_word(text)
        if order:
            emit(ev="texto", texto=unicodedata.normalize("NFC", order), pulsado=pressed)
        elif pressed:
            emit(ev="nada")


def main() -> int:
    try:
        privacy.silence_onnx()
        mouth, ears = Mouth(), Ears()
    except Exception as exc:  # noqa: BLE001  (se avisa y se sigue)
        emit(ev="error", texto=f"la voz no arranca ({type(exc).__name__}: {str(exc)[:120]})")
        return 1
    recorder = Recorder(ears, mouth, always=os.environ.get("DIOGENES_ESCUCHA_SIEMPRE") == "1")
    threading.Thread(target=recorder.run, daemon=True).start()
    emit(ev="listo")
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        command = message.get("cmd")
        if command == "escucha":
            mouth.hush()
            recorder.pressed.set()
        elif command == "di":
            mouth.say(str(message.get("texto", "")))
        elif command == "calla":
            mouth.hush()
            recorder.pressed.clear()
    return 0


if __name__ == "__main__":
    sys.exit(main())
