# bt2lms

Macht aus einem kleinen Linux-Rechner einen **Bluetooth-Lautsprecher für den [Lyrion Music Server](https://lyrion.org/)** (LMS).
Das Handy koppelt wie mit jeder Bluetooth-Box und zeigt sie in der Ausgabeliste an. Solange das Handy verbunden ist, spielt ein
Squeezebox-kompatibler Player deiner Wahl dessen Ton ab; geht das Handy, bekommt der Player seinen vorigen Zustand zurück.
[English version](README.md)

```
Handy ──Bluetooth A2DP──▶ bt2lms (BlueZ + BlueALSA ▶ MP3-Stream) ──HTTP──▶ LMS ──▶ dein Player
```

- **Ein Container**, keine Soundkarte, kein Icecast, kein ffmpeg. Rund 190 MB.
- **Weboberfläche** (Dark Mode, Deutsch/Englisch, mobil zuerst, als App installierbar): Status, Koppeln, Einstellungen.
- **Sicheres Koppeln**: Die Box ist nur 120 s nach dem Knopfdruck sichtbar, und eine Kopplung gilt erst, nachdem du den
  6-stelligen Code in der Weboberfläche bestätigt hast (Zahlenvergleich). Der Nachbar kann sich nicht dazwischenkoppeln.
- **Rücksichtsvoll zum Player**: bt2lms merkt sich Power, Wiedergabemodus, Repeat und Shuffle und gibt sie zurück, wenn das Handy
  geht (nach langer Sitzung schaltet es den Player aus). Hat inzwischen jemand anderes etwas darauf gestartet, bleibt der Player unberührt.
- **Bluetooth-Schalter** in der Weboberfläche.
- **Immer 100 % Lautstärke**, pro gekoppeltem Handy: Man muss das Handy nicht erst aufdrehen (etwa wenn die
  Bluetooth-Lautstärke vom Kopfhörer her leise steht).
- Einstellungen wirken sofort, ohne Neustart.

<p align="center">
  <img src="docs/screenshots/status.png" alt="Status bei verbundenem Handy" width="30%">
  <img src="docs/screenshots/pairing.png" alt="Koppeln: Code vergleichen" width="30%">
  <img src="docs/screenshots/settings.png" alt="Einstellungen" width="30%">
</p>

## Voraussetzungen

- Linux-Rechner mit Docker und einem **Bluetooth-Adapter mit A2DP** (ein USB-Dongle mit Realtek-Chip o. Ä. genügt;
  unter Debian ggf. das Paket `firmware-realtek`).
- **Kein `bluetoothd` auf dem Host**: Der Container bringt sein eigenes BlueZ mit und muss den Adapter allein nutzen
  (läuft er: `sudo systemctl disable --now bluetooth`).
- In einer **virtuellen Maschine** den USB-Adapter an die VM durchreichen (der Container nutzt dann den Adapter der VM).
- Ein LMS ab Version 8, der die Box per HTTP erreicht, und ein Player darauf.
- Images gibt es für amd64 und arm64.

## Schnellstart

```sh
mkdir bt2lms && cd bt2lms
curl -o compose.yml https://raw.githubusercontent.com/mpvd/bt2lms/main/compose.example.yml
nano compose.yml        # LMS_URL und BT_NAME anpassen
docker compose up -d
```

`http://<Host>:8090` öffnen, Ziel-Player wählen, **Speichern**. Dann **120 s koppelbar** drücken, die Box in der Bluetooth-Liste des
Handys auswählen und den Code am Handy mit dem in der Weboberfläche vergleichen. Auf beiden bestätigen. Fertig: Ab jetzt verbindet
sich das Handy von selbst, und der Player startet jedes Mal mit.

Der Container braucht `network_mode: host` und `privileged: true`, weil Bluetooth-Sockets nur im Netz-Namensraum des Hosts
existieren. Kopplungen liegen in `./bluetooth`, Einstellungen in `./config`.

## Einstellungen

| Einstellung | Bedeutung |
|---|---|
| LMS-Adresse | `host:9000` des Lyrion-Servers |
| Ziel-Player | Der Player, der den Ton des Handys spielt (Liste live vom LMS) |
| Bluetooth-Name | Was das Handy sieht (wirkt sofort) |
| MP3-Bitrate | 192, 256 oder 320 kbit/s |
| Beim Verbinden abspielen | An: Der Player startet beim Verbinden. Aus: erst, wenn Ton ankommt |
| Player wiederherstellen | An: Nach dem Trennen bekommt der Player seinen alten Zustand zurück (nach langer Sitzung wird er ausgeschaltet; Grenze einstellbar). Aus: Er stoppt nur |
| Stream-URL | Wird automatisch erkannt; nur ändern, wenn der LMS die Box so nicht erreicht |

Die Variablen (`PORT`, `BT_NAME`, `LMS_URL`, `PLAYER_ID`) sind nur Startwerte. `BASIC_AUTH=benutzer:passwort` schaltet Basic-Auth für
Weboberfläche und Stream ein; ohne gibt es **keine Anmeldung** – nur im vertrauenswürdigen Netz oder hinter einem Reverseproxy nutzen.

Der Knopf **Testmelodie** spielt eine kurze gemeinfreie Melodie (Beethoven, *Ode an die Freude*, von der App selbst erzeugt) auf dem
Ziel-Player, damit man die Kette ohne Handy prüfen kann.

**Immer 100 % Lautstärke** (pro Gerät in der Geräteliste, standardmäßig an): Der Lautstärkeregler am Handy wirkt nicht,
bt2lms gibt den Ton immer mit voller Lautstärke weiter, die Lautstärke stellt man am Player ein. Aus: Das Handy regelt die
Lautstärke. Das klappt bei Handys, die ihre Lautstärke an den Lautsprecher übergeben (Android: „absolute Lautstärke“, Standard).

Darunter **Lautstärketasten steuern den Player** (sichtbar, solange „Immer 100 %“ an ist, standardmäßig an): Die Lautstärketasten
und der Regler am Handy stellen dann die Lautstärke des LMS-Players ein (sein Display zeigt sie), der Ton bleibt ungedämpft.
Beim Verbinden wird der Regler am Handy auf die aktuelle Player-Lautstärke gestellt; nur echte Tastendrücke erreichen den
Player, nie der Wert, den das Handy beim Verbinden meldet, oder das Echo dieser Einstellung. Geht das Handy, bekommt der Player
seine alte Lautstärke zurück (nur wenn die Tasten sie geändert haben). Aus: Die Tasten wirken nicht.

**Als App aufs Handy:** Chrome bietet *App installieren* nur über **HTTPS** an (z. B. hinter einem Reverseproxy mit Zertifikat;
dort die Pufferung der Antworten abschalten, der Live-Status nutzt Server-Sent Events). Über reines HTTP gibt es nur eine Verknüpfung.

## Grenzen

- **Verzögerung ca. 2–5 Sekunden.** Für Musik gut, für Video nicht.
- **Doppelt komprimiert** (SBC vom Handy, dann MP3 zum LMS). Fürs Nebenbeihören gut genug.
- **Nur SBC.** Das BlueALSA von Debian ist ohne AAC gebaut, deshalb handeln Handys SBC aus.
- Ein Handy zur Zeit. Die Lautstärketasten steuern den Player nur bei Handys mit absoluter Lautstärke; sie haben 15 Stufen
  (ca. 7 % pro Tastendruck).
- Weboberfläche und Stream sind nicht verschlüsselt.

## Fehlersuche

- **„Kein Adapter“ in der Weboberfläche:** `lsusb` prüfen, ob auf dem Host kein `bluetoothd` läuft, und die Adapter-Firmware
  (`dmesg | grep -i bluetooth`). Nach dem Wiedereinstecken eine halbe Minute warten; bleibt es, den Container neu starten.
- **Handy sieht die Box nicht:** Erst *120 s koppelbar* drücken, sonst ist sie unsichtbar. Ist Bluetooth in der Weboberfläche eingeschaltet?
- **Koppeln schlägt fehl:** Der Code muss innerhalb von 30 Sekunden in der Weboberfläche bestätigt werden.
- **Verbunden, aber kein Ton am Player:** Ist der LMS erreichbar (grüner LMS-Eintrag)? Kann der LMS `http://<Box>:8090/stream.m3u` abrufen?
  Bei mehreren Adressen der Box die Stream-URL von Hand setzen.
- Protokoll: `docker logs bt2lms`.

## Selbst bauen

```sh
docker build -t bt2lms .                     # dann image: bt2lms in compose.yml
docker run --rm -v "$PWD/tests:/tests:ro" bt2lms python3 -m unittest discover -s /tests
```

## Datenschutz

Keine Telemetrie. Die einzigen ausgehenden Verbindungen gehen zum eingetragenen LMS.

## Marke

Die Wortmarke Bluetooth® gehört Bluetooth SIG, Inc. Dieses Projekt steht in keiner Verbindung zur Bluetooth SIG und wird nicht von ihr
unterstützt. Es verwendet kein Bluetooth-Logo. Lyrion, Logitech Media Server und Squeezebox sind Namen ihrer jeweiligen Inhaber.

## Lizenz

GPL-3.0-or-later, siehe [LICENSE](LICENSE). Das Lautsprecher-Symbol teilt sich das Projekt mit
[lms-kontrol](https://github.com/mpvd/lms-kontrol) (gleicher Autor, gleiche Lizenz).
