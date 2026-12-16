"""Borrowing an LMS player and giving it back.

begin()      remembers the player's state (power, play/pause/stop) once and starts a preview of our stream.
release_in() gives the player back after a delay: queue back (preview stop), then the old state – or off.
cancel()     cancels a pending release (someone plays again / the phone reconnected).
"""
import asyncio
import logging
import time

import lms

log = logging.getLogger("bt2lms.player")


class Borrowed:
    def __init__(self, settings):
        self.settings = settings          # dict, read on every use (changes apply at once)
        self.snapshot = None              # {"lms", "player", "mode", "power"}
        self.task = None
        self.session_start = None         # Bluetooth: when the phone connected

    # --- low level ------------------------------------------------------------------------------------------------
    async def begin(self, playlist_url: str, title: str):
        self.cancel()
        s = self.settings
        if self.snapshot is None:
            st = await lms.status(s["lms_url"], s["player_id"])
            self.snapshot = {"lms": s["lms_url"], "player": s["player_id"], "mode": st["mode"], "power": st["power"]}
        await lms.preview(s["lms_url"], s["player_id"], playlist_url, title)

    def cancel(self):
        if self.task:
            self.task.cancel()
            self.task = None

    def forget(self):
        """Someone else took the player over: nothing to give back."""
        self.cancel()
        self.snapshot = None

    def release_in(self, delay: float, fragment: str, off: bool = False):
        self.cancel()
        if self.snapshot:
            self.task = asyncio.create_task(self._release(delay, fragment, off))

    async def _release(self, delay, fragment, off):
        try:
            await asyncio.sleep(delay)
            snap, self.snapshot, self.task = self.snapshot, None, None
            if not snap:
                return
            lms_url, player = snap["lms"], snap["player"]
            st = await lms.status(lms_url, player)
            if fragment not in st["url"]:         # the player plays something else now – hands off
                return
            await lms.stop_preview(lms_url, player)
            await asyncio.sleep(1)
            st = await lms.status(lms_url, player)
            if off or not snap["power"]:
                await lms.command(lms_url, player, ["power", "0"])
            elif snap["mode"] == "play" and st["mode"] != "play":
                await lms.command(lms_url, player, ["play"])
            elif snap["mode"] == "pause" and st["mode"] == "play":
                await lms.command(lms_url, player, ["pause", "1"])
            elif snap["mode"] == "stop" and st["mode"] != "stop":
                await lms.command(lms_url, player, ["stop"])
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("giving the player back failed: %s", e)

    # --- Bluetooth session rules ------------------------------------------------------------------------------------
    async def bt_connected(self, playlist_url: str, title: str):
        pending = self.task is not None
        self.cancel()
        if not (pending and self.session_start):      # quick reconnect keeps the old session's start
            self.session_start = time.monotonic()
        if self.settings["auto_play"]:
            await self.begin(playlist_url, title)

    def bt_disconnected(self, delay_override: float | None = None):
        """After `disconnect_delay_s` (0 = never): connected shorter than `short_limit_min` (0 = always) → the
        player gets its old state back; longer → it is switched off."""
        s = self.settings
        delay = s["disconnect_delay_s"]
        if delay == 0 and delay_override is None:
            return                                    # 0 = infinite: leave everything as it is
        minutes = (time.monotonic() - (self.session_start or time.monotonic())) / 60
        limit = s["short_limit_min"]
        short = limit == 0 or minutes < limit
        self.session_start = None
        self.release_in(delay if delay_override is None else delay_override, "/stream.mp3", off=not short)
