# syntax=docker/dockerfile:1

# ---------------------------------------------------------------- base
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# ---------------------------------------------------------------- test
# docker build --target test .   -> runs the full suite (including real Tesseract OCR)
FROM base AS test
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY . .
RUN python -m pytest -q

# ---------------------------------------------------------------- runtime
FROM base AS runtime
COPY app ./app
COPY scripts ./scripts
COPY main.py ./
RUN useradd --create-home --uid 10001 bot \
    && mkdir -p /app/data \
    && chown -R bot:bot /app/data
USER bot
ENV DATABASE_PATH=/app/data/bot.sqlite3
VOLUME ["/app/data"]
STOPSIGNAL SIGTERM
CMD ["python", "main.py"]
