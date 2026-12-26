# Contributing

Thank you for helping other parents keep their kids' AI thermal printers working!

## High-Value Contributions
1. **Official `POST /toSpeech` response schema:** When FrogToSea's `AiComment` server recovers, run `./capture_official_tospeech.sh` and share the sanitized JSON response (strip `devId`, `authId`, and IPs) so the printer screen displays the native confirmation instead of *"Generation Failed"*.
2. **Exact `netType` mappings (modes `3–10`):** Share the `netType=<N>` printed in Terminal for each style on your firmware.
3. **Other X16 clones / BLE names / languages:** PRs adding safe, optional configuration are welcome.

## Before Submitting a PR
- Never commit `.env`, API keys, MAC addresses, CoreBluetooth UUIDs, or raw `authId` tokens.
- Run:
  ```bash
  python3 -m py_compile server.py gemini_client.py styles.py ble_printer.py dns_relay.py proxy_capture.py
  bash -n run_server.sh switch_mode.sh setup.sh capture_official_tospeech.sh
  ```
