import uuid
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from mutagen.mp3 import MP3
from mutagen.wave import WAVE
from .store import db, AUDIO, ROOT
from .auth import router, user

app = FastAPI(title='Тон — личная музыкальная библиотека')
app.include_router(router)

@app.middleware('http')
async def security(request: Request, call_next):
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
            return JSONResponse({'detail':'Недопустимый источник запроса'},403)
        if int(request.headers.get('content-length','0')) > 101*1024*1024:
            return JSONResponse({'detail':'Максимальный размер файла — 100 МБ'},413)
    response = await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; object-src 'none'; frame-ancestors 'none'"
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control']='no-store'
    return response

def owned(c, table, item, uid):
    row = c.execute(f'SELECT * FROM {table} WHERE id=? AND user_id=?',(item,uid)).fetchone()
    if not row:
        raise HTTPException(404,'Не найдено')
    return dict(row)

@app.get('/api/tracks')
def tracks(u=Depends(user)):
    with db() as c:
        return [dict(r) for r in c.execute('SELECT * FROM tracks WHERE user_id=? ORDER BY created_at DESC,id',(u['id'],))]

@app.post('/api/tracks',status_code=201)
def upload(file: UploadFile, u=Depends(user)):
    ext = Path(file.filename or '').suffix.lower()
    if ext not in ('.mp3','.wav'):
        raise HTTPException(422,'Можно загрузить только MP3 или WAV')
    tid = uuid.uuid4().hex
    path = AUDIO / (tid+ext)
    size = 0
    try:
        with path.open('wb') as target:
            while chunk := file.file.read(1024*1024):
                size += len(chunk)
                if size > 100*1024*1024:
                    raise HTTPException(413,'Максимальный размер файла — 100 МБ')
                target.write(chunk)
        try:
            audio = MP3(path) if ext=='.mp3' else WAVE(path)
            duration = audio.info.length
            if duration <= 0:
                raise ValueError()
        except Exception:
            raise HTTPException(422,'Не удалось прочитать аудио. Проверьте, что файл не повреждён')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            used = c.execute('SELECT COALESCE(SUM(size),0) FROM tracks WHERE user_id=?',(u['id'],)).fetchone()[0]
            if used+size > 2*1024**3:
                raise HTTPException(413,'Хранилище заполнено: доступно 2 ГБ на аккаунт')
            c.execute('INSERT INTO tracks(id,user_id,title,artist,format,duration,size) VALUES(?,?,?,?,?,?,?)',(tid,u['id'],Path(file.filename).stem[:120],'',ext[1:],duration,size))
            return owned(c,'tracks',tid,u['id'])
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        file.file.close()

class TrackEdit(BaseModel):
    title: str | None = Field(default=None,min_length=1,max_length=120)
    artist: str | None = Field(default=None,max_length=120)
    favorite: bool | None = None

@app.patch('/api/tracks/{tid}')
def edit_track(tid:str, body:TrackEdit,u=Depends(user)):
    with db() as c:
        owned(c,'tracks',tid,u['id'])
        for key,value in body.model_dump(exclude_none=True).items():
            if key=='title' and not value.strip():
                raise HTTPException(422,'Введите название трека')
            c.execute(f'UPDATE tracks SET {key}=? WHERE id=?',(value,tid))
        return owned(c,'tracks',tid,u['id'])

@app.delete('/api/tracks/{tid}')
def delete_track(tid:str,u=Depends(user)):
    with db() as c:
        track=owned(c,'tracks',tid,u['id'])
        c.execute('DELETE FROM tracks WHERE id=?',(tid,))
    (AUDIO / (tid+'.'+track['format'])).unlink(missing_ok=True)
    return {'ok':True}

@app.get('/api/tracks/{tid}/audio')
@app.get('/api/tracks/{tid}/download')
def stream(tid:str,request:Request,u=Depends(user)):
    with db() as c:
        track=owned(c,'tracks',tid,u['id'])
    path=AUDIO / (tid+'.'+track['format'])
    if not path.exists():
        raise HTTPException(404,'Аудиофайл отсутствует в хранилище')
    return FileResponse(path,media_type='audio/mpeg' if track['format']=='mp3' else 'audio/wav',filename=track['title']+'.'+track['format'] if request.url.path.endswith('/download') else None)

class Playlist(BaseModel):
    name:str=Field(min_length=1,max_length=80)
class PlaylistEdit(BaseModel):
    name:str | None=Field(default=None,min_length=1,max_length=80)
    track_ids:list[str] | None=Field(default=None,max_length=5000)

@app.get('/api/playlists')
def playlists(u=Depends(user)):
    with db() as c:
        result=[]
        for row in c.execute('SELECT * FROM playlists WHERE user_id=? ORDER BY rowid',(u['id'],)):
            result.append({**dict(row),'track_ids':[r[0] for r in c.execute('SELECT track_id FROM playlist_tracks WHERE playlist_id=?',(row['id'],))]})
        return result

@app.post('/api/playlists',status_code=201)
def create_playlist(body:Playlist,u=Depends(user)):
    if not body.name.strip():
        raise HTTPException(422,'Введите название')
    pid=uuid.uuid4().hex
    with db() as c:
        c.execute('INSERT INTO playlists VALUES(?,?,?)',(pid,u['id'],body.name.strip()))
    return {'id':pid,'name':body.name.strip(),'track_ids':[]}

@app.patch('/api/playlists/{pid}')
def update_playlist(pid:str,body:PlaylistEdit,u=Depends(user)):
    with db() as c:
        owned(c,'playlists',pid,u['id'])
        if body.name is not None:
            if not body.name.strip():
                raise HTTPException(422,'Введите название')
            c.execute('UPDATE playlists SET name=? WHERE id=?',(body.name.strip(),pid))
        if body.track_ids is not None:
            for tid in body.track_ids:
                owned(c,'tracks',tid,u['id'])
            c.execute('DELETE FROM playlist_tracks WHERE playlist_id=?',(pid,))
            c.executemany('INSERT INTO playlist_tracks VALUES(?,?)',[(pid,tid) for tid in dict.fromkeys(body.track_ids)])
    return {'ok':True}

@app.delete('/api/playlists/{pid}')
def delete_playlist(pid:str,u=Depends(user)):
    with db() as c:
        owned(c,'playlists',pid,u['id'])
        c.execute('DELETE FROM playlists WHERE id=?',(pid,))
    return {'ok':True}

app.mount('/static',StaticFiles(directory=ROOT/'static'),name='assets')
app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='site')
