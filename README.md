# Sentinel AI Pro
Local computer vision research prototype. Not a certified safety system. Obtain consent before recording people. Keep server bound to loopback; no authentication is implemented.

## Windows setup (Python 3.10–3.12, Node 20+)
Terminal 1: `cd backend`, `python -m pip install -r requirements.txt`, `python -m uvicorn app:app --host 127.0.0.1 --port 8000`.
Terminal 2 (project root): `cd frontend`, `npm install`, `npm run dev`. Open http://localhost:5173 and allow camera access. First inference downloads YOLO11n and YOLO11n-pose weights. CPU inference can be slow. No API key needed.

## Features
Live browser webcam, YOLO detection, centroid tracking, pose keypoints, horizontal torso candidate, configurable rectangular zone, 3-frame advisory rule, cooldown, session heatmap, SQLite history, JPEG evidence, optional browser voice, Telegram and MQTT notifications. Zone and heatmap are session-local. Evidence is unannotated camera imagery; delete data and incidents.db to clear history. Use only consenting subjects. No facial recognition.

## Optional integrations (PowerShell, before starting backend)
`$env:ENABLE_POSE='0'` disables pose inference. `$env:SAFETY_MODEL='C:\models\safety.pt'` enables custom YOLO detection weights with labels fire, smoke, no_helmet, no_hardhat, no_vest or no_safety_vest. No such weights are bundled. Custom detections are grouped by label rather than individually tracked. Validate all models with representative data. A horizontal torso is not proof of a fall.
Set `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` to enable messages. Set `MQTT_HOST`, optional `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD` to publish JSON advisories to `sentinel/advisory`. Use a private trusted broker; this prototype does not configure TLS. External notifications are best effort, not guaranteed. Never connect to automatic machine shutdown or safety actuators. 

## Tests
`cd backend; python -m pytest -q`. Eight tests passed in authoring environment. YOLO inference, camera, external services and frontend production build are not verified there. Tests use synthetic inputs for rule verification only, never for live dashboard detections.

## Not implemented
Multi-camera dashboard, video clips, AI copilot, predictive risk model, daily reports, email, multilingual voice selection, authentication, camera health monitoring, low-light enhancement, Jetson optimization and production deployment. SQLite and centroid tracking are retained instead of PostgreSQL and ByteTrack. No accuracy or safety certification claims.
