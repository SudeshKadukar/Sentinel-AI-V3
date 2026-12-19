from fastapi.testclient import TestClient
import app

def test_dashboard():
    r=TestClient(app.app).get('/')
    assert r.status_code==200 and 'SENTINEL / V3' in r.text

def test_summary_and_csv(tmp_path,monkeypatch):
    monkeypatch.setattr(app,'DB',tmp_path/'test.db')
    c=TestClient(app.app)
    assert c.get('/v3/summary').json()['recent_alerts']==0
    assert 'timestamp,kind,confidence' in c.get('/v3/report.csv').text
    with app.connect() as db: db.execute("INSERT INTO alerts(timestamp,kind,confidence,evidence) VALUES(1,'zone_entry',.9,'test.jpg')")
    assert c.get('/v3/summary').json()['by_kind']=={'zone_entry':1}
    assert 'zone_entry' in c.get('/v3/report.csv').text
