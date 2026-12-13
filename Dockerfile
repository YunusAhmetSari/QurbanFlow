# ── QurbanFlow – Docker Image ────────────────────────────────────────────────
# Python 3.11 + FFmpeg für Video-Assembly
# ─────────────────────────────────────────────────────────────────────────────

# Feste Basis (Debian 12 "bookworm"), damit ein Rebuild nicht plötzlich
# eine andere FFmpeg-/Python-Version mitbringt
FROM python:3.11-slim-bookworm

# Feste uv-Version (statt :latest) → reproduzierbare Builds
COPY --from=ghcr.io/astral-sh/uv:0.8.22 /uv /uvx /bin/

# FFmpeg installieren (macht das komplette Video-Rendering)
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Eigener Benutzer: der Bot läuft nicht als root. UID 1000 gilt nur ohne lokalen
# API-Server – sonst übernimmt das Startskript dessen Benutzer-ID (meist 101)
RUN groupadd --gid 1000 qurbanflow && \
    useradd --uid 1000 --gid qurbanflow --no-create-home --shell /usr/sbin/nologin qurbanflow

# Arbeitsverzeichnis
WORKDIR /app

# Dependencies zuerst (Docker-Caching)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# Projektdateien kopieren
COPY config.py .
COPY bot/ bot/
COPY core/ core/
COPY Vorlagen/ Vorlagen/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Spender-, PDF- und Daten-Verzeichnis erstellen (werden als Volumes gemountet)
RUN mkdir -p /app/Spender /app/PDFs /app/data && \
    chown qurbanflow:qurbanflow /app/Spender /app/PDFs /app/data && \
    chmod +x /usr/local/bin/docker-entrypoint.sh

# Virtual Environment in PATH aufnehmen, Ausgaben sofort ins Log
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# Das Startskript passt einmalig die Rechte der Volumes an und startet den Bot
# dann ohne root-Rechte (siehe docker-entrypoint.sh)
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-m", "bot.telegram_bot"]
