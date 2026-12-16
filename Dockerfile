FROM debian:stable-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        lame python3 python3-aiohttp \
    && rm -rf /var/lib/apt/lists/*
COPY app /app
WORKDIR /app
CMD ["python3", "-u", "main.py"]
