<div align="center">

# 🖨️ X16 AI Printer Rescue

**Fix the *"Generation Failed"* error on X16 / "Audio Print" / Tiny Print AI thermal printers — using your own Gemini API key and direct Bluetooth LE printing.**

[![CI](https://github.com/KevinFalck/x16-ai-printer-rescue/actions/workflows/ci.yml/badge.svg)](https://github.com/KevinFalck/x16-ai-printer-rescue/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Protocol: BLE 51 78](https://img.shields.io/badge/BLE-51%2078%20%2F%20PD01-0082FC?logo=bluetooth&logoColor=white)](#documented-frogtosea-protocol)
[![Language: EN / FR](https://img.shields.io/badge/Docs-English%20%7C%20Fran%C3%A7ais-success)](README.fr.md)

<img src="docs/example-rainbow-cat.jpg" alt="Example coloring page generated with Gemini and optimized for 58mm thermal printing" width="260" />

*Generated locally in ~2.3 seconds (`~$0.03` per drawing) and auto-printed full-width (`384 px`) straight from the printer's physical voice button.*

</div>

---

## Why This Exists

On **December 25–26, 2026**, many kids unwrapped **Shenzhen X16 AI voice thermal printers** (JieLi `AC7911BB` / FreeRTOS, advertised over BLE as `Audio Print-XXXX`, ecosystem **Tiny Print / FrogToSea**) only to hit **"Generation Failed"** on every voice prompt.

Live network diagnostics revealed the root cause was **not** the Wi-Fi, router, or printer hardware — it was an outage on FrogToSea's cloud backend:

| Official FrogToSea Service | Endpoint | Dec 26, 2026 | Dec 27, 2026 |
|---|---|---|---|
| `textToPic` | `http://36.248.221.200:6712` | ❌ `Connection refused` | ✅ Online (`TornadoServer/4.0`) |
| `styleFilter` | `http://36.248.221.200:6000` | ❌ `Connection refused` | ✅ Online (`TornadoServer/4.0`) |
| `rtosWebSocket` | `ws://36.248.221.203:9000` | ❌ `Connection refused` | ❌ `Connection refused` |
| `AiComment` (`/getTime?`, `/toSpeech?`) | `http://3.144.26.214:6059` | ❌ Hung `>15s` (0 bytes) | ✅ Online (`TornadoServer/6.5.10`, recovered ~02:04 CET) |
| `ai_audio` (`/uploadImage?`, ASR) | `http://3.144.26.214:8510` | ⚠️ Online (FR→ZH bugs) | ⚠️ Online |
| `ctrl` / `ota` / `xwch_app` | `:9246` / `:4040` / `:7425` | ✅ Online (plain HTTP) | ✅ Online (plain HTTP) |

Because **100% of the printer's cloud API is plain HTTP** and dynamically routed by `getCtrlInfo`, **this tiny local server brings the physical voice button back to life** — with better speech recognition for kids, cleaner coloring-page artwork, full-width printing, and a **1-command switch** back to official servers anytime.

---

## How It Works

```mermaid
flowchart LR
    P["X16 Printer<br/>(Physical Voice Button)"] -->|"1. DNS query (UDP/53)"| D["dns_relay.py<br/>(only overrides printer IP)"]
    D -->|"x16 / xwch_* → Host IP"| P
    P -->|"2. POST /ctrl?act=getCtrlInfo"| S["server.py<br/>(local HTTP router)"]
    P -->|"3. POST /uploadImage (voice.mp3)"| S
    S -->|"4. Kid-friendly STT (~1–3s)"| G1["Gemini 3 Flash Preview"]
    S -->|"5. POST /toSpeech (netType = style)"| S
    S -->|"6. Drawing (~2.3s, ~$0.03)"| G2["Gemini 3.1 Flash Lite Image"]
    G2 -->|"7. 4-side crop + 384px thermal B&W"| B["ble_printer.py<br/>(BLE 51 78 / ae01)"]
    B -->|"8. Paper prints automatically"| P
```

> **Native screen preview (`aiPicUrl`):** Since Dec 27, 2026, `server.py` returns the exact official FrogToSea `/getTime?` and `/toSpeech?` JSON schemas (`data: [{"aiPicUrl": "http://<host>:16059/files/<id>.jpg"}]`, `typeId: 3`, `audioData: []`, `isPrint: 0`, `isPlay: 0`, `code: 4`) so the printer displays the real Gemini drawing cleanly on its screen instead of *"Generation Failed"*! Set `BLE_AUTO_PRINT=false` in `.env` if you want to print purely via the printer's Wi-Fi download. Use `./switch_mode.sh official` anytime to switch straight back to FrogToSea!

---

## Quick Start (2 Minutes)

### Prerequisites
- macOS or Linux host on the **same Wi-Fi LAN** as the printer (with Bluetooth LE support)
- Python 3.10+
- A **Google AI Studio** API key (`GEMINI_API_KEY`) from [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
- Ability to set your router's **LAN DHCP DNS** to your host's IP *(with your router IP as Secondary DNS so no other device ever loses internet!)*

### 1. Clone & install
```bash
git clone https://github.com/KevinFalck/x16-ai-printer-rescue.git
cd x16-ai-printer-rescue
./setup.sh
```

### 2. Configure `.env`
Edit `.env` (created automatically from `.env.example`, ignored by git):
```env
GEMINI_API_KEY=your_key_here
PRINTER_IP=192.168.0.XXX          # Find it in your router DHCP client list (often named AC79NN)
# Optional overrides:
# MAC_IP=192.168.0.YYY            # Auto-detected if omitted
# UPSTREAM_DNS=192.168.0.1
# BLE_DEVICE_NAME=Audio Print     # Prefix used for auto-discovery
# BLE_ADDR=                       # Optional exact BLE UUID / MAC
```

### 3. Point DHCP DNS temporarily to your host
In your router's **LAN → DHCP Server** settings:
- **Primary DNS:** your host's LAN IP (`MAC_IP`)
- **Secondary DNS:** your router's IP *(safety net — other LAN devices stay online even when the server is stopped)*

Restart the printer once so it picks up the DNS lease.

### 4. Launch!
```bash
./run_server.sh
```
- `sudo` is requested **only** to bind UDP port `53` for the selective DNS relay.
- On macOS, grant **Bluetooth** permission to Terminal when prompted the first time.
- Press the printer's **physical voice button**, say *"a dragon eating pizza"*, and wait ~10 seconds!

---

## Everyday Commands

| Command | Description |
|---|---|
| `./run_server.sh` | Start selective DNS relay + Gemini server + BLE auto-print |
| `./switch_mode.sh status` | Check if official FrogToSea servers are back online |
| `./switch_mode.sh official` | Switch back to 100% official passthrough (no router edit needed) |
| `./switch_mode.sh gemini` | Switch back to your local Gemini key |
| `./capture_official_tospeech.sh` | Probe `AiComment` (`/getTime?` & `/toSpeech?`) to capture official JSON when recovered |
| `./.venv/bin/python ble_printer.py img.jpg` | Manually print any image full-width (`384 px`) over BLE (`--dither` for sketches/shading) |

To **fully restore your network** when not using the server, clear Primary & Secondary DNS in your router DHCP settings and press `Ctrl+C`.

### Automatic Recovery Alert on macOS (Every 3 Hours)

`check_and_notify.py` silently monitors `AiComment/getTime?` (`3.144.26.214:6059`), `textToPic:6712`, `styleFilter:6000`, and `rtosWebSocket:9000`. As soon as `AiComment` or `textToPic` comes back online, it sends a **native macOS notification** and captures the real `POST /getTime?` and `POST /toSpeech?` responses into `official_recovery_capture.txt`.

```bash
# Test immediately with a notification toast
./.venv/bin/python check_and_notify.py --test-notify

# Inspect check history
cat monitor.log
```

To run it automatically every 3 hours (`StartInterval = 10800`), save the following to `~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist` (replacing `/PATH/TO/x16-ai-printer-rescue`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.x16.frogtosea-monitor</string>
  <key>ProgramArguments</key>
  <array>
    <string>/PATH/TO/x16-ai-printer-rescue/.venv/bin/python</string>
    <string>/PATH/TO/x16-ai-printer-rescue/check_and_notify.py</string>
  </array>
  <key>StartInterval</key>
  <integer>10800</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/dev/null</string>
  <key>StandardErrorPath</key>
  <string>/PATH/TO/x16-ai-printer-rescue/monitor.err.log</string>
</dict>
</plist>
```

Enable / remove:
```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist
launchctl bootout "gui/$(id -u)/com.x16.frogtosea-monitor" && rm -f ~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist
```

---

## Art Styles (`netType` Mapping)

All 10 styles requested by the X16 UI are supported with custom thermal-printer prompts (clean white interiors for coloring, automatic Floyd-Steinberg dithering for shaded styles):

| `netType` | Style | Thermal Rendering | Verified |
|---|---|---|---|
| `1` | Simple Drawing (*Dessin simple*) | Crisp unshaded coloring outlines | ✅ Live |
| `2` | Line Art (*Art linéaire*) | Fine vector-style contours | ✅ Live |
| `3` | Sketch (*Esquisse*) | Pencil hatching + dithering | Mapped |
| `4` | Anime (*Animé*) | Manga ink + comic dithering | Mapped |
| `5` | Cartoon (*Dessin animé*) | Bold playful comic lines | Mapped |
| `6` | Ink Painting (*Peinture à l'encre*) | Sumi-e brush + dithering | Mapped |
| `7` | Paper Cut (*Découpage papier*) | Clean coloring drawing + **automatic smooth dashed scissor-cut contour & scissors icon** (`render_papercut_outline`) | Mapped |
| `8` | Post-it | Cute sticky-note frame + big note text + doodle + dashed lines (`story_card.py`) | Mapped |
| `9` | Knowledge Cards (*Cartes de connaissance*) | Full encyclopedia sheet with big illustration, 3-stat ID grid, 4 rich facts, wow-fact & upside-down mini-quiz (`story_card.py`) | ✅ Live |
| `10` / `12` | Storybook (*Livre d'images d'histoire*) | **4-panel comic/BD strip** with narration boxes, 2-character speech bubbles, SFX starbursts & parallel drawings (`story_card.py`) | ✅ Live (`12`) |

> **Tip:** Storybook mode (`netType=12`) generates 4 consistent comic-panel drawings in parallel (`~$0.13`, `~4.7 s` art) with real 2-character dialogue, narration boxes, and a closing punchline! Set `STORY_PANELS=1` (or `2`–`6`) in `.env` to tune length & cost.
> **Helping others:** If a style `3–8` sends a different `netType` on your firmware, check the Terminal log (`netType=X`) and open a quick issue or PR!

---

## Cost & Speed Sweet Spot

Measured on real prompts using official Google AI Studio pricing (100% configurable in `.env`):

| Component | Default Model | Measured Speed | Approx. Cost / Drawing |
|---|---|---|---|
| Speech-to-text (child-friendly) | `gemini-3-flash-preview` | `~2.5 s` | `< $0.0001` |
| Image generation | **`gemini-3.1-flash-lite-image`** | **`~2.3 s`** | **`~$0.034` (~0.03 €)** |
| BLE auto-print (`384 px`) | `ble_printer.py` (`chunk=180`) | `~5–8 s` | Free |
| **Total** | | **`~10–13 s`** | **`~$0.034` (~0.03 €)** |

*Tip:* Prefer `gemini-3.1-flash-image` (`~$0.067` / image, `~7.5–10 s`)? Set `IMAGE_MODEL=gemini-3.1-flash-image` in `.env`. On our thermal `384 px` tests, `gemini-3.1-flash-lite-image` was 3× faster, 2× cheaper, and equally adorable for coloring pages.

---

## Documented FrogToSea Protocol

### HTTP Flow (Plain HTTP, No TLS)
1. **OTA check:** `POST http://xwch_ota.frogtosea.com:4040/aiModel?act=getVersionInfo&token=...`
2. **Service discovery:** `POST http://x16.frogtosea.com:9246/ctrl?act=getCtrlInfo&user_id=qinqi&productType=common`
   - Returns JSON mapping every microservice key (`AiComment`, `ai_audio`, `textToPic`, `styleFilter`, `rtosWebSocket`, etc.) to `http://ip:port` or `ws://ip:port`.
3. **Device auth:** `POST http://xwch_app.frogtosea.com:7425/abc456` (`act=465632&user_id=qinqi&devId=...&devType=QIN01`)
4. **Time sync:** `POST <AiComment>/getTime?`
   - Official response (captured Dec 27, 2026):
     `{"status": "success", "ip": "<client_ip>", "timezone": "Europe/Paris", "localTime": "YYYY-MM-DD HH:MM:SS", "timestamp": 1798333474}`
5. **Voice upload:** `POST <ai_audio>/uploadImage?` (multipart `voice.mp3`, `16 kHz mono 32 kbps`, header `languageId: 3` = French)
   - *Firmware quirk:* bare `\r` (without `\n`) before `Content-Length:` and `Connection:` headers — handled gracefully by `server.py`.
6. **ASR polling:** `POST <ai_audio>/aiModel?act=get_senseVoice_asr&...&queueId=<id>` → returns `code: 4` and `data: [{"text": "...", "language": 2}]`.
7. **Drawing request:** `POST <AiComment>/toSpeech?...&userTxt=<words|separated|by|pipes>&queueId=<id>&netType=<style>&mode=2`
   - **Queued (`code: 1`):**
     `{"result": "ok", "numberOfQueue": 1, "queueTime": 0, "queueId": "<id>", "typeId": 3, "data": [], "audioData": [], "isPrint": 0, "isPlay": 0, "code": 1}`
   - **Completed (`code: 4`, captured Dec 27, 2026):**
     `{"result": "ok", "numberOfQueue": 0, "queueTime": 0, "queueId": "<id>", "typeId": 3, "data": [{"aiPicUrl": "http://.../image.jpg"}], "audioData": [{"audioUrl": "http://..._1.mp3", "textnum": 1}, {"audioUrl": "http://..._2.mp3", "textnum": 2}], "isPrint": 1, "isPlay": 1, "code": 4}`
   - Audio clips are **24 kHz mono MP3 (`~48–56 kbps`)**; `server.py` synthesizes cheerful native French narration via `edge-tts` (`fr-FR-EloiseNeural`, free, exact 24 kHz mono MP3 match, offline macOS `say` + `ffmpeg` fallback).

### Bluetooth LE (`51 78` / Cat Printer / PD01)
- Advertised UUID: `0000af30-0000-1000-8000-00805f9b34fb`
- Print service: `0000ae30-0000-1000-8000-00805f9b34fb`
  - Write (no response): `0000ae01-...`
  - Notify (status / `0xAE` flow control): `0000ae02-...`
- Frame format: `[0x51, 0x78, CMD, 0x00, LEN_LO, LEN_HI, PAYLOAD..., CRC8(poly=0x07), 0xFF]`
- Commands used: `0xA3` (state), `0xA4` (quality), `0xAF` (energy), `0xBE` (drawing mode), `0xA6` (lattice start/end), `0xA2` (`384 px` / 48-byte LSB-first raster row), `0xA1` (feed).

---

## Troubleshooting

- **`HTTP Error 402: Payment Required`:** Your Google AI Studio prepayment credits are depleted — top up at [aistudio.google.com/projects](https://aistudio.google.com/projects).
- **`BleakBluetoothNotAvailableError (DENIED_BY_USER)` on macOS:** Enable **Terminal** under *System Settings → Privacy & Security → Bluetooth*.
- **Printer doesn't hit `run_server.sh`:** Check `PRINTER_IP` in `.env`, confirm router DHCP DNS points to your host, and power-cycle the printer to refresh its DHCP lease.
- **No other device loses internet:** `dns_relay.py` forwards **all** queries unmodified except the 4 FrogToSea domains from `PRINTER_IP`, and your router IP is set as Secondary DNS.

---

## Project Layout

```text
.
├── run_server.sh                  # One-command launcher (DNS relay + Gemini server + BLE)
├── switch_mode.sh                 # Instant toggle: gemini | official | status
├── capture_official_tospeech.sh   # Probe AiComment when official servers recover
├── check_and_notify.py            # Optional 3-hour macOS recovery notifier + auto-capture
├── setup.sh                       # Creates .venv and installs requirements
├── server.py                      # Multi-port HTTP server + auto-BLE trigger
├── gemini_client.py               # Zero-dependency Gemini STT + image generation client
├── styles.py                      # 10 thermal-optimized art styles + comic panel prompt builder
├── story_card.py                  # Crisp 384px BD comic strip, knowledge card & post-it renderer
├── tts_helper.py                  # Natural French 24kHz mono MP3 narration (edge-tts + say fallback)
├── usage_stats.py                 # Persistent today / 7-day / total usage & cost tracker
├── ble_printer.py                 # BLE 51 78 full-width (384px) driver with flow control & split 0xA1 feed
├── dns_relay.py                   # Selective UDP/53 forwarding relay
├── proxy_capture.py               # Transparent TCP/HTTP/WS/TLS diagnostic proxy
├── requirements.txt               # bleak + pillow
└── .env.example                   # Configuration template (copy to .env)
```

---

## Disclaimer & Privacy

- This project is strictly intended for **interoperability and repairing hardware you personally own**.
- **Never commit `.env`** (already listed in `.gitignore`).
- Licensed under the [MIT License](LICENSE). Contributions welcome!
