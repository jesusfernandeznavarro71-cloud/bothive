FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=12000 \
    BOTHIVE_RELOAD=0

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg nodejs npm ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 12000
CMD ["python", "run.py"]
