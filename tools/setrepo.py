import json, os, time, urllib.request, urllib.parse, sys
import jwt
sa = json.loads(os.environ['FIREBASE_SA']); now = int(time.time())
claim = {'iss': sa['client_email'], 'scope': 'https://www.googleapis.com/auth/datastore',
         'aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600}
body = urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
                               'assertion': jwt.encode(claim, sa['private_key'], algorithm='RS256')}).encode()
tok = json.load(urllib.request.urlopen(urllib.request.Request('https://oauth2.googleapis.com/token', data=body), timeout=30))['access_token']
H = {'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'}
NEW = os.environ['NEWREPO']; WRITE = os.environ.get('WRITE') == '1'
def call(url, data=None, method='GET'):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, data=data, headers=H, method=method), timeout=30))
for proj in ('filmko-main', 'filmko-alt'):
    B = 'https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents' % proj
    try: docs = call(B + '/config?pageSize=50').get('documents', [])
    except Exception as e: print(proj, 'list config failed', getattr(e, 'code', e)); continue
    for d in docs:
        name = d['name'].split('/')[-1]
        print(proj, 'doc config/%s fields:' % name, ' '.join(sorted((d.get('fields') or {}).keys()))[:400])
        for k, v in (d.get('fields') or {}).items():
            sv = v.get('stringValue')
            if isinstance(sv, str) and ('filmko-videos' in sv or 'filmko-pipeline' in sv or k.lower() in ('repo', 'ghrepo', 'github_repo')):
                print(proj, 'config/%s' % name, k, '=', sv if len(sv) < 120 else sv[:60] + '...')
                if WRITE and k == 'repo' and name == 'app':
                    pass
    if WRITE:
        U = B + '/config/app'
        cur = call(U); old = (cur.get('fields', {}).get('repo') or {}).get('stringValue')
        patch = {'fields': {'repo': {'stringValue': NEW}}}
        call(U + '?updateMask.fieldPaths=repo', json.dumps(patch).encode(), 'PATCH')
        back = call(U)['fields']['repo']['stringValue']
        print(proj, 'config/app.repo before =', old, '| after =', back)
