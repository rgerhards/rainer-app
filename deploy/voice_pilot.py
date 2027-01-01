"""Standalone rg-ws pilot, outside the Django image. No request or audio logs."""
import ctypes
import gc
import hmac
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

PROMPT = """Trenne Aufgabe und Zeit wortgetreu als JSON. Alle Mengen im Titel behalten. Ohne Zeit: null.
Montags um 9 Uhr Peter besuchen. => {"titel":"Peter besuchen","zeitangabe":"Montags um 9 Uhr"}
Am Montag um 9 Uhr Peter besuchen. => {"titel":"Peter besuchen","zeitangabe":"Am Montag um 9 Uhr"}
Jeden zweiten Mittwoch um 8 Uhr Müll rausbringen. => {"titel":"Müll rausbringen","zeitangabe":"Jeden zweiten Mittwoch um 8 Uhr"}
Drei Äpfel kaufen. => {"titel":"Drei Äpfel kaufen","zeitangabe":null}"""

TIME_PROMPT = """Zeit als JSON. tag: Wochentag oder null. zeit: HH:MM oder null. wochen: 0 einmalig, 1 wöchentlich, 2 zweiwöchentlich usw. Ohne Wiederholung immer 0. Halb neun ist 08:30.
Montag um 9 Uhr => {"tag":"Montag","zeit":"09:00","wochen":0}
Am Mittwoch um 19 Uhr => {"tag":"Mittwoch","zeit":"19:00","wochen":0}
Montags um 9 Uhr => {"tag":"Montag","zeit":"09:00","wochen":1}
Jeden zweiten Mittwoch um 8 Uhr => {"tag":"Mittwoch","zeit":"08:00","wochen":2}
Donnerstags um halb zehn => {"tag":"Donnerstag","zeit":"09:30","wochen":1}
Freitags => {"tag":"Freitag","zeit":null,"wochen":1}"""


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


def _ask(prompt, text, trace):
    request = dict(messages=[{"role": "system", "content": prompt}, {"role": "user", "content": text}],
                   temperature=0, max_tokens=128, response_format={"type": "json_object"})
    result = model.get().create_chat_completion(**request)
    if trace is not None:
        trace.update(request=request, response=result)
    answer = json.loads(result["choices"][0]["message"]["content"])
    if not isinstance(answer, dict):
        raise ValueError
    return answer


def evaluate(data, audio, *, transcribe_only=False, trace=None):
    start = time.monotonic()
    text = transcribe(data) if audio else data.decode().strip()
    if not 0 < len(text) <= 500:
        raise ValueError
    split = time.monotonic()
    if transcribe_only:
        return dict(text=text, asr_ms=round((split-start)*1000))
    first = _ask(PROMPT, text, trace)
    title = first.get("titel")
    if not isinstance(title, str) or not title.strip():
        raise ValueError
    fragment = first.get("zeitangabe")
    task = dict(titel=title.strip(), erinnerung=None, frist=None)
    if isinstance(fragment, str) and fragment.strip().lower() not in ("", "null") and len(fragment) <= 500:
        second = trace.setdefault("time", {}) if trace is not None else None
        try:
            timing = _ask(TIME_PROMPT, fragment.strip(), second)
        except (ValueError, KeyError, TypeError, IndexError):
            # The original transcript remains available to the date parser.
            timing = {}
        task["zeitplan"] = {key: timing.get(key) for key in ("tag", "zeit", "wochen")}
        task["erinnerung"] = fragment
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
        if self.path == "/diagnostic":
            token = os.environ.get("VOICE_DIAGNOSTIC_TOKEN", "")
            if len(token) < 32 or not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()
            ):
                self.send_error(403)
                return
            self._process("/diagnostic", False)
            return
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
        trace = {} if path == "/diagnostic" else None
        status = 200
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 2097152:
                raise ValueError
            if transcribe_only and not audio:
                raise ValueError
            result = evaluate(self.rfile.read(size), audio, transcribe_only=transcribe_only, trace=trace)
            if trace is not None:
                result["_trace"] = trace
            body = json.dumps(result).encode()
        except (ValueError, TypeError, IndexError, KeyError, av.error.FFmpegError):
            if not trace:
                self.send_error(422)
                return
            status = 422
            body = json.dumps({"_trace": trace}).encode()
        finally:
            if audio and whisper.last_used >= started:
                whisper.touch()
            if model.last_used >= started:
                model.touch()
            # Release cyclic PyAV references and decoder threads between uploads.
            gc.collect()
        self.send_response(status)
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
