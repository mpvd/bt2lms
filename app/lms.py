"""Minimal LMS (Lyrion) JSON-RPC client."""
import aiohttp


def base(addr: str) -> str:
    addr = addr.strip().rstrip("/")
    return addr if "://" in addr else "http://" + addr


async def rpc(addr: str, player: str, cmd: list):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s:
        async with s.post(base(addr) + "/jsonrpc.js",
                          json={"id": 1, "method": "slim.request", "params": [player, cmd]}) as r:
            r.raise_for_status()
            return (await r.json()).get("result", {})


async def players(addr: str):
    res = await rpc(addr, "", ["players", 0, 99])
    return [{"id": p["playerid"], "name": p["name"]} for p in res.get("players_loop", [])]


async def preview(addr: str, player: str, playlist_url: str, title: str):
    """Like lms-kontrol: 'playlist preview' keeps the queue; stopping the preview brings it back."""
    await rpc(addr, player, ["playlist", "preview", f"url:{playlist_url}", f"title:{title}"])


async def stop_preview(addr: str, player: str):
    await rpc(addr, player, ["playlist", "preview", "cmd:stop"])


async def status(addr: str, player: str) -> dict:
    """mode (play/pause/stop), power, the URL of the current entry, repeat/shuffle and volume (None if unknown)."""
    res = await rpc(addr, player, ["status", "-", 1, "tags:u"])
    loop = res.get("playlist_loop") or [{}]
    return {"mode": res.get("mode", ""), "power": bool(int(res.get("power", 1))), "url": loop[0].get("url", ""),
            "repeat": int(res.get("playlist repeat", 0)), "shuffle": int(res.get("playlist shuffle", 0)),
            "volume": abs(int(res["mixer volume"])) if res.get("mixer volume") is not None else None}


async def command(addr: str, player: str, cmd: list):
    await rpc(addr, player, cmd)
