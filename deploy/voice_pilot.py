"""Standalone rg-ws pilot, outside the Django image. No request or audio logs."""
import ctypes
import gc
import io
import json
import os
import ssl
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import av
import numpy as np
from faster_whisper import WhisperModel
from llama_cpp import Llama

PROMPT = """Extrahiere aus dem Diktat genau eine Aufgabe als JSON.
titel: kurz ohne Termine. erinnerung: wann erinnert werden soll. frist: bis wann die Aufgabe erledigt sein muss.
Behalte relative Tage bei. Keine Angaben erfinden. Fehlende Werte sind null.
"Bis Montag das Auto waschen. Erinnere mich am Samstag um 11 Uhr."
{"titel":"Auto waschen","erinnerung":"Samstag 11:00","frist":"Montag"}
"Milch kaufen"
{"titel":"Milch kaufen","erinnerung":null,"frist":null}
"Erinnere mich morgen um acht Uhr den Müll rauszubringen"
{"titel":"Müll rausbringen","erinnerung":"morgen 08:00","frist":null}"""


class IdleModel:
    """Only accessed by the single-threaded HTTPServer between or during requests."""

    def __init__(self, factory):
        self.factory = factory
        self.instance = None
        self.last_used = 0

    def get(self):
        if self.instance is None:
            self.instance = self.factory()
        self.touch()
        return self.instance

    def touch(self):
        self.last_used = time.monotonic()

    def expire(self):
        if self.instance is None or time.monotonic() - self.last_used < 600:
            return False
        instance, self.instance = self.instance, None
        if hasattr(instance, "close"):
            instance.close()
        return True


whisper = IdleModel(lambda: WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=4))
model = IdleModel(lambda: Llama(model_path="three.gguf", n_ctx=1536, n_threads=6,
                                n_threads_batch=6, chat_format="chatml", verbose=False))


def transcribe(data):
    # Bound decoded samples even for highly compressed files.
    samples = []
    count = 0
    resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
    with av.open(io.BytesIO(data), options={"format_whitelist": "matroska,webm,ogg,wav,mov,mp4,m4a,3gp,3g2,mj2",
                                           "protocol_whitelist": "pipe"}) as source:
        for frame in source.decode(audio=0):
            for chunk in resampler.resample(frame):
                count += chunk.samples
                if count > 21 * 16000:
                    raise ValueError
                samples.append(chunk.to_ndarray().flatten())
    if count < 3200:
        raise ValueError
    segments, _ = whisper.get().transcribe(np.concatenate(samples), language="de", beam_size=3)
    return "".join(segment.text for segment in segments).strip()


def evaluate(data, audio, *, transcribe_only=False):
    start = time.monotonic()
    text = transcribe(data) if audio else data.decode().strip()
    if not 0 < len(text) <= 500:
        raise ValueError
    split = time.monotonic()
    if transcribe_only:
        return dict(text=text, asr_ms=round((split-start)*1000))
    result = model.get().create_chat_completion(
        messages=[{"role": "system", "content": PROMPT}, {"role": "user", "content": text}],
        temperature=0, max_tokens=128, response_format={"type": "json_object"},
    )
    task = json.loads(result["choices"][0]["message"]["content"])
    if not isinstance(task, dict) or not isinstance(task.get("titel"), str):
        raise ValueError
    for key in ("erinnerung", "frist"):
        value = task.get(key)
        task[key] = value if isinstance(value, str) and value.lower() not in ("null", "keine daten") else None
    return dict(text=text, task=task, asr_ms=round((split-start)*1000),
                llm_ms=round((time.monotonic()-split)*1000))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.client_address[0] != "127.0.0.1" or self.path != "/healthz":
            self.send_error(404)
            return
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        self._process("/", False)

    def do_PUT(self):
        # Older pilots interpret every POST with Qwen regardless of the path.
        self._process("/transcribe", True)

    def _process(self, path, transcribe_only):
        if self.client_address[0] != "172.19.2.2" or self.path != path:
            self.send_error(403)
            return
        started = time.monotonic()
        audio = self.headers["Content-Type"] != "text/plain"
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 2097152:
                raise ValueError
            if transcribe_only and not audio:
                raise ValueError
            result = evaluate(self.rfile.read(size), audio, transcribe_only=transcribe_only)
            body = json.dumps(result).encode()
        except (ValueError, TypeError, IndexError, KeyError, av.error.FFmpegError):
            self.send_error(422)
            return
        finally:
            if audio and whisper.last_used >= started:
                whisper.touch()
            if model.last_used >= started:
                model.touch()
            # Release cyclic PyAV references and decoder threads between uploads.
            gc.collect()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


KEEP_LOADED = os.environ.get("VOICE_KEEP_LOADED") == "1"


class Server(HTTPServer):
    def service_actions(self):
        if KEEP_LOADED:
            return
        released = [name for name, slot in (("Whisper", whisper), ("Qwen", model)) if slot.expire()]
        if released:
            gc.collect()
            # Return unused allocator arenas to Linux in the Debian container.
            trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
            if trim:
                trim(0)
            print("Idle unload", *released, flush=True)

    def verify_request(self, request, address):
        return address[0] in {"172.19.2.2", "127.0.0.1"}

    def finish_request(self, request, client_address):
        request.settimeout(8)
        with context.wrap_socket(request, server_side=True) as secure:
            super().finish_request(secure, client_address)

    def handle_error(self, request, client_address):
        print("Voice request failed", flush=True)


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("voice.pem", "voice.key")
    with Server(("0.0.0.0", 18473), Handler) as server:
        server.serve_forever()
