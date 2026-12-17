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
- **Polite to the player**: it remembers power, play mode, repeat and shuffle, and gives them back after the phone left
  (or switches the player off after a long session). If something else is playing on it, it is left alone.
- **Bluetooth on/off switch** in the web interface.
- Settings are applied immediately, no restart needed.

## Requirements

- A Linux host with Docker and a **Bluetooth adapter that supports A2DP** (a USB dongle with a Realtek or similar chip is fine;
  on Debian the `firmware-realtek` package may be needed).
- **No `bluetoothd` on the host** for that adapter: the container brings its own BlueZ and must be the only user of the adapter.
- Inside a **virtual machine**, pass the USB adapter through to the VM (the container then uses the VM's adapter).
- An LMS 8 or newer that can reach the box over HTTP, and a player on it.

## Quick start

```sh
curl -O https://raw.githubusercontent.com/mpvd/bt2lms/main/compose.example.yml
mv compose.example.yml compose.yml    # edit LMS_URL and BT_NAME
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

## Installing the web interface as an app

Chrome offers *Install app* only for pages served over **HTTPS**, for example behind a reverse proxy with a certificate. Over
plain HTTP you can only add a shortcut. Reverse proxy tip: switch response buffering off, the live status uses Server-Sent Events.

## Limits

- **Delay of about 2–5 seconds.** Fine for music, not for video.
- **Sound is compressed twice** (SBC from the phone, then MP3 to the LMS). Good enough for casual listening.
- **SBC only.** Debian's BlueALSA is built without AAC, so phones negotiate SBC.
- One phone at a time. No phone volume control yet (the volume is set at the player).
- The web interface and the stream have no encryption of their own.

## Troubleshooting

- **"No adapter" in the web interface:** check `lsusb`, that the host's `bluetoothd` is not running, and the adapter firmware
  (`dmesg | grep -i bluetooth`). After re-plugging, wait half a minute; if it stays, restart the container.
- **Phone does not see the box:** press *Pairable for 120 s* first; the box is invisible otherwise. Is Bluetooth switched on in the web interface?
- **Pairing fails:** the code must be confirmed in the web interface within 30 seconds.
- **Connected, but no sound on the player:** is the LMS reachable (green LMS entry)? Can the LMS fetch `http://<box>:8090/stream.m3u`?
  Set the stream URL manually if the box has several addresses.
- Logs: `docker logs bt2lms`.

## Privacy

No telemetry. The only outgoing connections go to the LMS you entered.

## Trademark

The Bluetooth® word mark is owned by Bluetooth SIG, Inc. This project is not affiliated with or endorsed by Bluetooth SIG.
It uses no Bluetooth logo. Lyrion, Logitech Media Server and Squeezebox are names of their respective owners.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). The loudspeaker symbol is shared with
[lms-kontrol](https://github.com/mpvd/lms-kontrol) (same author, same license).
