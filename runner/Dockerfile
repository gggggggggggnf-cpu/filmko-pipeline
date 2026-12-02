FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg openssl ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir yt-dlp

WORKDIR /app
COPY app.py local_enc.sh flk-pub.pem ./
RUN chmod +x local_enc.sh

ENV WORK=/tmp/work PORT=7860
EXPOSE 7860
CMD ["python3", "/app/app.py"]
