FROM python:3.12.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements-app.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 util-linux && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements-app.txt \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /var/lib/telegram-wrapped /output /imports \
    && chown app:app /var/lib/telegram-wrapped /output
COPY src/telegram_wrapped ./src/telegram_wrapped
COPY METRICS_CATALOG.md METRICS_DEFINITIONS.md ./
COPY docs/semantic/benchmark-results-v1.json ./docs/semantic/benchmark-results-v1.json
COPY docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint.sh
USER app
CMD ["python", "-m", "telegram_wrapped.local_ui", "--port", "8765", "--no-browser"]
