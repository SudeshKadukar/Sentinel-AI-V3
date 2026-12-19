import app
import pytest
@pytest.fixture(autouse=True)
def db(tmp_path,monkeypatch): monkeypatch.setattr(app,'DB',tmp_path/'test.db')
def test_record():
    app.record('person',.9,1)
    assert app.incidents()[0]['label']=='person'
def test_tracking():
    t=app.Tracker(); b={'label':'person','confidence':.9,'box':[0,0,40,40]}
    a=t.update([dict(b)])[0]; c=t.update([dict(b,box=[2,2,42,42])])[0]
    assert a['track_id']==c['track_id']; assert len(app.incidents())==1
def test_invalid_frame():
    with pytest.raises((ValueError,app.cv2.error)): app.detect(b'bad',app.Tracker())
def test_health(): assert app.health()['status']=='ok'
