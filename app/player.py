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
STOP_DELAY = 10    # seconds until the player stops after the phone left, when restoring is switched off


class Borrowed:
    def __init__(self, settings):
        self.settings = settings          # dict, read on every use (changes apply at once)
        self.snapshot = None              # {"lms", "player", "mode", "power", "repeat", "shuffle", "volume"}
        self.vol_touched = False          # bt2lms changed the player's volume in this session (phone keys)
        self.vol_muted = False
        self.task = None
        self.session_start = None         # Bluetooth: when the phone connected

    # --- low level ------------------------------------------------------------------------------------------------
    async def begin(self, playlist_url: str, title: str, remember: bool = True):
        self.cancel()
        s = self.settings
        if remember and self.snapshot is None:
            st = await lms.status(s["lms_url"], s["player_id"])
            self.snapshot = {"lms": s["lms_url"], "player": s["player_id"], "mode": st["mode"], "power": st["power"],
                             "repeat": st["repeat"], "shuffle": st["shuffle"], "volume": st["volume"]}
            self.vol_touched = self.vol_muted = False
        await lms.preview(s["lms_url"], s["player_id"], playlist_url, title)
        if remember and self.snapshot["repeat"] != 0:      # else the one-entry preview would loop for ever
            await lms.command(s["lms_url"], s["player_id"], ["playlist", "repeat", "0"])

    def cancel(self):
        if self.task:
            self.task.cancel()
            self.task = None

    def forget(self):
        """Someone else took the player over: nothing to give back."""
        self.cancel()
        self.snapshot = None
        self.vol_touched = self.vol_muted = False

    async def volume_key(self, level: int, muted: bool):
        """A real volume key press on the phone: set the player's volume (0..100) or its muting."""
        s = self.settings
        if self.snapshot is None and s["restore_enabled"]:
            log.info("volume key ignored: player not borrowed")
            return                        # player not borrowed yet: nothing to give back later, so do not touch it
        lms_url, player = (self.snapshot["lms"], self.snapshot["player"]) if self.snapshot \
            else (s["lms_url"], s["player_id"])
        self.vol_touched = True
        if muted:
            self.vol_muted = True
            log.info("volume key: player muted")
            await lms.command(lms_url, player, ["mixer", "muting", "1"])
            return
        if self.vol_muted:
            self.vol_muted = False
            await lms.command(lms_url, player, ["mixer", "muting", "0"])
        log.info("volume key: player volume %d", level)
        await lms.command(lms_url, player, ["mixer", "volume", str(level)])

    def release_in(self, delay: float, fragment: str, off: bool = False):
        self.cancel()
        if self.snapshot:
            self.task = asyncio.create_task(self._release(delay, fragment, off))

    def stop_in(self, delay: float, fragment: str):
        """Restore switched off: after `delay` just stop the player (if it still plays our stream)."""
        self.cancel()
        self.task = asyncio.create_task(self._stop(delay, fragment))

    async def _stop(self, delay, fragment):
        try:
            await asyncio.sleep(delay)
            self.task = None
            s = self.settings
            st = await lms.status(s["lms_url"], s["player_id"])
            if fragment in st["url"] and st["mode"] == "play":
                await lms.command(s["lms_url"], s["player_id"], ["stop"])
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("stopping the player failed: %s", e)

    async def _release(self, delay, fragment, off):
        try:
            await asyncio.sleep(delay)
            snap, self.snapshot, self.task = self.snapshot, None, None
            touched, muted, self.vol_touched, self.vol_muted = self.vol_touched, self.vol_muted, False, False
            if not snap:
                return
            lms_url, player = snap["lms"], snap["player"]
            st = await lms.status(lms_url, player)
            if fragment not in st["url"]:         # the player plays something else now – hands off
                return
            if touched and snap.get("volume") is not None:     # first the old volume (only if the phone's keys changed
                if muted:                                      # it), so the old playback never starts at the wrong level
                    await lms.command(lms_url, player, ["mixer", "muting", "0"])
                await lms.command(lms_url, player, ["mixer", "volume", str(snap["volume"])])
            await lms.stop_preview(lms_url, player)
            await asyncio.sleep(1)
            st = await lms.status(lms_url, player)
            for key in ("repeat", "shuffle"):      # the player's own settings as they were
                if st[key] != snap[key]:
                    await lms.command(lms_url, player, ["playlist", key, str(snap[key])])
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
            await self.begin(playlist_url, title, remember=self.settings["restore_enabled"])

    async def bt_audio(self, playlist_url: str, title: str):
        """First sound of a session: with 'play on connect' off, the player starts only now."""
        if not self.settings["auto_play"]:
            await self.begin(playlist_url, title, remember=self.settings["restore_enabled"])

    def bt_disconnected(self):
        """Restore on: after `disconnect_delay_s`, connected shorter than `restore_limit_s` (0 = always) → the
        player gets its old state back, longer → it is switched off. Restore off: it is stopped after STOP_DELAY."""
        s = self.settings
        seconds = time.monotonic() - (self.session_start or time.monotonic())
        self.session_start = None
        if not s["restore_enabled"]:
            self.stop_in(STOP_DELAY, "/stream.")
            return
        limit = s["restore_limit_s"]
        self.release_in(max(1, s["disconnect_delay_s"]), "/stream.", off=not (limit == 0 or seconds < limit))
