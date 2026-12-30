<p align="center">
  <img src="assets/icon-host.png" width="92" alt="Host icon">
  <img src="assets/icon-client.png" width="92" alt="Android client icon">
</p>

<h1 align="center">HanDeck</h1>

<p align="center">Your PC is below the bed. Control it without getting up.</p>

<p align="center">
  <a href="../README.md"><img src="https://img.shields.io/badge/README-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-0D84FF" alt="简体中文"></a>
  <a href="https://github.com/lanzeweie/HanDesk"><img src="https://img.shields.io/badge/GitHub-Host-181717?logo=github&logoColor=white" alt="GitHub Host"></a>
  <a href="https://github.com/lanzeweie/HanDesk-client"><img src="https://img.shields.io/badge/GitHub-Android%20Client-181717?logo=github&logoColor=white" alt="GitHub Android Client"></a>
  <a href="https://github.com/lanzeweie/HanDesk/releases"><img src="https://img.shields.io/badge/Linux-x86__64%20(.tar.gz%20%7C%20.rpm%20%7C%20.deb)-FCC624?logo=linux&logoColor=black" alt="Linux x86_64 Releases"></a>
  <br>
  <a href="https://apps.microsoft.com/detail/9pc5zqbjrt5w"><picture><source media="(prefers-color-scheme: dark)" srcset="https://get.microsoft.com/images/en-us%20light.svg"><img src="https://get.microsoft.com/images/en-us%20dark.svg" alt="Get it from Microsoft Store" height="32"></picture></a>
</p>

---

## Overview

HanDeck is a lightweight LAN remote for a Windows PC or Linux x86_64 host. A phone app on the same network controls volume, screen brightness, keyboard and mouse, media playback and the clipboard, and renders whatever command cards you configured on the PC.

- **Host (Windows + Linux x86_64)**: one tray process that runs uvicorn (WebSocket + Web editor), mDNS discovery and a file watcher. On Linux, `--headless` runs the same services without wx. The Web editor at `http://127.0.0.1:5202/editor` is loopback-only.
- **Android client**: built-in page (volume/brightness sliders, glass trackpad and D-pad, 24-key shortcut pad, media and clipboard, hardware telemetry, multi-device switching) plus custom cards generated from the host's `orderlist.json`.
- **Terms**: *built-in* commands are fixed in the client and cannot be configured; *custom* commands are the cards defined in the editor.
- **Security**: QR (session key in the QR code) or 6-digit PIN pairing via `PBKDF2-SHA256(pin, MAC, 100k)`, HMAC challenge-response on reconnect, per-frame `sig + ts + nonce` signature with anti-replay, and only `action_id` on the wire — `_exec` never leaves the host.
- **Command hub**: a static community site (GitHub Pages + Supabase) for sharing cards and one-click importing them into a local host.

## Requirements

**Host**

- Windows 10 / 11, or Linux x86_64 with a desktop session or `--headless`.
- Running from source needs Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Windows volume, brightness, media and the tray depend on `pycaw`, `screen-brightness-control`, `winsdk` and `wxPython`; those Windows-only modules are excluded from Linux builds.
- Linux detects optional runtime tools: audio `wpctl` → `pactl` → `amixer`, brightness `brightnessctl` → `ddcutil`, media `playerctl`, clipboard `wl-copy` → `xclip` → `xsel` → `pyperclip`, notifications `notify-send`, folder opening `xdg-open`. Missing tools degrade or hide the corresponding controls without stopping the host.
- Linux supports X11 and Wayland desktop sessions, but global input injection and tray visibility depend on the compositor and desktop environment. GPU telemetry is disabled and media thumbnails are `None` in the first Linux release.

**Android client**

- Android 7.0+ (`minSdkVersion 24`).
- Building the APK needs Rust, Android SDK + NDK and JDK 17–21. UI-only work needs none of that: the client is plain static files and runs in a phone browser.

## Local development

### Run the host

Windows:

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r server\requirements.txt
.\.venv\Scripts\python.exe server\main.py
```

Linux:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r server/requirements.txt
.venv/bin/python server/main.py
```

The tray runs on the main thread; uvicorn (port 5202), mDNS and watchdog start on background threads. A busy port is reported from the tray instead of failing silently.

Headless mode, for protocol work or systems without a graphical session:

```bash
.venv/bin/python server/main.py --headless --port 5299
.venv/bin/python server/main.py --headless --port 5299 --pair qr   # with a custom port only QR pairing works; prints the QR link
```

### Debug the client in a browser

Serve the static client, then open it on the PC (`http://127.0.0.1:8123/`) or on a phone (`http://<LAN-IP>:8123/`):

```powershell
.\.venv\Scripts\python.exe -m http.server 8123 --bind 0.0.0.0 --directory HanDeck-client\src
```

`tools/serve_client.py` does the same and prints the URLs.

> After editing frontend files, hard-refresh with `Ctrl+Shift+R`. A normal `F5` may serve cached files.

### Troubleshooting

- **Phone cannot open the debug page**: Windows Firewall blocks inbound connections by default. Allow the ports from an elevated PowerShell:

  ```powershell
  netsh advfirewall firewall add rule name="HanDeck 5202" dir=in action=allow protocol=TCP localport=5202
  netsh advfirewall firewall add rule name="HanDeck 8123" dir=in action=allow protocol=TCP localport=8123
  ```

- **IP address**: use the real Ethernet or Wi-Fi LAN address (`192.168.x.x`), not a VPN adapter.
- **Port conflict**: an older build may still hold 5202. Exit it completely. `--port` is for temporary debugging only — **changing the port is strongly discouraged**: PIN pairing on the phone always dials 5202, so only QR pairing would keep working, and every firewall rule and the address saved on already-paired phones would stop matching.
- **Linux firewall and desktop permissions**: allow TCP 5202 and UDP 5353 according to your distribution firewall. Optional tools and Wayland input/tray permissions vary by desktop; unavailable capabilities degrade instead of breaking startup.
- **Logs**: Windows uses `%LOCALAPPDATA%\HanDeck\handeck.log`; Linux uses `$XDG_DATA_HOME/HanDeck/handeck.log` (default `~/.local/share/HanDeck/handeck.log`), with 5 MB × 3 rotating files.

### Icons, strings and colors

- **Icons**: `server/editor/static/icons.js` is the only definition source; the client's `src/vendor/lucide-lite.js` is a subset of it. Add new icons to both, or the phone falls back to a plain circle.
- **i18n**: Chinese source text doubles as the key, English comes from a lookup table. A missing translation falls back to Chinese rather than showing raw keys.
- **Theme colors**: every color value in the client lives in `src/css/theme.css`.
- **Rebuild styles**: after changing class names or color tokens, rebuild the Tailwind output from `HanDeck-client/`:

  ```powershell
  npx --yes tailwindcss@3.4.17 -c tailwind.config.js -i tailwind.input.css -o src/css/tailwind.css --minify
  ```

### Packaging

The host uses **Nuitka standalone directory builds**, not a self-extracting onefile executable:

- Windows: `打包资源/windows-build.ps1` produces the portable zip, the Inno Setup installer and can drive the MSIX script.
- Linux x86_64: `打包资源/linux-build.sh` produces `dist/linux-x64/HanDeck/` and a portable `.tar.gz`; `--rpm` and `--deb` build RPM/DEB when `rpmbuild` / `dpkg-deb` are present. The script never runs `sudo` or installs system packages and reports missing `patchelf`, `rpmbuild` or `dpkg-deb` explicitly.
- Android: `cargo tauri android build --apk`; see the [client repository](https://github.com/lanzeweie/HanDesk-client) for the toolchain setup.

## Project layout

```
HanDeck/
├─ server/                      Host (Python 3.12, Windows + Linux x86_64)
│  ├─ main.py                   Single entry: tray + uvicorn + mDNS + watchdog + single-instance mutex
│  ├─ ws_handler.py             WebSocket auth, frame routing, connection pool, exec receipts
│  ├─ i18n.py                   Chinese/English strings (Chinese source text is the key)
│  ├─ netguard.py               Loopback-only requests
│  ├─ receipts.py               Captures stdout / stderr of a run
│  ├─ version_check.py          Windows channel dispatch; GitHub release on Linux
│  ├─ requirements.txt          Dependency list, grouped [cross-platform] / [Windows]
│  ├─ build.spec                Legacy PyInstaller spec (current builds use Nuitka)
│  ├─ assets/                   App and tray icons (16–512 + ico)
│  ├─ auth/                     pairing.py (QR / PIN), hmac_guard.py (per-frame signature)
│  ├─ config/                   store.py: data dir, atomic JSON IO, migration from old dirs
│  ├─ control/                  volume / brightness / hid / media / clipboard / process
│  ├─ monitor/                  hw_monitor.py: hardware polling
│  ├─ telemetry/                CPU, memory, GPU, temperature collection
│  ├─ discovery/                mDNS LAN broadcast
│  ├─ editor/                   routes.py + static/ (index.html, app.js, app.css, icons.js)
│  ├─ community/                One-click import endpoint with its three checks
│  ├─ gui/                      tray / dialogs / qr_window / update_window / about_window
│  └─ tools/                    Dev helpers such as the preview window
├─ HanDeck-client/              Android client (separate Git repository)
│  ├─ src/                      Build-free frontend: index.html + css + js + local icon font
│  └─ src-tauri/                Rust shell: mDNS scan, QR plugin, vibration, keep-awake
├─ handeck-commands-hub/        Community static site (separate Git repository)
├─ README/assets/               Screenshots used by the READMEs
├─ tools/                       make_icons.py, serve_client.py
└─ docs/                        Design notes: dark mode, receipt protocol, telemetry, community schema
```

| Path | Responsibility |
| --- | --- |
| `server/` | All host code in one process and one port: tray plus Web service |
| `server/auth/` | QR / PIN pairing and HMAC verification — change with care |
| `server/control/` | Volume, brightness, input simulation, media, clipboard, process trees |
| `server/editor/` | Browser config UI (writes `_exec`, loopback only) |
| `server/community/` | Import receiver with its field whitelist |
| `server/gui/` | Every dialog and the resident tray |
| `HanDeck-client/` | Phone UI; the same frontend ships as an app and runs in a browser |
| `handeck-commands-hub/` | Community site (GitHub Pages + Supabase, no backend of its own) |
| `docs/` | Design notes; when they disagree with the code, the code wins and the doc is updated |

> `HanDeck-client/` and `handeck-commands-hub/` are independent Git repositories that the main repository does not track; run `git status` inside each.

## Repositories

| Repository | Description |
| --- | --- |
| [lanzeweie/HanDesk](https://github.com/lanzeweie/HanDesk) | Host, Web editor, protocol and docs |
| [lanzeweie/HanDesk-client](https://github.com/lanzeweie/HanDesk-client) | Android client (Tauri 2 + plain static frontend) |
| [handeck-commands-hub](https://zephyr8568.github.io/handeck-commands-hub/) | Command hub site |
| [Microsoft Store](https://apps.microsoft.com/detail/9pc5zqbjrt5w) | Host installer for Windows |

## Known limitations

- **Platform**: the host supports Windows 10 / 11 and Linux x86_64 (desktop session or `--headless`). The first Linux release has no GPU telemetry or media thumbnails and degrades when optional tools or desktop permissions are unavailable; it does not claim support for every Linux distribution.
- **Linux packaging boundary**: the portable `.tar.gz` is produced from the Nuitka standalone tree; RPM/DEB require `rpmbuild` / `dpkg-deb` and still need real installation validation on the declared target distribution. The highest required GLIBC symbol is recorded from the artifact instead of guessed from the build host.
- **Transport**: WebSocket traffic is plain `ws://`. Identity and anti-replay come from signatures; payloads are not encrypted. A sniffer on the same segment sees who sends which `action_id` and arguments, but never the command that actually runs.
- **Privilege boundary**: Windows UIPI blocks simulated input from reaching elevated windows (Task Manager, UAC prompts). On Linux, Wayland compositors may reject global input injection and X11/Wayland should not be treated as equivalent.
- **Editor scope**: the Web editor is loopback-only by design, so phones cannot open it.
- **Community import**: one-click import only targets `127.0.0.1` on the browser's machine, so it does nothing in a phone browser.
- **Browser preview**: in a phone browser there is no mDNS discovery and clipboard reads are restricted by browser policy; install the app for the full experience.
