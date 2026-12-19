import numpy as np
from pro import Rules,inside,fall_candidate,evidence

def test_zone():
 assert inside([30,20,50,70],100,100,[.2,.2,.8,.8])
 assert not inside([0,0,10,10],100,100,[.2,.2,.8,.8])
def test_rules():
 r=Rules();o={'label':'person','box':[30,20,50,70],'track_id':1,'confidence':.9}
 for _ in range(2):assert not r.evaluate([o],100,100,[.2,.2,.8,.8])
 assert r.evaluate([o],100,100,[.2,.2,.8,.8])[0][0]=='zone_entry'
 assert not r.evaluate([o],100,100,[.2,.2,.8,.8]);assert r.heat.sum()==4
def test_pose():
 p=np.zeros((17,3));p[:,2]=.9;p[[11,12],0]=50
 assert fall_candidate(p);p[[11,12],1]=100;assert not fall_candidate(p)
def test_evidence(tmp_path,monkeypatch):
 import pro
 monkeypatch.setattr(pro,'ROOT',tmp_path);name=evidence(np.zeros((32,32,3),dtype=np.uint8));assert (tmp_path/name).is_file()
