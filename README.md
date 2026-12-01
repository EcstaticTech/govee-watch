# govee-watch

Version `0.5.0`. govee-watch scans BLE advertisements and controls Govee bulbs on Windows.

## Setup

1. Create a virtual environment with `python -m venv .venv`.
2. Activate the environment with `.\.venv\Scripts\Activate.ps1`.
3. Install the package with `pip install -e .`.

## Configuration

The application loads settings from environment variables or a `.env` file via `govee_watch.config`:

- `TARGET_MODELS` (default: `H6008,H6001,H612F`; `H612F` is scan-only)
- `GOVEE_BLE_WRITE_CHAR` (default: `00010203-0405-0607-0809-0a0b0c0d2b11`)
- `GOVEE_BLE_CONNECT_TIMEOUT` (default: `10.0`)
- `GOVEE_BLE_WRITE_DRAIN_SECONDS` (default: `0.05`)
- `GOVEE_BLE_RETRIES` (default: `3`)
- `GOVEE_BLE_RETRY_BACKOFF` (default: `1.0`)
- `GOVEE_RADIO_LOCK_TIMEOUT` (default: `15.0`)
- `GOVEE_PRESENCE_WRITE_INTERVAL` (default: `30.0`)
- `GOVEE_DATA_DIR` (default: `data`)
- `GOVEE_AWAY_SECONDS` (default: `60`)
- `GOVEE_RETENTION_DAYS` (default: `30`)
- `GOVEE_API_HOST` (default: `127.0.0.1`)
- `GOVEE_API_PORT` (default: `8765`)
- `GOVEE_CLI_RETRY_SECONDS` (default: `3.0`)

## Data directory

Store `devices.json` and `presence.db` in `data/` (gitignored):

- `data/devices.json` — Hand-edited device and group registry. Tool code reads this file only.
- `data/presence.db` — SQLite store with debounced writes and daily 30-day retention pruning.
- `data/unknown_devices.jsonl` — Log of unregistered BLE advertisements with promotion templates.

## Start the service

Run the background service:

```powershell
python -m govee_watch.service
```

Open the web UI at `http://127.0.0.1:8765/`. Open the API docs at `http://127.0.0.1:8765/docs`.

## API examples (port 8765)

```powershell
# List devices and groups
curl.exe http://127.0.0.1:8765/devices
curl.exe http://127.0.0.1:8765/groups

# Control a group (best-effort across all devices)
curl.exe -X POST http://127.0.0.1:8765/group/Ceiling%20Lights/power -H "Content-Type: application/json" -d "{\"on\": false}"
curl.exe -X POST http://127.0.0.1:8765/group/Ceiling%20Lights/color -H "Content-Type: application/json" -d "{\"color\": \"FF8000\", \"brightness\": 75}"
curl.exe -X POST http://127.0.0.1:8765/group/Ceiling%20Lights/white -H "Content-Type: application/json" -d "{\"temperature\": \"warm\"}"

# Control white mode on one device
curl.exe -X POST http://127.0.0.1:8765/white/H6001%20Lamp -H "Content-Type: application/json" -d "{\"temperature\": 4000}"
```

## CLI usage

`govee-watch` calls the local service API on `http://127.0.0.1:8765`:

```powershell
govee-watch registry-check
govee-watch status --json
govee-watch power "H6001 Lamp" --on
govee-watch color "H6001 Lamp" FF8000 --brightness 75
govee-watch white "H6001 Lamp" warm
govee-watch white "Ceiling Lights" cool
govee-watch power "Ceiling Lights" --off
```

## Deferred items

- **W5.3 (H5075 passive decode):** Deferred because no H5075 sensor hardware is present yet.

## Unit tests

```powershell
python -m unittest discover -s tests
```
## Disclaimer

```This is an unofficial integration and is not affiliated with or endorsed by Govee. "Govee" is a trademark of its respective owner. Use at your own risk.

The undocumented account API, MQTT and LAN paths are reverse-engineered and can stop working whenever Govee changes them. The documented Developer API path is the stable one; everything built on top of it is best-effort by nature.```