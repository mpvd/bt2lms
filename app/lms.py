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


async def play(addr: str, player: str, url: str, title: str):
    await rpc(addr, player, ["playlist", "play", url, title])


async def stop(addr: str, player: str):
    await rpc(addr, player, ["stop"])
