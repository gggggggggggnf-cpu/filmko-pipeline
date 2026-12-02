import json, os, time, urllib.request, urllib.parse
import jwt
sa = json.loads(os.environ['FIREBASE_SA']); now = int(time.time())
claim = {'iss': sa['client_email'], 'scope': 'https://www.googleapis.com/auth/datastore','aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600}
body = urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion': jwt.encode(claim, sa['private_key'], algorithm='RS256')}).encode()
tok = json.load(urllib.request.urlopen(urllib.request.Request('https://oauth2.googleapis.com/token', data=body), timeout=30))['access_token']
U = 'https://firestore.googleapis.com/v1/projects/filmko-main/databases/(default)/documents/titles/tstfan1?updateMask.fieldPaths=name&updateMask.fieldPaths=test'
d = {'fields': {'name': {'stringValue': 'tstfan1 pipeline test'}, 'test': {'booleanValue': True}}}
r = urllib.request.urlopen(urllib.request.Request(U, data=json.dumps(d).encode(), headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'}, method='PATCH'), timeout=30)
print('title doc tstfan1 written:', r.status)
