FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates tzdata && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home keepalive \
    && install -d -o keepalive -g keepalive -m 700 /config /data
WORKDIR /srv
RUN mkdir demo && ffmpeg -nostdin -hide_banner -loglevel error \
    -f lavfi -i "testsrc=size=640x360:rate=24:decimals=1" -f lavfi -i "sine=frequency=440:sample_rate=48000" \
    -t 30 -threads 2 -c:v libx264 -profile:v baseline -level 3.0 -pix_fmt yuv420p -preset veryfast -crf 23 -g 48 \
    -c:a aac -ac 2 -b:a 96k -af volume=0.12 -movflags +faststart demo/demo.mp4 \
    && ffmpeg -nostdin -hide_banner -loglevel error -ss 1 -i demo/demo.mp4 -frames:v 1 demo/poster.jpg
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist public/
USER keepalive
EXPOSE 18080 18096
CMD ["python", "-B", "-m", "backend.serve"]
