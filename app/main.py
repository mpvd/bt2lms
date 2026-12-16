"""bt2lms – Bluetooth speaker front end for Lyrion Music Server (HTTP part)."""
import asyncio
import base64
import json
import logging
import os
import re
import socket
import time
from pathlib import Path
from urllib.parse import urlparse

from aiohttp import web

import lms
import melody

ARTIST = "mpvd"       # what LMS shows besides the title (same scheme as lms-kontrol)
ALBUM = "bt2lms"
ICY_METAINT = 8192
IDLE_RELEASE = 20   # seconds a paused/stopped test melody may wait before the queue is given back

log = logging.getLogger("bt2lms")
CONFIG = Path(os.environ.get("CONFIG_DIR", "/config")) / "settings.json"
STATIC = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8090"))
DEFAULTS = {
    "lms_url": os.environ.get("LMS_URL", ""),
    "player_id": os.environ.get("PLAYER_ID", ""),
    "bt_name": os.environ.get("BT_NAME", "LMS"),
    "bitrate": 256,
    "stop_on_disconnect": True,
    "auto_play": True,        # start the player on connect; off = start when audio arrives
    "stream_url": "",         # empty = detect automatically
}


class Broadcaster:
    """Fans MP3 chunks out to all connected /stream.mp3 clients."""
    def __init__(self):
        self.clients: set[asyncio.Queue] = set()

    def push(self, chunk: bytes):
        for q in list(self.clients):
            if q.full():
                try:
                    q.get_nowait()          # slow client: drop oldest
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(chunk)


class App:
    def __init__(self):
        self.settings = dict(DEFAULTS)
        if CONFIG.exists():
            self.settings.update(json.loads(CONFIG.read_text()))
        self.bc = Broadcaster()
        # Bluetooth side (bt.py, later) fills this; None values = nothing connected.
        self.bt = {"adapter": None, "device": None, "codec": None, "pairing_until": 0, "paired": []}
        self.streaming = False
        self.testing = None      # {"until": monotonic end, "seen": bool} while the test melody runs
        self.test_mp3 = b""
        self.events: set[asyncio.Queue] = set()

    def save(self):
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(self.settings, indent=2))

    def auto_url(self, request=None) -> str:
        host = "localhost"
        try:
            target = urlparse(lms.base(self.settings["lms_url"])).hostname or "192.0.2.1"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                host = s.getsockname()[0]
        except OSError:
            if request is not None:
                host = request.host.split(":")[0]
        return f"http://{host}:{PORT}/stream.mp3"

    def stream_url(self, request=None) -> str:
        return self.settings["stream_url"] or self.auto_url(request)

    async def status(self) -> dict:
        lms_ok, name = False, ""
        if self.settings["lms_url"]:
            try:
                pl = await lms.players(self.settings["lms_url"])
                lms_ok = True
                name = next((p["name"] for p in pl if p["id"] == self.settings["player_id"]), "")
            except Exception:
                pass
        return {"adapter": self.bt["adapter"], "device": self.bt["device"], "codec": self.bt["codec"],
                "pairing_until": self.bt["pairing_until"], "paired": self.bt["paired"],
                "streaming": self.streaming, "testing": self.testing is not None, "lms_ok": lms_ok,
                "player": {"id": self.settings["player_id"], "name": name}}

    def notify(self):
        for q in self.events:
            q.put_nowait(1)


S = App()


@web.middleware
async def auth(request, handler):
    cred = os.environ.get("BASIC_AUTH")
    if cred:
        want = "Basic " + base64.b64encode(cred.encode()).decode()
        if request.headers.get("Authorization") != want:
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="bt2lms"'})
    return await handler(request)


routes = web.RouteTableDef()


@routes.get("/")
async def index(_):
    return web.FileResponse(STATIC / "index.html")


@routes.get("/api/status")
async def api_status(_):
    return web.json_response(await S.status())


@routes.get("/api/settings")
async def api_settings(request):
    return web.json_response({**S.settings, "stream_url_auto": S.auto_url(request)})


@routes.post("/api/settings")
async def api_settings_set(request):
    data = await request.json()
    for k, d in DEFAULTS.items():
        if k in data:
            S.settings[k] = bool(data[k]) if isinstance(d, bool) else type(d)(data[k])
    S.save()
    S.notify()
    return web.json_response({"ok": True})


@routes.get("/api/players")
async def api_players(_):
    try:
        return web.json_response(await lms.players(S.settings["lms_url"]))
    except Exception as e:
        return web.json_response({"error": str(e)}, status=502)


def m3u(location: str, title: str) -> bytes:
    """One-entry playlist; LMS reads artist and album only from '#EXTINF:secs,<artist> - <album> - <title>'."""
    def field(t):
        return " ".join(re.sub(r"[<>]", " ", t).split())
    return (f"#EXTM3U\n#EXTINF:-1,<{field(ARTIST)}> - <{field(ALBUM)}> - <{field(title)}>\n{location}\n").encode()


def icy_block(title: str, cover: str) -> bytes:
    text = f"StreamTitle='{title.replace(chr(39), chr(0x2019))}';StreamUrl='{cover}';".encode()[:255 * 16]
    n = (len(text) + 15) // 16
    return bytes([n]) + text.ljust(n * 16, b"\0")


@routes.post("/api/test")
async def api_test(request):
    s = S.settings
    if not (s["lms_url"] and s["player_id"]):
        return web.json_response({"error": "no player selected"}, status=400)
    try:
        if (await request.json()).get("action") == "stop":
            S.testing = None
            await lms.stop_preview(s["lms_url"], s["player_id"])
        else:
            url = S.stream_url(request).replace("/stream.mp3", "/test.m3u")
            await lms.preview(s["lms_url"], s["player_id"], url, "Ode an die Freude (Test)")
            S.testing = {"start": time.monotonic()}
    except Exception as e:
        return web.json_response({"error": str(e)}, status=502)
    S.notify()
    return web.json_response({"ok": True})


async def watch_test():
    """Keeps the GUI in step with the player: the test melody counts as running while the player plays it, whoever
    pressed play (GUI or the player itself). Pause/stop at the player only ends the display; the queue is given
    back ("preview cmd:stop", as lms-kontrol does) when the melody ended by itself or something else took over."""
    while True:
        await asyncio.sleep(1)
        s = S.settings
        if not (s["lms_url"] and s["player_id"]):
            continue
        now, t = time.monotonic(), S.testing
        try:
            st = await lms.status(s["lms_url"], s["player_id"])
        except Exception:
            continue
        is_test = st["power"] and "/test.mp3" in st["url"]
        playing = is_test and st["mode"] == "play"
        if is_test and not playing:           # preview left standing after pause/stop at the player
            idle = S.__dict__.setdefault("idle_since", now)
            if now - idle > IDLE_RELEASE and not t:
                S.idle_since = None
                try:
                    await lms.stop_preview(s["lms_url"], s["player_id"])
                except Exception:
                    pass
                continue
        else:
            S.idle_since = None
        if playing:
            if not t:
                S.testing = {"start": now}
                S.notify()
            else:
                t["seen"] = True
            continue
        if not t or (now - t["start"] < 6 and not t.get("seen")):
            continue                      # just started from the GUI, player not playing yet
        S.testing = None
        S.notify()
        if not is_test or now - t["start"] >= melody.SECONDS - 1:
            try:
                await lms.stop_preview(s["lms_url"], s["player_id"])
            except Exception:
                pass


@routes.get("/test.m3u")
async def test_m3u(request):
    loc = S.stream_url(request).replace("/stream.mp3", "/test.mp3")
    return web.Response(body=m3u(loc, "Ode an die Freude (Test)"), content_type="audio/x-mpegurl")


@routes.get("/stream.m3u")
async def stream_m3u(request):
    return web.Response(body=m3u(S.stream_url(request), S.bt["device"] or S.settings["bt_name"]),
                        content_type="audio/x-mpegurl")


@routes.get("/cover.png")
async def cover(_):
    return web.FileResponse(STATIC / "cover.png")


@routes.get("/favicon.svg")
async def favicon(_):
    return web.FileResponse(STATIC / "favicon.svg")


class Icy:
    """Inserts Shoutcast metadata (title + cover address) after every ICY_METAINT bytes of sound."""
    def __init__(self, title: str, cover: str):
        self.pos, self.block = 0, icy_block(title, cover)

    def feed(self, data: bytes) -> bytes:
        out = bytearray()
        while data:
            take = data[:ICY_METAINT - self.pos]
            out += take; self.pos += len(take); data = data[len(take):]
            if self.pos == ICY_METAINT:
                out += self.block; self.block = b"\0"; self.pos = 0
        return bytes(out)


def start_icy(request, title: str):
    if request.headers.get("Icy-MetaData") != "1":
        return None, {}
    cover = S.auto_url(request).replace("/stream.mp3", "/cover.png")
    return Icy(title, cover), {"icy-metaint": str(ICY_METAINT)}


@routes.get("/test.mp3")
async def test_mp3(request):
    icy, extra = start_icy(request, "Ode an die Freude (Test)")
    resp = web.StreamResponse(headers={"Content-Type": "audio/mpeg", "icy-name": ALBUM, **extra})
    await resp.prepare(request)
    try:
        for i in range(0, len(S.test_mp3), 4096):
            chunk = S.test_mp3[i:i + 4096]
            await resp.write(icy.feed(chunk) if icy else chunk)
    except ConnectionResetError:
        pass
    return resp


@routes.get("/stream.mp3")
async def stream(request):
    icy, extra = start_icy(request, S.bt["device"] or S.settings["bt_name"])
    resp = web.StreamResponse(headers={"Content-Type": "audio/mpeg", "Cache-Control": "no-cache",
                                       "icy-name": ALBUM, **extra})
    await resp.prepare(request)
    q: asyncio.Queue = asyncio.Queue(maxsize=64)
    S.bc.clients.add(q)
    try:
        while True:
            data = await q.get()
            await resp.write(icy.feed(data) if icy else data)
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        S.bc.clients.discard(q)
    return resp


@routes.get("/api/events")
async def events(request):
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    await resp.prepare(request)
    q: asyncio.Queue = asyncio.Queue()
    S.events.add(q)
    try:
        while True:
            await resp.write(b"data: " + json.dumps(await S.status()).encode() + b"\n\n")
            try:
                await asyncio.wait_for(q.get(), 5)   # also refresh every 5 s (LMS reachability)
            except asyncio.TimeoutError:
                pass
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        S.events.discard(q)
    return resp


async def on_start(app):
    app["watch"] = asyncio.create_task(watch_test())
    S.test_mp3 = await asyncio.get_running_loop().run_in_executor(None, melody.make_mp3)


def main():
    logging.basicConfig(level=logging.INFO)
    app = web.Application(middlewares=[auth])
    app.add_routes(routes)
    app.on_startup.append(on_start)
    web.run_app(app, port=PORT, print=None)


if __name__ == "__main__":
    main()
