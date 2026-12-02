import json, os, time, urllib.request, urllib.parse, base64
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
sa = json.loads(os.environ['FIREBASE_SA']); now = int(time.time())
claim = {'iss': sa['client_email'], 'scope': 'https://www.googleapis.com/auth/datastore','aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600}
body = urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion': jwt.encode(claim, sa['private_key'], algorithm='RS256')}).encode()
tok = json.load(urllib.request.urlopen(urllib.request.Request('https://oauth2.googleapis.com/token', data=body), timeout=30))['access_token']
H = {'Authorization': 'Bearer ' + tok}
def call(u): return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30))
KEY = base64.b64decode(os.environ['SEAL_KEY'])
def unseal(doc, path):
    s = ((doc.get('fields') or {}).get('_c') or {}).get('stringValue') or ''
    if not s.startswith('1.1.'): return None
    raw = base64.urlsafe_b64decode(s[4:] + '=' * (-len(s[4:]) % 4)); iv, ct = raw[:12], raw[12:]
    for aad in (path, path.split('/')[-1]):
        try: return json.loads(AESGCM(KEY).decrypt(iv, ct, aad.encode()))
        except Exception: pass
B = 'https://firestore.googleapis.com/v1/projects/filmko-main/databases/(default)/documents'
def walk(o, pre=''):
    if isinstance(o, dict):
        for k, v in o.items(): yield from walk(v, pre + '.' + k)
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from walk(v, pre + '[%d]' % i)
    else: yield pre, o
for coll in ('config', 'hub', 'secrets', 'pqueue'):
    try: docs = call(B + '/' + coll + '?pageSize=100').get('documents', [])
    except Exception as e: print(coll, 'list failed', getattr(e, 'code', e)); continue
    for d in docs:
        path = coll + '/' + d['name'].split('/')[-1]
        pt = unseal(d, path)
        src = pt if pt is not None else {k: list(v.values())[0] for k, v in (d.get('fields') or {}).items()}
        for k, v in walk(src):
            if isinstance(v, str) and ('filmko-videos' in v or 'filmko-pipeline' in v or k.lower().endswith('.repo') or k.lower() == '.repo'):
                print(path, 'sealed' if pt is not None else 'plain', k, '=', v[:100])
        if pt is not None: print(path, 'sealed keys:', ' '.join(list(pt.keys())[:20]) if isinstance(pt, dict) else type(pt).__name__)
