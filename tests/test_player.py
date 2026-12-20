import asyncio, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import lms
from player import Borrowed
from volkeys import KeyFilter, to_player, to_phone


class Fake:
    """A pretend LMS: keeps state, records commands."""
    def __init__(self, mode="play", power=True, url="http://x/other.mp3"):
        self.mode, self.power, self.url, self.log, self.repeat, self.volume = mode, power, url, [], 2, 35

    async def rpc(self, addr, player, cmd):
        self.log.append(cmd)
        if cmd[0] == "status":
            return {"mode": self.mode, "power": 1 if self.power else 0, "playlist_loop": [{"url": self.url}],
                    "playlist repeat": self.repeat, "playlist shuffle": 0, "mixer volume": self.volume}
        if cmd[:2] == ["playlist", "preview"]:
            if cmd[2] == "cmd:stop":
                self.url, self.mode = "http://x/queue.mp3", "stop"      # queue back, stopped
            else:
                self.url, self.mode, self.power = "http://x/stream.mp3", "play", True
        elif cmd[0] == "power":
            self.power = cmd[1] == "1"
        elif cmd[:2] == ["playlist", "repeat"]:
            self.repeat = int(cmd[2])
        elif cmd[:2] == ["mixer", "volume"]:
            self.volume = int(cmd[2])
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

    async def test_volume_restored_when_changed(self):
        await self.b.bt_connected("u", "t"); await self.b.volume_key(80, False)
        self.assertEqual(self.f.volume, 80)
        self.b.bt_disconnected(); await self.wait()
        self.assertEqual(self.f.volume, 35)

    async def test_volume_restored_before_preview_stops(self):
        await self.b.bt_connected("u", "t"); await self.b.volume_key(80, False)
        self.b.bt_disconnected(); await self.wait()
        vol, stop = (self.f.log.index(["mixer", "volume", "35"]), self.f.log.index(["playlist", "preview", "cmd:stop"]))
        self.assertLess(vol, stop)

    async def test_volume_untouched_no_mixer_command(self):
        await self.b.bt_connected("u", "t"); self.b.bt_disconnected(); await self.wait()
        self.assertFalse([c for c in self.f.log if c[0] == "mixer"])

    async def test_volume_not_restored_when_someone_else_plays(self):
        await self.b.bt_connected("u", "t"); await self.b.volume_key(80, False)
        self.b.bt_disconnected(); self.f.url = "http://x/music.flac"; await self.wait()
        self.assertEqual(self.f.volume, 80)

    async def test_mute_is_lifted_on_restore(self):
        await self.b.bt_connected("u", "t"); await self.b.volume_key(0, True)
        self.b.bt_disconnected(); await self.wait()
        self.assertIn(["mixer", "muting", "0"], self.f.log)

    async def test_key_before_player_borrowed_is_ignored(self):
        await self.b.volume_key(80, False)
        self.assertEqual(self.f.volume, 35)


class Keys(unittest.TestCase):
    """The safety rule: only real key presses reach the player."""
    def raw(self, level, mute=False):
        return ((level | (0x80 if mute else 0)) << 8) | level

    def test_first_value_after_connect_ignored(self):
        f = KeyFilter(100.0)
        self.assertIsNone(f.accept(self.raw(85), 100.2))

    def test_echo_of_own_set_ignored_even_twice_and_late(self):
        f = KeyFilter(100.0); f.accept(self.raw(85), 100.2)
        f.set_own(127, 101.0)
        self.assertIsNone(f.accept(self.raw(127), 101.1))
        self.assertIsNone(f.accept(self.raw(127), 101.1))
        self.assertIsNone(f.accept(self.raw(127), 105.0))     # past the guard, still our own value

    def test_next_step_echo_inside_guard_ignored(self):
        f = KeyFilter(100.0); f.accept(self.raw(85), 100.2)
        f.set_own(85, 101.0)
        self.assertIsNone(f.accept(self.raw(93), 101.4))

    def test_real_key_press_passes(self):
        f = KeyFilter(100.0); f.accept(self.raw(85), 100.2); f.set_own(85, 101.0)
        self.assertEqual(f.accept(self.raw(76), 103.0), (60, False))
        self.assertEqual(f.accept(self.raw(85), 103.5), (67, False))     # back to our old value: now a real key

    def test_mute_and_conversion(self):
        f = KeyFilter(0.0); f.accept(self.raw(1), 0.1)
        self.assertEqual(f.accept(self.raw(0, True), 10), (0, True))
        self.assertEqual(to_player(127), 100); self.assertEqual(to_phone(100), 127); self.assertEqual(to_phone(0), 0)

    def test_first_value_late_is_a_key_press(self):
        f = KeyFilter(0.0)
        self.assertEqual(f.accept(self.raw(68), 60), (54, False))


if __name__ == "__main__":
    unittest.main()
