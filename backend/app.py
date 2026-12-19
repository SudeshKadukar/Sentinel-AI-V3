import os,asyncio,time,sqlite3,threading,traceback,json,csv,io,re
from pathlib import Path
from collections import Counter,deque
from contextlib import closing,asynccontextmanager
from uuid import uuid4
import torch
from ultralytics import YOLO
import cv2
import numpy as np
from fastapi import FastAPI,WebSocket,WebSocketDisconnect,HTTPException,Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse,JSONResponse,Response,StreamingResponse
from cloud_history import CloudHistory, CloudStorageError
from pro import ROOT, Rules, evidence, fall_candidate, notify, severity
DB=Path(os.getenv('SENTINEL_DB',str(Path(__file__).with_name('incidents.db'))))
MODEL=os.getenv('YOLO_MODEL','yolo11n.pt');DEVICE=os.getenv('YOLO_DEVICE','cpu')
lock=threading.Lock();model=None;pose_model=None;safety_model=None;warnings=[]
@asynccontextmanager
async def lifespan(app):
    global model,pose_model,safety_model
    if shared_history is not None:
        await asyncio.to_thread(shared_history.ensure_ready)
    blank=np.zeros((480,640,3),np.uint8)
    model=YOLO(MODEL);model.predict(blank,device=DEVICE,verbose=False)
    print('OBJECT DETECTION READY',flush=True)
    for kind,path in [('pose',os.getenv('POSE_MODEL','yolo11n-pose.pt') if os.getenv('ENABLE_POSE','1')=='1' else None),('safety',os.getenv('SAFETY_MODEL'))]:
        if path:
            try:
                m=YOLO(path);m.predict(blank,device=DEVICE,verbose=False)
                if kind=='pose':pose_model=m
                else:safety_model=m
            except Exception as e:warnings.append(kind+' unavailable: '+str(e));traceback.print_exc()
    yield
app=FastAPI(title='Sentinel AI V3',lifespan=lifespan)
ORIGINS=[f'http://{host}:{port}' for host in ('localhost','127.0.0.1') for port in (5173,8000,8001,8002)]
for name in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    hostname = os.getenv(name, "")
    if re.fullmatch(r"[a-zA-Z0-9.-]+\.vercel\.app", hostname):
        ORIGINS.append(f"https://{hostname}")
app.add_middleware(CORSMiddleware,allow_origins=ORIGINS,allow_methods=['GET','POST'],allow_headers=['*'])
ALERT_STATUS_COLUMNS = {
    "status": "TEXT NOT NULL DEFAULT 'open'",
    "severity": "TEXT NOT NULL DEFAULT 'advisory'",
    "acknowledged_at": "REAL",
    "resolved_at": "REAL",
}


def initialize_schema(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY, timestamp REAL, label TEXT,
            confidence REAL, track_id INTEGER
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY, timestamp REAL, kind TEXT,
            confidence REAL, evidence TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            severity TEXT NOT NULL DEFAULT 'advisory',
            acknowledged_at REAL, resolved_at REAL
        )"""
    )
    columns = {row["name"] for row in db.execute("PRAGMA table_info(alerts)")}
    if ALERT_STATUS_COLUMNS.keys() - columns:
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(alerts)")}
            for name, definition in ALERT_STATUS_COLUMNS.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE alerts ADD COLUMN {name} {definition}")
            if "severity" not in columns:
                kinds = db.execute("SELECT DISTINCT kind FROM alerts").fetchall()
                db.executemany(
                    "UPDATE alerts SET severity = ? WHERE kind = ?",
                    [(severity(row["kind"]), row["kind"]) for row in kinds],
                )


def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        initialize_schema(db)
        return db
    except sqlite3.Error:
        db.close()
        raise


storage = os.getenv("SENTINEL_STORAGE", "local")
shared_history = None
if storage == "cloud":
    shared_history = CloudHistory(os.environ["SENTINEL_STORAGE_PREFIX"], initialize_schema)


def history_query(operation, *, write=False):
    if shared_history is not None:
        return shared_history.query(operation, write=write)
    with closing(connect()) as db, db:
        return operation(db)


@app.exception_handler(CloudStorageError)
async def storage_unavailable(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


def origin_allowed(connection: Request | WebSocket) -> bool:
    origin = connection.headers.get("origin")
    url = connection.url
    scheme = {"ws": "http", "wss": "https"}.get(url.scheme, url.scheme)
    return origin is None or origin == f"{scheme}://{url.netloc}" or origin in ORIGINS


if shared_history is not None:
    from operator_access import install_operator_access

    install_operator_access(app, origin_allowed)


class Tracker:
    def __init__(self):self.previous={};self.next_id=1;self.last={};self.history=deque(maxlen=100)
    def update(self,boxes):
        now=time.monotonic();used=set();current={}
        observations = []
        for b in boxes:
            x,y,X,Y=b['box'];center=((x+X)/2,(y+Y)/2)
            candidates=[((center[0]-p[1][0])**2+(center[1]-p[1][1])**2,i) for i,p in self.previous.items() if i not in used and p[0]==b['label'] and now-p[2]<3]
            dist,i=min(candidates,default=(float('inf'),0))
            if dist>=100**2:
                i=self.next_id;self.next_id+=1
                self.history.appendleft({'label':b['label'],'track_id':i,'timestamp':time.time()})
            used.add(i);current[i]=(b['label'],center,now);b['track_id']=i
            if now-self.last.get(b['label'],-1000)>30:
                observations.append((time.time(), b['label'], b['confidence'], i))
                self.last[b['label']]=now
        if observations:
            try:
                history_query(lambda db: db.executemany(
                    'INSERT INTO incidents(timestamp,label,confidence,track_id) VALUES(?,?,?,?)',
                    observations,
                ), write=True)
            except CloudStorageError:
                traceback.print_exc()
        self.previous={i:p for i,p in self.previous.items() if now-p[2]<3};self.previous.update(current);return boxes
def boxes_from(r):
    return [{'label':r.names[int(b.cls.item())],'confidence':float(b.conf.item()),'box':b.xyxy[0].tolist()} for b in r.boxes]
def detect(data,tracker,rules,zone,advanced=True):
    global pose_model,safety_model
    start=time.perf_counter();frame=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
    if frame is None:raise ValueError('Invalid JPEG')
    h,w=frame.shape[:2]
    if h*w>1920*1080:raise ValueError('Frame too large')
    with lock:
        objects=boxes_from(model.predict(frame,conf=.35,imgsz=640,device=DEVICE,verbose=False)[0])
        if advanced and safety_model is not None:
            try:objects.extend(boxes_from(safety_model.predict(frame,conf=.5,device=DEVICE,verbose=False)[0]))
            except Exception as e:warnings.append('Safety inference disabled: '+str(e));safety_model=None;traceback.print_exc()
        if advanced and pose_model is not None:
            try:
                p=pose_model.predict(frame,conf=.45,device=DEVICE,verbose=False)[0]
                if p.keypoints is not None:
                    for b,k in zip(p.boxes,p.keypoints.data.cpu().numpy()):
                        x,y,X,Y=b.xyxy[0].tolist();cx=(x+X)/2;cy=(y+Y)/2
                        matches=[o for o in objects if o['label']=='person' and o['box'][0]<=cx<=o['box'][2] and o['box'][1]<=cy<=o['box'][3]]
                        if matches:
                            o=min(matches,key=lambda o:abs((o['box'][0]+o['box'][2])/2-cx));o['pose']=k.tolist();o['fall_candidate']=fall_candidate(k)
            except Exception as e:warnings.append('Pose inference disabled: '+str(e));pose_model=None;traceback.print_exc()
    objects = tracker.update(objects)
    events=[]
    if advanced:
        for kind, obj in rules.evaluate(objects, w, h, zone):
            try:
                event = record_alert(frame, kind, obj["confidence"])
                events.append(event)
                notify(event)
            except Exception:
                traceback.print_exc()
    return {'width':w,'height':h,'detections':objects,'counts':dict(Counter(o['label'] for o in objects)),'alerts':events,'heatmap':rules.heat.tolist(),'zone':zone,'entries':rules.entries,'exits':rules.exits,'history':list(tracker.history),'warnings':warnings[-5:],'inference_ms':round((time.perf_counter()-start)*1000,1)}
def record_alert(frame, kind, confidence):
    if shared_history is None:
        name = evidence(frame)
    else:
        name = uuid4().hex + ".jpg"
        encoded, photo = cv2.imencode(".jpg", frame)
        if not encoded:
            raise OSError("Evidence image encoding failed")
        shared_history.save_evidence(name, photo.tobytes())
    event = {
        "timestamp": time.time(),
        "kind": kind,
        "confidence": confidence,
        "evidence": name,
        "severity": severity(kind),
        "status": "open",
    }
    def insert(db):
        return db.execute(
            """INSERT INTO alerts (timestamp, kind, confidence, evidence, severity, status)
               VALUES (:timestamp, :kind, :confidence, :evidence, :severity, :status)""",
            event,
        ).lastrowid

    try:
        event["id"] = history_query(insert, write=True)
    except sqlite3.Error:
        if shared_history is None:
            (ROOT / name).unlink(missing_ok=True)
        raise
    return event


@app.get('/health')
def health():return {'status':'ok','model':Path(MODEL).name,'loaded':model is not None,'pose_loaded':pose_model is not None,'safety_model_loaded':safety_model is not None,'warnings':warnings,'torch':torch.__version__,'storage':storage}
@app.get('/incidents')
def incidents():
    return history_query(lambda db: [dict(r) for r in db.execute('SELECT * FROM incidents ORDER BY id DESC LIMIT 100')])
@app.get('/alerts')
def alerts():
    return history_query(lambda db: [dict(r) for r in db.execute('SELECT * FROM alerts ORDER BY id DESC LIMIT 200')])
@app.post("/alerts/{alert_id}/{action}")
def update_alert(alert_id: int, action: str, request: Request):
    if not origin_allowed(request):
        raise HTTPException(403, "Origin is not allowed")
    if action == "acknowledge":
        before, after, column = "open", "acknowledged", "acknowledged_at"
    elif action == "resolve":
        before, after, column = "acknowledged", "resolved", "resolved_at"
    else:
        raise HTTPException(400, "Invalid incident action")

    def transition(db):
        db.execute(
            f"UPDATE alerts SET status = ?, {column} = ? WHERE id = ? AND status = ?",
            (after, time.time(), alert_id, before),
        )
        row = db.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Incident not found")
        if row["status"] != after:
            raise HTTPException(409, f"Cannot {action} an incident with status {row['status']}")
        return dict(row)

    return history_query(transition, write=True)


@app.get('/evidence/{name}')
def get_evidence(name:str):
    if not re.fullmatch(r'[a-f0-9]{32}\.jpg', name):
        raise HTTPException(404)
    if shared_history is not None:
        photo = shared_history.read_evidence(name)
        if photo is None:
            raise HTTPException(404)
        return Response(photo, media_type='image/jpeg', headers={'Cache-Control': 'private, no-store'})
    if not (ROOT/name).is_file():
        raise HTTPException(404)
    return FileResponse(ROOT/name,media_type='image/jpeg')
async def serve(ws,advanced):
    if not origin_allowed(ws):
        await ws.close(code=1008)
        return
    await ws.accept();tracker=Tracker();rules=Rules();zone=None
    try:
        while True:
            msg=await ws.receive()
            if msg['type']=='websocket.disconnect':break
            try:
                if msg.get('text') is not None:
                    z=json.loads(msg['text']).get('zone')
                    if z is not None and (not isinstance(z,list) or len(z)!=4 or not all(isinstance(x,(int,float)) and 0<=x<=1 for x in z) or z[0]>=z[2] or z[1]>=z[3]):raise ValueError('Invalid zone')
                    zone=z;continue
                data=msg.get('bytes') or b''
                if len(data)>2_000_000:raise ValueError('Frame too large')
                await ws.send_json(await asyncio.to_thread(detect,data,tracker,rules,zone,advanced))
            except Exception as e:traceback.print_exc();await ws.send_json({'error':str(e)})
    except WebSocketDisconnect:pass
@app.websocket('/ws')
async def stream(ws:WebSocket):await serve(ws,False)
@app.websocket('/pro/ws')
async def pro_stream(ws:WebSocket):await serve(ws,True)
@app.get('/')
def dashboard():return FileResponse(Path(__file__).resolve().parent.parent/'index.html')
@app.get('/v3/report.csv')
def report_csv():
    out=io.StringIO();writer=csv.DictWriter(out,fieldnames=['id','timestamp','kind','confidence','evidence','status','severity','acknowledged_at','resolved_at']);writer.writeheader();writer.writerows(alerts());return StreamingResponse(iter([out.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=sentinel-alerts.csv'})
@app.get('/v3/summary')
def summary():
    rows=alerts();return {'recent_alerts':len(rows),'by_kind':dict(Counter(r['kind'] for r in rows)),'model_loaded':model is not None,'scope':'latest 200 alerts'}
