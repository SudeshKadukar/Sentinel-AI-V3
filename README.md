# Sentinel AI V3 | Emergency Safety System

Sentinel uses a browser webcam, YOLO11 and a FastAPI backend to track objects and flag events for human review. The dashboard shows live detections and retains incident history in a local SQLite database.

## Features

| Area | Functionality |
| --- | --- |
| Live monitoring | Object detection, tracking IDs, counts by category, pose overlays, heatmaps and line-crossing counters |
| Safety advisories | Camera-defined restricted zones, possible falls and injuries, prolonged immobility, potentially unattended bags and image-space proximity |
| Incident review | Evidence snapshots, severity, acknowledgement, resolution, search, CSV export and printable reports |
| Notifications | Browser siren and voice warnings, with optional Telegram and MQTT notifications |

## Run locally

Install Python 3.11 or 3.12. From the repository root on Windows, run this in PowerShell.

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import app; from pro import Rules, fall_candidate, evidence, notify, ROOT; print('Imports OK')"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8002
```

On macOS or Linux, use `python3 -m venv .venv` and replace the PowerShell interpreter path with `.venv/bin/python`. The first startup fetches the default YOLO weights if needed. Open the dashboard, enable emergency audio, start the camera, and grant webcam access. Use [the dashboard](http://127.0.0.1:8002) and [the health endpoint](http://127.0.0.1:8002/health).

## Configuration

Set these environment variables in the server process before startup.

| Variables | Purpose |
| --- | --- |
| `YOLO_MODEL`, `POSE_MODEL`, `ENABLE_POSE`, `YOLO_DEVICE` | Select detection and pose weights. The defaults enable both models on the CPU. |
| `SAFETY_MODEL` | Supply compatible weights for fire, smoke or missing PPE detections. |
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | Enable Telegram alerts. |
| `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD` | Publish advisories to the configured broker at `sentinel/advisory`. |
| `SENTINEL_DB`, `SENTINEL_DATA` | Set the SQLite path and evidence directory. Defaults are `backend/incidents.db` and `backend/data/`. |

## Hosted dashboard

The dashboard expects the FastAPI service on its own origin. A static upload of `index.html` can display the interface. Live monitoring also needs the `/health` and `/alerts` API routes and the `/pro/ws` WebSocket endpoint. Keep incident data behind access controls and use durable storage for deployments that retain records.

## Verification

Run `python -m pytest -q` from `backend/` with the project environment active. The tests cover safety rules, evidence writing, the dashboard route, legacy incident migration and incident status updates.

The fall and injury workflows flag observable patterns for human review. Evidence may include people visible to the camera. Use authorized cameras and keep credentials, evidence, model weights and local databases out of Git.
