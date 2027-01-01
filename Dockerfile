FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends bubblewrap poppler-utils util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 rainer-app \
    && useradd --system --uid 10001 --gid 10001 --no-create-home rainer-app

COPY requirements.txt requirements-auth.txt requirements-purchases.txt requirements-health.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY manage.py ./
COPY accounts/ accounts/
COPY core/ core/
COPY purchases/ purchases/
COPY health/ health/
COPY lunch/ lunch/
COPY vacations/ vacations/
COPY tracks/ tracks/
COPY timeline/ timeline/
COPY investments/ investments/
COPY inflation/ inflation/
COPY tasks/ tasks/
COPY water/ water/
COPY rain/ rain/
COPY static/ static/
COPY templates/ templates/

RUN DJANGO_SECRET_KEY=collectstatic-build-placeholder \
    APP_ORIGIN=https://collectstatic.invalid \
    APP_MODULES="purchases health lunch vacations tracks timeline investments tasks water rain" \
    python manage.py collectstatic --noinput

USER 10001:10001
EXPOSE 8137
CMD ["gunicorn", "core.wsgi:application", "--bind", "0.0.0.0:8137", "--workers", "2", "--timeout", "60"]
