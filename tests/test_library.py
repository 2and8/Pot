import os, tempfile, io, wave, subprocess, sys
os.environ['TON_DATA_DIR'] = tempfile.mkdtemp(prefix='ton-tests-')
from fastapi.testclient import TestClient
from backend.main import app

def wav():
    b=io.BytesIO()
    with wave.open(b,'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\x00\x00'*8000)
    return b.getvalue()

def register(c,email):
    r=c.post('/api/register',json={'name':'Артём','email':email,'password':'test-password-2026'})
    assert r.status_code==200,r.text

def test_complete_private_library():
    with TestClient(app) as a, TestClient(app) as b:
        assert a.get('/api/tracks').status_code==401
        register(a,'a@example.com'); register(b,'b@example.com')
        assert a.post('/api/tracks',files={'file':('fake.mp3',b'not audio')}).status_code==422
        assert a.post('/api/tracks',files={'file':('bad.txt',wav())}).status_code==422
        r=a.post('/api/tracks',files={'file':('Запись.wav',wav(),'audio/wav')})
        assert r.status_code==201,r.text
        t=r.json(); tid=t['id']; assert t['duration']==1
        assert a.patch('/api/tracks/'+tid,json={'title':'Мой трек','artist':'Артём','favorite':True}).status_code==200
        assert b.get('/api/tracks').json()==[]
        for suffix in ['/audio','/download']:
            assert b.get('/api/tracks/'+tid+suffix).status_code==404
        assert b.patch('/api/tracks/'+tid,json={'title':'Чужое'}).status_code==404
        assert b.delete('/api/tracks/'+tid).status_code==404
        audio=a.get('/api/tracks/'+tid+'/audio',headers={'Range':'bytes=0-99'})
        assert audio.status_code==206 and len(audio.content)==100
        assert a.get('/api/tracks/'+tid+'/download').content==wav()
        p=a.post('/api/playlists',json={'name':'Вечер'}).json()
        assert a.patch('/api/playlists/'+p['id'],json={'track_ids':[tid]}).status_code==200
        bp=b.post('/api/playlists',json={'name':'Чужое'}).json()
        assert b.patch('/api/playlists/'+bp['id'],json={'track_ids':[tid]}).status_code==404
        assert a.post('/api/logout').status_code==200
        assert a.get('/api/tracks').status_code==401
        assert a.post('/api/login',json={'email':'a@example.com','password':'test-password-2026'}).status_code==200
        assert a.get('/api/tracks').json()[0]['title']=='Мой трек'
        code="from backend.store import db; c=db(); x=c.__enter__(); assert x.execute('SELECT COUNT(*) FROM tracks').fetchone()[0]==1"
        subprocess.run([sys.executable,'-c',code],check=True,env=os.environ.copy())
        assert a.get('/api/playlists').json()[0]['track_ids']==[tid]
        assert a.patch('/api/me',json={'name':'Новое имя'}).json()['name']=='Новое имя'
        assert a.delete('/api/tracks/'+tid).status_code==200
        assert a.get('/api/playlists').json()[0]['track_ids']==[]
        assert a.delete('/api/playlists/'+p['id']).status_code==200

def test_security_and_assets():
    with TestClient(app) as c:
        assert c.get('/').status_code==200
        assert 'const $' in c.get('/static/app.js').text
        assert c.post('/api/register',headers={'Origin':'https://evil.example'},json={}).status_code==403
        assert c.get('/data/library.db').status_code==404
        assert c.post('/api/register',json={'name':'','email':'bad','password':'short'}).status_code==422
