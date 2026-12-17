FROM debian:stable-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        bluez bluez-alsa-utils dbus lame python3 python3-aiohttp python3-dbus-fast \
    && rm -rf /var/lib/apt/lists/*
COPY app /app
WORKDIR /app
CMD ["python3", "-u", "main.py"]
