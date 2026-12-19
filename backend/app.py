import os,asyncio,time,sqlite3,threading,traceback,json,csv,io,re
from pathlib import Path
from collections import Counter,deque
from contextlib import closing,asynccontextmanager
import torch
from ultralytics import YOLO
import cv2
import numpy as np
from fastapi import FastAPI,WebSocket,WebSocketDisconnect,HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse,StreamingResponse
from pro import Rules,fall_candidate,evidence,notify,ROOT
DB=Path(os.getenv('SENTINEL_DB',str(Path(__file__).with_name('incidents.db'))))
MODEL=os.getenv('YOLO_MODEL','yolo11n.pt');DEVICE=os.getenv('YOLO_DEVICE','cpu')
lock=threading.Lock();model=None;pose_model=None;safety_model=None;warnings=[]
@asynccontextmanager
async def lifespan(app):
    global model,pose_model,safety_model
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
app.add_middleware(CORSMiddleware,allow_origins=ORIGINS,allow_methods=['GET'],allow_headers=['*'])
def connect():
    db=sqlite3.connect(DB,timeout=10);db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY,timestamp REAL,label TEXT,confidence REAL,track_id INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY,timestamp REAL,kind TEXT,confidence REAL,evidence TEXT)');db.commit();return db
class Tracker:
    def __init__(self):self.previous={};self.next_id=1;self.last={};self.history=deque(maxlen=100)
    def update(self,boxes):
        now=time.monotonic();used=set();current={}
        for b in boxes:
            x,y,X,Y=b['box'];center=((x+X)/2,(y+Y)/2)
            candidates=[((center[0]-p[1][0])**2+(center[1]-p[1][1])**2,i) for i,p in self.previous.items() if i not in used and p[0]==b['label'] and now-p[2]<3]
            dist,i=min(candidates,default=(float('inf'),0))
            if dist>=100**2:
                i=self.next_id;self.next_id+=1
                self.history.appendleft({'label':b['label'],'track_id':i,'timestamp':time.time()})
            used.add(i);current[i]=(b['label'],center,now);b['track_id']=i
            if now-self.last.get(b['label'],-1000)>30:
                with closing(connect()) as db:
                    db.execute('INSERT INTO incidents(timestamp,label,confidence,track_id) VALUES(?,?,?,?)',(time.time(),b['label'],b['confidence'],i));db.commit()
                self.last[b['label']]=now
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
        objects=tracker.update(objects)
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
    events=[]
    if advanced:
        for kind,o in rules.evaluate(objects,w,h,zone):
            try:
                name=evidence(frame);event={'kind':kind,'timestamp':time.time(),'confidence':o['confidence'],'evidence':name}
                with closing(connect()) as db:
                    db.execute('INSERT INTO alerts(timestamp,kind,confidence,evidence) VALUES(?,?,?,?)',(event['timestamp'],kind,event['confidence'],name));db.commit()
                events.append(event);notify(event)
            except Exception:traceback.print_exc()
    return {'width':w,'height':h,'detections':objects,'counts':dict(Counter(o['label'] for o in objects)),'alerts':events,'heatmap':rules.heat.tolist(),'zone':zone,'entries':rules.entries,'exits':rules.exits,'history':list(tracker.history),'warnings':warnings[-5:],'inference_ms':round((time.perf_counter()-start)*1000,1)}
@app.get('/health')
def health():return {'status':'ok','model':MODEL,'loaded':model is not None,'pose_loaded':pose_model is not None,'safety_model_loaded':safety_model is not None,'warnings':warnings,'torch':torch.__version__}
@app.get('/incidents')
def incidents():
    with closing(connect()) as db:return [dict(r) for r in db.execute('SELECT * FROM incidents ORDER BY id DESC LIMIT 100')]
@app.get('/alerts')
def alerts():
    with closing(connect()) as db:return [dict(r) for r in db.execute('SELECT * FROM alerts ORDER BY id DESC LIMIT 200')]
@app.get('/evidence/{name}')
def get_evidence(name:str):
    if not re.fullmatch(r'[a-f0-9]{32}\.jpg',name) or not (ROOT/name).is_file():raise HTTPException(404)
    return FileResponse(ROOT/name,media_type='image/jpeg')
async def serve(ws,advanced):
    if ws.headers.get('origin') not in [None,*ORIGINS]:await ws.close(code=1008);return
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
    out=io.StringIO();writer=csv.DictWriter(out,fieldnames=['id','timestamp','kind','confidence','evidence']);writer.writeheader();writer.writerows(alerts());return StreamingResponse(iter([out.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=sentinel-alerts.csv'})
@app.get('/v3/summary')
def summary():
    rows=alerts();return {'recent_alerts':len(rows),'by_kind':dict(Counter(r['kind'] for r in rows)),'model_loaded':model is not None,'scope':'latest 200 alerts'}
