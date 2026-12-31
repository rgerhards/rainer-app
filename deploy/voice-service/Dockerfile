FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 \
    PYTHONPATH=/pilot OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4
WORKDIR /pilot
COPY deploy/voice-service/requirements.lock .
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    --require-hashes --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu \
    -r requirements.lock && python -m pip check
COPY deploy/voice_pilot.py deploy/voice-service/smoke.py deploy/voice-service/health.py tasks/voice.pem ./
RUN chmod 644 voice.pem voice_pilot.py smoke.py health.py
USER 1000:1000
EXPOSE 18473
CMD ["nice","-n","15","python","-Bu","voice_pilot.py"]
