import asyncio, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import lms
from player import Borrowed


class Fake:
    """A pretend LMS: keeps state, records commands."""
    def __init__(self, mode="play", power=True, url="http://x/other.mp3"):
        self.mode, self.power, self.url, self.log, self.repeat = mode, power, url, [], 2

    async def rpc(self, addr, player, cmd):
        self.log.append(cmd)
        if cmd[0] == "status":
            return {"mode": self.mode, "power": 1 if self.power else 0, "playlist_loop": [{"url": self.url}],
                    "playlist repeat": self.repeat, "playlist shuffle": 0}
        if cmd[:2] == ["playlist", "preview"]:
            if cmd[2] == "cmd:stop":
                self.url, self.mode = "http://x/queue.mp3", "stop"      # queue back, stopped
            else:
                self.url, self.mode, self.power = "http://x/stream.mp3", "play", True
        elif cmd[0] == "power":
            self.power = cmd[1] == "1"
        elif cmd[:2] == ["playlist", "repeat"]:
            self.repeat = int(cmd[2])
        elif cmd[0] == "stop":
            self.mode = "stop"
        elif cmd[0] == "play":
            self.mode = "play"
        return {}


def run(coro):
    return asyncio.run(coro)


class T(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f = Fake()
        lms.rpc = self.f.rpc
        self.s = {"lms_url": "x", "player_id": "p", "auto_play": True, "restore_enabled": True, "restore_limit_s": 300, "disconnect_delay_s": 0.05}
        self.b = Borrowed(self.s)

    async def wait(self):
        await asyncio.sleep(2.6)

    async def test_playing_before_resumes(self):
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected(); await self.wait()
        self.assertEqual((self.f.mode, self.f.power), ("play", True))

    async def test_repeat_restored(self):
        await self.b.bt_connected("u", "t"); self.assertEqual(self.f.repeat, 0)
        self.b.bt_disconnected(); await self.wait()
        self.assertEqual(self.f.repeat, 2)

    async def test_off_before_goes_off(self):
        self.f.mode, self.f.power = "stop", False
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected(); await self.wait()
        self.assertFalse(self.f.power)

    async def test_long_session_switches_off(self):
        await self.b.bt_connected("u", "t"); self.b.session_start -= 301
        self.b.bt_disconnected(); await self.wait()
        self.assertFalse(self.f.power)

    async def test_limit_zero_is_always_short(self):
        self.s["restore_limit_s"] = 0
        await self.b.bt_connected("u", "t"); self.b.session_start -= 600
        self.b.bt_disconnected(); await self.wait()
        self.assertEqual((self.f.mode, self.f.power), ("play", True))

    async def test_restore_off_stops(self):
        import player; player.STOP_DELAY = 0.05
        self.s["restore_enabled"] = False
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected(); await self.wait()
        self.assertEqual(self.f.mode, "stop"); self.assertIsNone(self.b.snapshot)

    async def test_reconnect_cancels(self):
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected()
        await self.b.bt_connected("u", "t"); await self.wait()
        self.assertIn("stream.mp3", self.f.url)

    async def test_hands_off_when_someone_else_plays(self):
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected(); self.f.url = "http://x/music.flac"
        before = len(self.f.log); await self.wait()
        self.assertNotIn(["playlist", "preview", "cmd:stop"], self.f.log[before:])


if __name__ == "__main__":
    unittest.main()
