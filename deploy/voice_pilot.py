"""Standalone rg-ws pilot, outside the Django image. No request or audio logs."""
import gc
import io
import json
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
    segments, _ = whisper.transcribe(np.concatenate(samples), language="de", beam_size=3)
    return "".join(segment.text for segment in segments).strip()


def evaluate(data, audio):
    start = time.monotonic()
    text = transcribe(data) if audio else data.decode().strip()
    if not 0 < len(text) <= 500:
        raise ValueError
    split = time.monotonic()
    result = model.create_chat_completion(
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

    def do_POST(self):
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 2097152:
                raise ValueError
            result = evaluate(self.rfile.read(size), self.headers["Content-Type"] != "text/plain")
            body = json.dumps(result).encode()
        except (ValueError, TypeError, IndexError, KeyError, av.error.FFmpegError):
            self.send_error(422)
            return
        finally:
            # Release cyclic PyAV references and decoder threads between uploads.
            gc.collect()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(HTTPServer):
    def verify_request(self, request, address):
        return address[0] == "172.19.2.2"

    def finish_request(self, request, client_address):
        request.settimeout(8)
        with context.wrap_socket(request, server_side=True) as secure:
            super().finish_request(secure, client_address)

    def handle_error(self, request, client_address):
        print("Voice request failed", flush=True)


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("voice.pem", "voice.key")
    whisper = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=4)
    model = Llama(model_path="three.gguf", n_ctx=1536, n_threads=6, n_threads_batch=6,
                  chat_format="chatml", verbose=False)
    with Server(("0.0.0.0", 18473), Handler) as server:
        server.serve_forever()
