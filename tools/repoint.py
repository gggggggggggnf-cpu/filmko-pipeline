import json, os, time, urllib.request, urllib.parse, base64
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
sa = json.loads(os.environ['FIREBASE_SA']); now = int(time.time())
claim = {'iss': sa['client_email'], 'scope': 'https://www.googleapis.com/auth/datastore','aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600}
body = urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion': jwt.encode(claim, sa['private_key'], algorithm='RS256')}).encode()
tok = json.load(urllib.request.urlopen(urllib.request.Request('https://oauth2.googleapis.com/token', data=body), timeout=30))['access_token']
H = {'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'}
KEY = base64.b64decode(os.environ['SEAL_KEY']); NEW = os.environ['NEWREPO']; NT = os.environ['NEWTOKEN']
def call(u, data=None, method='GET'): return json.load(urllib.request.urlopen(urllib.request.Request(u, data=data, headers=H, method=method), timeout=30))
def b64(b): return base64.urlsafe_b64encode(b).decode().rstrip('=')
def unseal(s, path):
    raw = base64.urlsafe_b64decode(s[4:] + '=' * (-len(s[4:]) % 4)); iv, ct = raw[:12], raw[12:]
    for aad in (path, path.split('/')[-1]):
        try: return json.loads(AESGCM(KEY).decrypt(iv, ct, aad.encode())), aad
        except Exception: pass
    raise SystemExit('cannot unseal ' + path)
def seal(obj, aad):
    iv = os.urandom(12); return '1.1.' + b64(iv + AESGCM(KEY).encrypt(iv, json.dumps(obj).encode(), aad.encode()))
def istoken(v): return isinstance(v, str) and (v.startswith('ghp_') or v.startswith('github_pat_') or v.startswith('gho_'))
# real access check for the new token against the new repo
r = urllib.request.Request('https://api.github.com/repos/' + NEW, headers={'Authorization': 'Bearer ' + NT, 'Accept': 'application/vnd.github+json'})
rr = json.load(urllib.request.urlopen(r, timeout=30)); print('new token reads', NEW, 'visibility', rr.get('visibility'), 'push', (rr.get('permissions') or {}).get('push'))
r = urllib.request.Request('https://api.github.com/repos/%s/actions/workflows/fetch.yml' % NEW, headers={'Authorization': 'Bearer ' + NT})
print('new token sees fetch.yml:', json.load(urllib.request.urlopen(r, timeout=30)).get('state'))
PLAN = {'vidlink': ('repo', True), 'enc': ('wfRepo', False)}
for proj in ('filmko-main', 'filmko-alt'):
    B = 'https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents/secrets/' % proj
    for name, (rf, swap) in PLAN.items():
        path = 'secrets/' + name; U = B + name
        try: doc = call(U)
        except Exception as e: print(proj, name, 'missing', getattr(e, 'code', e)); continue
        s = doc['fields']['_c']['stringValue']; pt, aad = unseal(s, path)
        old = pt.get(rf)
        if old == NEW and (not swap or pt.get('key') == NT): print(proj, name, 'already new'); continue
        if 'previous_' + rf not in pt: pt['previous_' + rf] = old
        if swap and istoken(pt.get('key')) and 'previous_key' not in pt: pt['previous_key'] = pt['key']
        pt[rf] = NEW
        keyswap = 'no'
        if swap:
            if istoken(pt.get('key')) or pt.get('previous_key'): pt['key'] = NT; keyswap = 'yes'
        patch = {'fields': {'_c': {'stringValue': seal(pt, aad)}}}
        call(U + '?updateMask.fieldPaths=_c', json.dumps(patch).encode(), 'PATCH')
        back, _ = unseal(call(U)['fields']['_c']['stringValue'], path)
        ok = back.get(rf) == NEW and back.get('previous_' + rf) == old and (not swap or keyswap == 'no' or back.get('key') == NT)
        print(proj, name, rf, 'old =', old, '| new =', back.get(rf), '| previous kept =', back.get('previous_' + rf) == old, '| key swapped =', keyswap, '| readback', 'PASS' if ok else 'FAIL', '| other fields kept =', sorted(k for k in back if k not in (rf, 'key', 'previous_' + rf, 'previous_key')))
