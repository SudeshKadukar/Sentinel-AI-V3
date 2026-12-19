# Sentinel AI V3

Local research prototype. Open index.html for the offline layout, or start the backend to use the same dashboard with live inference. No sample results are generated.

## Windows / macOS / Linux
From the project folder:
```
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 and allow camera access. First inference downloads YOLO weights. Optional React frontend from V2 remains in frontend/; see README.md. V3 dashboard needs no npm installation.

V3 adds camera selection (one active camera), low-light enhancement, display-only person masking, snapshots, alert filtering, CSV export, browser print/PDF and real alert summaries. Reports cover latest 200 alerts. Display masking does not anonymize stored evidence or transmitted frames. Use only authorized cameras; keep server local. No authentication is implemented. No certified safety claims. Pose fall logic is heuristic. Optional custom PPE/fire model, MQTT and Telegram configuration remain as in V2. Simultaneous multi-camera, predictive risk, AI copilot, video recording, multilingual alerts and user authentication are not implemented.

Run `python -m pytest -q` from backend. Ten backend tests passed in the build environment. Live inference, webcam and browser interaction were not tested there.
