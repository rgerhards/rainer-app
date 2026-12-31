"""Verify the bundled speech service from /pilot without starting its server."""

import json
import os
import ssl
import sys


def main():
    # Read before faster-whisper imports Hugging Face Hub.
    os.environ["HF_HUB_OFFLINE"] = "1"

    stage = "import speech service dependencies"
    try:
        import voice_pilot

        stage = "load the TLS certificate and matching private key"
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain("voice.pem", "voice.key", password="")

        stage = "load Whisper Small from the local cache"
        voice_pilot.whisper.get()

        stage = "load Qwen 3B from the local model file"
        voice_pilot.model.get()

        stage = "evaluate a short task and validate the JSON response"
        result = voice_pilot.evaluate(b"Milch kaufen", audio=False)
        task = result.get("task")
        if (
            not isinstance(result.get("text"), str)
            or not isinstance(task, dict)
            or not isinstance(task.get("titel"), str)
            or not task["titel"].strip()
            or any(key not in task or not isinstance(task[key], (str, type(None)))
                   for key in ("erinnerung", "frist"))
            or any(type(result.get(key)) is not int or result[key] < 0
                   for key in ("asr_ms", "llm_ms"))
        ):
            raise ValueError("Unexpected response shape")
        json.dumps(result, allow_nan=False)
    except Exception as error:
        print(f"Speech service smoke check failed: {stage} ({type(error).__name__})", file=sys.stderr)
        return 1

    print("Speech service smoke check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
