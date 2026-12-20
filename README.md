# bt2lms

Turn a small Linux box into a **Bluetooth speaker for [Lyrion Music Server](https://lyrion.org/)** (LMS).
Your phone pairs with it like with any Bluetooth speaker and shows it in the audio output list. While the phone is
connected, a Squeezebox-compatible player of your choice plays the phone's sound; when the phone leaves, the player gets
its previous state back. [Deutsche Anleitung](README.de.md)

```
phone ──Bluetooth A2DP──▶ bt2lms (BlueZ + BlueALSA ▶ MP3 stream) ──HTTP──▶ LMS ──▶ your player
```

- **One container**, no sound card, no Icecast, no ffmpeg. About 190 MB.
- **Web interface** (dark mode, German/English, phone first, installable as an app): status, pairing, settings.
- **Safe pairing**: the box is visible only for 120 s after you press the button, and a pairing is accepted only after
  you confirmed the 6-digit code in the web interface (numeric comparison). Nobody next door can pair.
- **Polite to the player**: bt2lms remembers power, play mode, repeat and shuffle and gives them back after the phone
  left (or switches the player off after a long session). If someone started something else on the player meanwhile,
  bt2lms leaves it alone.
- **Bluetooth on/off switch** in the web interface.
- **Always 100 % volume**, per paired phone: no need to turn the phone up first (e.g. when its Bluetooth volume is
  low from headphones).
- Settings are applied immediately, no restart needed.

<p align="center">
  <img src="docs/screenshots/status.png" alt="Status while a phone is connected" width="30%">
  <img src="docs/screenshots/pairing.png" alt="Pairing: compare the code" width="30%">
  <img src="docs/screenshots/settings.png" alt="Settings" width="30%">
</p>

## Requirements

- A Linux host with Docker and a **Bluetooth adapter that supports A2DP** (a USB dongle with a Realtek or similar chip is fine;
  on Debian the `firmware-realtek` package may be needed).
- **No `bluetoothd` on the host**: the container brings its own BlueZ and must be the only user of the adapter
  (if it runs: `sudo systemctl disable --now bluetooth`).
- Inside a **virtual machine**, pass the USB adapter through to the VM (the container then uses the VM's adapter).
- An LMS 8 or newer that can reach the box over HTTP, and a player on it.
- Images are built for amd64 and arm64.

## Quick start

```sh
mkdir bt2lms && cd bt2lms
curl -o compose.yml https://raw.githubusercontent.com/mpvd/bt2lms/main/compose.example.yml
nano compose.yml        # set LMS_URL and BT_NAME
docker compose up -d
```

Open `http://<host>:8090`, choose the target player, press **Save**. Then press **Pairable for 120 s**, select the box in your
phone's Bluetooth list, and compare the code on the phone with the one in the web interface. Confirm on both. Done: from now
on the phone connects by itself, and the player starts whenever it does.

The container needs `network_mode: host` and `privileged: true` because Bluetooth sockets exist only in the host's network
namespace. Pairings are kept in `./bluetooth`, settings in `./config`.

## Settings

| Setting | Meaning |
|---|---|
| LMS address | `host:9000` of the Lyrion server |
| Target player | The player that plays the phone's sound (list comes live from the LMS) |
| Bluetooth name | What the phone sees (applied at once) |
| MP3 bitrate | 192, 256 or 320 kbit/s |
| Play on connect | On: the player starts when the phone connects. Off: only when sound arrives |
| Restore the player | On: after the phone left, the player gets its old state back (or is switched off after a long session; the limit is configurable). Off: it just stops |
| Stream URL | Detected automatically; override only if the LMS cannot reach the box under that address |

Environment variables (`PORT`, `BT_NAME`, `LMS_URL`, `PLAYER_ID`) are only start values. `BASIC_AUTH=user:password` turns on
HTTP Basic authentication for the web interface and the stream; without it there is **no login** – use it only in a trusted
network or behind a reverse proxy.

The **test melody** button plays a short public-domain tune (Beethoven, *Ode to Joy*, synthesised by the app) on the target
player, so you can check the chain without a phone.

**Always 100 % volume** (per device in the device list, on by default): the phone's volume slider has no effect, bt2lms
always passes the sound on at full level and you set the volume at the player. Off: the phone controls the volume. This
works with phones that hand their volume to the speaker (Android: "absolute volume", the default).

Below it, **Volume keys control the player** (shown while 100 % is on, on by default): the phone's volume keys and slider then
set the volume of the LMS player instead (its display shows it), while the sound stays unattenuated. On connect the phone's
slider is set to the player's current volume; only real key presses reach the player, never the value the phone reports
when it connects or the echo of that setting. When the phone leaves, the player gets its old volume back (only if the keys
changed it). Off: the keys have no effect.

**As an app on the phone:** Chrome offers *Install app* only over **HTTPS** (e.g. behind a reverse proxy with a certificate;
switch response buffering off there, the live status uses Server-Sent Events). Over plain HTTP you get a shortcut only.

## Limits

- **Delay of about 2–5 seconds.** Fine for music, not for video.
- **Sound is compressed twice** (SBC from the phone, then MP3 to the LMS). Good enough for casual listening.
- **SBC only.** Debian's BlueALSA is built without AAC, so phones negotiate SBC.
- One phone at a time. The volume keys control the player only on phones that use absolute volume; they have 15 steps
  (about 7 % per key press).
- The web interface and the stream have no encryption of their own.

## Troubleshooting

- **"No adapter" in the web interface:** check `lsusb`, that the host's `bluetoothd` is not running, and the adapter firmware
  (`dmesg | grep -i bluetooth`). After re-plugging, wait half a minute; if it stays, restart the container.
- **Phone does not see the box:** press *Pairable for 120 s* first; the box is invisible otherwise. Is Bluetooth switched on in the web interface?
- **Pairing fails:** the code must be confirmed in the web interface within 30 seconds.
- **Connected, but no sound on the player:** is the LMS reachable (green LMS entry)? Can the LMS fetch `http://<box>:8090/stream.m3u`?
  Set the stream URL manually if the box has several addresses.
- Logs: `docker logs bt2lms`.

## Building it yourself

```sh
docker build -t bt2lms .                     # then use image: bt2lms in compose.yml
docker run --rm -v "$PWD/tests:/tests:ro" bt2lms python3 -m unittest discover -s /tests
```

## Privacy

No telemetry. The only outgoing connections go to the LMS you entered.

## Trademark

The Bluetooth® word mark is owned by Bluetooth SIG, Inc. This project is not affiliated with or endorsed by Bluetooth SIG.
It uses no Bluetooth logo. Lyrion, Logitech Media Server and Squeezebox are names of their respective owners.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). The loudspeaker symbol is shared with
[lms-kontrol](https://github.com/mpvd/lms-kontrol) (same author, same license).
