"""Bluetooth side of bt2lms: starts dbus, bluetoothd and bluealsa, plays the pairing agent, watches devices and the
A2DP sink PCM, and turns the phone's audio into an MP3 stream (bluealsa-cli open | lame -> Broadcaster).

State is polled once a second (BlueZ and BlueALSA object trees); only the pairing agent reacts instantly."""
import asyncio
import logging
import os
import time
from pathlib import Path

from dbus_fast import BusType, DBusError, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method

import lms
from volkeys import KeyFilter, to_phone

log = logging.getLogger("bt2lms.bt")

AGENT_PATH = "/bt2lms/agent"
PAIR_WINDOW_S = 120
CODE_WAIT_S = 30       # how long the code stays in the web UI waiting for "matches"
DBUS_SOCKET = Path("/run/dbus/system_bus_socket")
SILENCE_AFTER = 0.25    # no sound for this long (s) -> feed silence so the stream keeps its pace
MAX_AHEAD = 0.4         # stream may run at most this far (s) ahead of the wall clock; late bursts beyond are dropped
VOL_EVERY = 0.15        # volume keys: at most one mixer command this often (the last value wins)
LIVE_FOR = 1.5          # "stream active" while sound arrived within this many seconds


class Agent(ServiceInterface):
    """Pairing agent (DisplayYesNo): numeric comparison. Says yes only while the pairing window is open and after
    the code shown in the web UI was confirmed there."""
    def __init__(self, bt):
        super().__init__("org.bluez.Agent1")
        self.bt = bt

    def _allow(self, what: str):
        if not self.bt.pairing_open():
            log.info("rejected %s (pairing window closed)", what)
            raise DBusError("org.bluez.Error.Rejected", "pairing window closed")

    @method()
    def Release(self):
        pass

    @method()
    def RequestPinCode(self, device: "o") -> "s":
        raise DBusError("org.bluez.Error.Rejected", "no pin")

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s"):
        pass

    @method()
    def RequestPasskey(self, device: "o") -> "u":
        raise DBusError("org.bluez.Error.Rejected", "no passkey")

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
        pass

    @method()
    async def RequestConfirmation(self, device: "o", passkey: "u"):
        self._allow("confirmation")
        if not await self.bt.confirm_code(f"{passkey:06d}"):
            log.info("pairing code not confirmed")
            raise DBusError("org.bluez.Error.Rejected", "not confirmed")

    @method()
    def RequestAuthorization(self, device: "o"):
        # Just-works pairing has no code to compare, so there is nothing to confirm: refuse.
        log.info("rejected authorization (no numeric comparison)")
        raise DBusError("org.bluez.Error.Rejected", "numeric comparison required")

    @method()
    def AuthorizeService(self, device: "o", uuid: "s"):
        if device in self.bt.trusted_paths:
            return
        self._allow("service " + uuid)

    @method()
    def Cancel(self):
        self.bt.answer_code(False)


def val(props: dict, key: str, default=None):
    v = props.get(key)
    return default if v is None else v.value


class Bluetooth:
    def __init__(self, app):
        self.S = app
        self.bus: MessageBus | None = None
        self.procs: list[asyncio.subprocess.Process] = []
        self.trusted_paths: set[str] = set()
        self.session = None           # running pipeline: dict(pcm, rate, bitrate, task, device)
        self.last_data = 0.0
        self.code_answer: asyncio.Future | None = None

    # --- small helpers -------------------------------------------------------------------------------------------
    def pairing_open(self) -> bool:
        return time.time() < self.S.bt["pairing_until"]

    def pair(self):
        if not self.S.settings["bt_enabled"]:
            return False
        self.S.bt["pairing_until"] = time.time() + PAIR_WINDOW_S
        self.S.notify()
        return True

    async def confirm_code(self, code: str) -> bool:
        """Shows the pairing code in the UI (status pair_code) and waits for its answer (at most CODE_WAIT_S)."""
        if self.code_answer and not self.code_answer.done():
            return False                      # one request at a time
        self.code_answer = asyncio.get_running_loop().create_future()
        self.S.bt["pair_code"] = code
        self.S.notify()
        try:
            return await asyncio.wait_for(asyncio.shield(self.code_answer), CODE_WAIT_S)
        except asyncio.TimeoutError:
            return False
        finally:
            self.S.bt["pair_code"] = None
            self.S.notify()

    def answer_code(self, ok: bool) -> bool:
        f = self.code_answer
        if f and not f.done():
            f.set_result(ok)
            return True
        return False

    async def call(self, dest, path, iface, member, sig="", body=None):
        r = await self.bus.call(Message(destination=dest, path=path, interface=iface, member=member,
                                        signature=sig, body=body or []))
        if r.message_type == MessageType.ERROR:
            raise RuntimeError(f"{r.error_name}: {r.body}")
        return r.body

    async def objects(self, dest, path):
        return (await self.call(dest, path, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]

    async def set_prop(self, path, iface, name, sig, value):
        await self.call("org.bluez", path, "org.freedesktop.DBus.Properties", "Set", "ssv",
                        [iface, name, Variant(sig, value)])

    # --- process supervision -------------------------------------------------------------------------------------
    async def spawn(self, *args):
        p = await asyncio.create_subprocess_exec(*args)
        self.procs.append(p)
        return p

    async def stop_procs(self):
        for p in reversed(self.procs):
            if p.returncode is None:
                p.terminate()
        for p in self.procs:
            try:
                await asyncio.wait_for(p.wait(), 3)
            except asyncio.TimeoutError:
                p.kill()
        self.procs.clear()

    async def run(self):
        """Supervisor: whole stack up, watch it, tear down and retry if one daemon dies."""
        while True:
            try:
                await self.stack()
            except asyncio.CancelledError:
                await self.reset_state()
                await self.stop_procs()
                raise
            except Exception as e:
                log.error("Bluetooth stack failed: %s", e)
            await self.reset_state()
            await self.stop_procs()
            await asyncio.sleep(3)

    async def stack(self):
        Path("/run/dbus").mkdir(parents=True, exist_ok=True)
        DBUS_SOCKET.unlink(missing_ok=True)
        Path("/run/dbus/pid").unlink(missing_ok=True)
        await self.spawn("dbus-daemon", "--system", "--nofork", "--nopidfile")
        for _ in range(50):
            if DBUS_SOCKET.exists():
                break
            await asyncio.sleep(0.1)
        await self.spawn("/usr/libexec/bluetooth/bluetoothd", "-n")
        await asyncio.sleep(1)
        # aptX and aptX HD are off by default; phones that offer them prefer them over SBC
        await self.spawn("bluealsa", "-p", "a2dp-sink", "-c", "aptX", "-c", "aptX-HD", "--loglevel=info")
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self.bus.export(AGENT_PATH, Agent(self))
        self.bus.add_message_handler(self.on_signal)
        await self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s",
                        ["type='signal',sender='org.bluealsa',interface='org.freedesktop.DBus.Properties',"
                         "member='PropertiesChanged'"])
        registered = False
        try:
            while all(p.returncode is None for p in self.procs):
                try:
                    if not registered:
                        registered = await self.register_agent()
                    await self.tick()
                except Exception as e:
                    log.warning("tick: %s", e)
                await asyncio.sleep(1)
        finally:
            self.bus.disconnect()
            self.bus = None

    async def register_agent(self) -> bool:
        try:
            await self.call("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", "os",
                            [AGENT_PATH, "DisplayYesNo"])
            await self.call("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", "o",
                            [AGENT_PATH])
            return True
        except Exception as e:
            log.info("agent not registered yet: %s", e)
            return False

    async def reset_state(self):
        await self.end_session()
        bt = self.S.bt
        bt["adapter"] = bt["device"] = bt["codec"] = None
        bt["paired"] = []
        self.answer_code(False)
        self.S.notify()

    # --- one polling round ---------------------------------------------------------------------------------------
    async def tick(self):
        S, bt = self.S, self.S.bt
        try:
            objs = await self.objects("org.bluez", "/")
        except RuntimeError:
            return
        adapter_path, adapter = next(((p, i["org.bluez.Adapter1"]) for p, i in objs.items()
                                      if "org.bluez.Adapter1" in i), (None, None))
        if not adapter:                       # dongle pulled: end the session, bluetoothd/bluealsa pick it up again on return
            await self.audio({})
            if bt["adapter"] or bt["paired"]:
                bt["adapter"] = None
                bt["paired"] = []
                bt["pairing_until"] = 0
                S.notify()
            return
        name = adapter_path.rsplit("/", 1)[1]
        if bt["adapter"] != name:
            bt["adapter"] = name
            S.notify()

        enabled = S.settings["bt_enabled"]
        if not enabled:                       # switched off in the web UI: adapter off, nothing connects or pairs
            bt["pairing_until"] = 0
            self.answer_code(False)
            if val(adapter, "Powered"):
                await self.set_prop(adapter_path, "org.bluez.Adapter1", "Powered", "b", False)
        window = enabled and self.pairing_open()
        if not window and bt["pairing_until"]:
            bt["pairing_until"] = 0
            S.notify()
        A = "org.bluez.Adapter1"
        want = {"Powered": True, "Alias": S.settings["bt_name"], "Pairable": window, "Discoverable": window}
        if not enabled:
            want = {"Alias": S.settings["bt_name"]}
        for k, v in want.items():
            if val(adapter, k) != v:
                await self.set_prop(adapter_path, A, k, "s" if k == "Alias" else "b", v)
        if not enabled:
            await self.audio({})
            shown = [{"mac": val(i["org.bluez.Device1"], "Address"),
                      "name": val(i["org.bluez.Device1"], "Alias") or val(i["org.bluez.Device1"], "Address"),
                      "connected": False}
                     for i in objs.values()
                     if "org.bluez.Device1" in i and val(i["org.bluez.Device1"], "Trusted", False)]
            if shown != bt["paired"]:
                bt["paired"] = shown
                S.notify()
            return
        if val(adapter, "DiscoverableTimeout", 1) != 0:
            await self.set_prop(adapter_path, A, "DiscoverableTimeout", "u", 0)
        if val(adapter, "PairableTimeout", 1) != 0:
            await self.set_prop(adapter_path, A, "PairableTimeout", "u", 0)

        paired, self.trusted_paths = [], set()
        connected = {}
        for path, ifs in objs.items():
            d = ifs.get("org.bluez.Device1")
            if not d:
                continue
            if val(d, "Trusted", False):
                self.trusted_paths.add(path)
            if val(d, "Paired", False):
                if not val(d, "Trusted", False) and window:       # just paired inside the window: keep it
                    await self.set_prop(path, "org.bluez.Device1", "Trusted", "b", True)
                    bt["pairing_until"] = 0                       # one device per window
                    log.info("paired %s", val(d, "Alias"))
                elif not val(d, "Trusted", False):
                    await self.disconnect(path)                   # paired outside the window: not ours
                    continue
                mac = val(d, "Address", "").upper()
                paired.append({"mac": mac, "name": val(d, "Alias") or mac,
                               "connected": bool(val(d, "Connected", False)),
                               "full_volume": mac not in S.settings["phone_volume"],
                               "player_volume": mac not in S.settings["player_volume_off"]})
            elif val(d, "Connected", False) and not window:
                await self.disconnect(path)                       # unknown device that got through: out
            if val(d, "Connected", False):
                connected[path] = val(d, "Alias") or val(d, "Address")
        if paired != bt["paired"]:
            bt["paired"] = paired
            S.notify()

        await self.audio(connected)

    async def disconnect(self, path):
        try:
            await self.call("org.bluez", path, "org.bluez.Device1", "Disconnect")
        except RuntimeError:
            pass

    async def remove(self, mac: str):
        objs = await self.objects("org.bluez", "/")
        for path, ifs in objs.items():
            d = ifs.get("org.bluez.Device1")
            if d and val(d, "Address", "").upper() == mac.upper():
                a = path.rsplit("/", 1)[0]
                await self.call("org.bluez", a, "org.bluez.Adapter1", "RemoveDevice", "o", [path])
                self.S.set_full_volume(mac.upper(), True)      # forget its volume choices too
                self.S.set_player_volume(mac.upper(), True)
                return True
        return False

    # --- audio ---------------------------------------------------------------------------------------------------
    async def audio(self, connected: dict):
        S, bt = self.S, self.S.bt
        pcm = None
        try:
            for path, ifs in (await self.objects("org.bluealsa", "/org/bluealsa")).items():
                p = ifs.get("org.bluealsa.PCM1")
                if p and val(p, "Mode") == "source" and val(p, "Device") in connected:
                    pcm = (path, p, connected[val(p, "Device")])
                    break
        except RuntimeError as e:
            log.debug("bluealsa objects: %s", e)
        ses = self.session
        if ses and (not pcm or pcm[0] != ses["pcm"] or ses["task"].done()
                    or ses["bitrate"] != S.settings["bitrate"] or ses["rate"] != val(pcm[1], "Sampling")):
            await self.end_session()
            ses = None
        if pcm and not ses:
            await self.start_session(*pcm)
            ses = self.session
        if ses:
            await self.apply_volume(ses, val(pcm[1], "Device"))

    async def apply_volume(self, ses, device_path: str):
        """Always 100 %: bluealsa stops scaling the sound by the phone's slider (soft-volume off). With the volume keys
        switch on, the slider is set to the player's current volume and later key presses go to the player
        (on_signal); with it off, the slider is moved to the top once. Otherwise bluealsa scales as usual.
        Applied on connect and when a switch changes."""
        mac = device_path.rsplit("dev_", 1)[-1].replace("_", ":").upper()
        full = mac not in self.S.settings["phone_volume"]
        keys = full and mac not in self.S.settings["player_volume_off"]
        if ses.get("vol_state") == (full, keys):
            return
        ses["vol_state"] = (full, keys)
        ses["keys_on"] = False               # no key handling while we are changing the phone's volume
        pcm, flt = ses["pcm"], ses["filter"]
        cmds = []
        if full:
            cmds.append(["soft-volume", pcm, "off"])
            level = 127
            if keys:
                try:
                    v = (await lms.status(self.S.settings["lms_url"], self.S.settings["player_id"]))["volume"]
                except Exception as e:
                    log.warning("player volume unknown: %s", e)
                    v = None
                level = None if v is None else to_phone(v)     # unknown: leave the slider alone
            if level is not None:
                cmds.append(["volume", pcm, str(level), str(level)])
                flt.set_own(level, time.monotonic())            # the phone echoes this (maybe the next step)
        else:
            cmds.append(["soft-volume", pcm, "on"])
        for c in cmds:
            p = await asyncio.create_subprocess_exec("bluealsa-cli", "-q", *c)
            if await p.wait():
                log.warning("bluealsa-cli %s failed", " ".join(c))
                ses.pop("vol_state", None)
        if full and keys and level is not None:
            flt.set_own(level, time.monotonic())
        ses["keys_on"] = keys
        mode = "from the phone" if not full else \
            f"always 100 %, keys control the player (phone at {level})" if keys else "always 100 %"
        log.info("volume %s: %s", mac, mode)

    def on_signal(self, msg):
        """bluealsa PropertiesChanged (instant, not via the polling loop): a Volume change on the running session's
        PCM while the phone's keys control the player -> hand real key presses to the player (coalesced)."""
        if msg.message_type != MessageType.SIGNAL or msg.member != "PropertiesChanged":
            return None
        ses = self.session
        if not ses or not ses.get("keys_on") or msg.path != ses["pcm"] or len(msg.body) < 2 \
                or msg.body[0] != "org.bluealsa.PCM1":
            return None
        v = msg.body[1].get("Volume")
        if v is None:
            return None
        act = ses["filter"].accept(v.value, time.monotonic())
        log.info("phone volume %s -> %s", v.value,
                 f"player {act[0]} %{' (mute)' if act[1] else ''}" if act else "ignored")
        if act:
            ses["pending"] = act
            if not ses.get("vtask") or ses["vtask"].done():
                ses["vtask"] = asyncio.create_task(self.send_volume(ses))
        return None

    async def send_volume(self, ses):
        while ses.get("pending"):
            level, muted = ses.pop("pending")
            try:
                await self.S.player.volume_key(level, muted)
            except Exception as e:
                log.warning("volume to player failed: %s", e)
            await asyncio.sleep(VOL_EVERY)

    async def start_session(self, path, p, device):
        S, bt = self.S, self.S.bt
        rate, ch = int(val(p, "Sampling", 44100)), int(val(p, "Channels", 2))
        codec = val(p, "Codec", "")
        fmt = int(val(p, "Format", 0x8210))  # BlueALSA: bit 15 signed, bits 8-11 bytes per sample, 0-7 bits
        log.info("connected: %s, %s %d Hz %d ch (%#x)", device, codec, rate, ch, fmt)
        self.session = {"pcm": path, "rate": rate, "bitrate": S.settings["bitrate"], "device": device,
                        "started": False, "filter": KeyFilter(time.monotonic())}
        self.session["task"] = asyncio.create_task(self.pipeline(self.session, rate, ch, fmt))
        bt["device"], bt["codec"] = device, str(codec).replace("-", " ")  # "aptX HD"
        S.notify()
        await S.player.bt_connected(self.playlist_url(), device)

    def playlist_url(self) -> str:
        return self.S.stream_url().replace("/stream.mp3", "/stream.m3u")

    async def end_session(self):
        ses, self.session = self.session, None
        if not ses:
            return
        if ses.get("vtask"):
            ses["vtask"].cancel()
        ses["task"].cancel()
        try:
            await ses["task"]
        except BaseException:
            pass
        log.info("disconnected: %s", ses["device"])
        bt = self.S.bt
        bt["device"] = bt["codec"] = None
        self.S.streaming = False
        self.S.notify()
        self.S.player.bt_disconnected()

    async def pipeline(self, ses, rate, ch, fmt=0x8210):
        """bluealsa-cli open <pcm> | (+silence when nothing arrives) | lame -> Broadcaster."""
        S = self.S
        lame = pcm = None
        pump = None
        try:
            lame = await asyncio.create_subprocess_exec(
                "lame", "-r", "-s", f"{rate / 1000:g}", "--bitwidth", "16", "--signed", "--little-endian",
                "-m", "s", "-b", str(ses["bitrate"]), "--cbr", "-q", "7", "--silent", "-", "-",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            pcm = await asyncio.create_subprocess_exec("bluealsa-cli", "open", ses["pcm"],
                                                       stdout=asyncio.subprocess.PIPE)

            async def pump_mp3():
                while data := await lame.stdout.read(4096):
                    S.bc.push(data)
            pump = asyncio.create_task(pump_mp3())

            # Audio clock: frames handed to lame vs. frames the wall clock says are due. Radio gaps are
            # filled with silence only as far as we are behind, and late bursts are trimmed once we run
            # ahead, so Bluetooth jitter cannot pile up as extra latency at the player.
            width = (fmt >> 8) & 0xF or 2      # bytes per sample: 2 (SBC, aptX), 4 (aptX HD: 24 bit in 32)
            hi = ((fmt & 0xFF) - 16) // 8      # where the upper 16 bits of a wider sample start
            frame = width * ch
            t0 = time.monotonic()
            sent = 0
            while True:
                try:
                    data = await asyncio.wait_for(pcm.stdout.read(4096), SILENCE_AFTER)
                    if not data:
                        raise RuntimeError("PCM closed")
                    data = data[:len(data) // frame * frame]
                    if width != 2:                 # lame gets 16 bit: keep the upper 16 bits of each sample
                        out = bytearray(len(data) // width * 2)
                        out[0::2], out[1::2] = data[hi::width], data[hi + 1::width]
                        data = bytes(out)
                    if ch == 1:                    # lame wants stereo: double every sample
                        out = bytearray(len(data) * 2)
                        out[0::4], out[1::4], out[2::4], out[3::4] = data[0::2], data[1::2], data[0::2], data[1::2]
                        data = bytes(out)
                    self.last_data = now = time.monotonic()
                    room = int((now - t0 + MAX_AHEAD) * rate) - sent
                    data = data[:max(0, room) * 4]
                except asyncio.TimeoutError:
                    now = time.monotonic()
                    data = bytes(max(0, int((now - t0) * rate) - sent) * 4)
                sent += len(data) // 4
                if pump.done():
                    raise RuntimeError("lame ended")
                if data:
                    lame.stdin.write(data)
                    await lame.stdin.drain()
                live = time.monotonic() - self.last_data < LIVE_FOR
                if live != S.streaming:
                    S.streaming = live
                    S.notify()
                if live and not ses["started"]:
                    ses["started"] = True
                    await S.player.bt_audio(self.playlist_url(), ses["device"])
        finally:
            for p in (pcm, lame):
                if p and p.returncode is None:
                    p.kill()
            if pump:
                pump.cancel()
