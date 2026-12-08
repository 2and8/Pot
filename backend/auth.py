import hashlib, secrets, time, re, os
from fastapi import APIRouter, Request, Response, HTTPException, Depends
from pydantic import BaseModel, Field
from .store import db

router = APIRouter(prefix='/api')
attempts = {}
class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=10, max_length=128)
class Registration(Credentials):
    name: str = Field(min_length=1, max_length=60)
class Profile(BaseModel):
    name: str = Field(min_length=1, max_length=60)

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()

def user(request: Request):
    token = request.cookies.get('ton_session', '')
    with db() as c:
        row = c.execute('SELECT u.id,u.name,u.email FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?', (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    if not row:
        raise HTTPException(401, 'Войдите в аккаунт')
    return dict(row)

def session(response, uid):
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
        c.execute('INSERT INTO sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), uid, time.time()+2592000))
    response.set_cookie('ton_session', token, httponly=True, samesite='strict', secure=os.getenv('TON_HTTPS')=='1', max_age=2592000)

def throttle(request):
    key = request.client.host
    now = time.time()
    attempts[key] = [t for t in attempts.get(key, []) if t > now-300]
    if len(attempts[key]) >= 20:
        raise HTTPException(429, 'Слишком много попыток. Подождите 5 минут')
    attempts[key].append(now)

@router.post('/register')
def register(body: Registration, request: Request, response: Response):
    throttle(request)
    email = body.email.strip().lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or not body.name.strip():
        raise HTTPException(422, 'Проверьте имя и адрес почты')
    with db() as c:
        if c.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone():
            raise HTTPException(409, 'Этот адрес уже зарегистрирован')
        uid = c.execute('INSERT INTO users(name,email,password) VALUES(?,?,?)', (body.name.strip(), email, password_hash(body.password))).lastrowid
    session(response, uid)
    return {'id':uid, 'name':body.name.strip(), 'email':email}

@router.post('/login')
def login(body: Credentials, request: Request, response: Response):
    throttle(request)
    with db() as c:
        row = c.execute('SELECT * FROM users WHERE email=?', (body.email.strip().lower(),)).fetchone()
    stored = row['password'] if row else password_hash('dummy-password')
    if not secrets.compare_digest(password_hash(body.password, stored.split(':')[0]), stored) or not row:
        raise HTTPException(401, 'Неверная почта или пароль')
    session(response, row['id'])
    return {k:row[k] for k in ('id','name','email')}

@router.get('/me')
def me(u=Depends(user)):
    return u

@router.patch('/me')
def profile(body: Profile, u=Depends(user)):
    if not body.name.strip():
        raise HTTPException(422, 'Введите имя')
    with db() as c:
        c.execute('UPDATE users SET name=? WHERE id=?', (body.name.strip(),u['id']))
    return {**u,'name':body.name.strip()}

@router.post('/logout')
def logout(request: Request, response: Response):
    with db() as c:
        c.execute('DELETE FROM sessions WHERE token=?', (hashlib.sha256(request.cookies.get('ton_session','').encode()).hexdigest(),))
    response.delete_cookie('ton_session')
    return {'ok':True}
