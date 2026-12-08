import urllib.request
base = 'http://127.0.0.1:8001'
with urllib.request.urlopen(base + '/static/favicon.svg') as r:
    print('favicon.svg:', r.status, r.headers.get('content-type'))
with urllib.request.urlopen(base + '/') as r:
    html = r.read().decode('utf-8')
    print('index.html:', r.status, '| ссылка на иконку:', 'favicon.svg' in html)
