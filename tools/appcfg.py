import json
import re, os, sys, time, urllib.request, urllib.parse, urllib.error
import jwt

SA = json.loads(os.environ['FIREBASE_SA'])
now = int(time.time())
claim = {'iss': SA['client_email'], 'scope': 'https://www.googleapis.com/auth/datastore',
         'aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 3600}
body = urllib.parse.urlencode({
    'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
    'assertion': jwt.encode(claim, SA['private_key'], algorithm='RS256'),
}).encode()
T = json.load(urllib.request.urlopen(urllib.request.Request('https://oauth2.googleapis.com/token', data=body), timeout=30))['access_token']
H = {'Authorization': 'Bearer ' + T, 'Content-Type': 'application/json'}
B = 'https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents'
MAIN, ALT = 'filmko-main', 'filmko-alt'
MODE = sys.argv[1] if len(sys.argv) > 1 else 'read'
KEYS = ['latestCode', 'latestName', 'minCode', 'apkSize', 'apkSha256', 'certSha256',
        'apkUrl', 'apkUrl2', 'apkUrls', 'important', 'notesAr']


def s(v):
    return {'stringValue': str(v)}


def i(v):
    return {'integerValue': str(int(v))}


def b(v):
    return {'booleanValue': bool(v)}


def fget(fields, key):
    """read any field, not only the config/app keys flat() keeps."""
    v = (fields or {}).get(key)
    if not v:
        return None
    for t in ('stringValue', 'integerValue', 'booleanValue', 'timestampValue'):
        if t in v:
            return v[t]
    return None


def call(method, u, data=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, data=json.dumps(data).encode() if data is not None else None,
                                                          headers=H, method=method), timeout=60)
        raw = r.read()
        return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, {}


def list_docs(p, coll):
    out, page = [], None
    while True:
        u = (B % p) + '/' + coll + '?pageSize=100' + ('&pageToken=' + urllib.parse.quote(page) if page else '')
        s, j = call('GET', u)
        if s != 200:
            break
        out.extend([d['name'].rsplit('/', 1)[-1] for d in (j.get('documents') or [])])
        page = j.get('nextPageToken')
        if not page:
            break
    return out


def get(p, path='config/app'):
    s, j = call('GET', (B % p) + '/' + path)
    return (j.get('fields') or {}) if s == 200 else None


def flat(fields):
    out = {}
    for k, v in (fields or {}).items():
        if k not in KEYS:
            continue
        if 'arrayValue' in v:
            out[k] = [x.get('stringValue') or x.get('integerValue') or '?' for x in v['arrayValue'].get('values', [])]
        else:
            out[k] = list(v.values())[0] if v else None
    return out


def get_at(p, path):
    s, r = call('GET', (B % p) + '/' + path)
    return r if s == 200 and isinstance(r, dict) and r.get('fields') is not None else None


def create_at(p, path, fields):
    parent, _, doc = path.rpartition('/')
    s, _ = call('POST', (B % p) + '/' + parent + '?documentId=' + doc, {'fields': fields})
    return s == 200


def patch(p, fields, path):  # path is required on purpose: a default here once wrote link fields into config/app
    mask = '&'.join('updateMask.fieldPaths=' + k for k in fields)
    s, _ = call('PATCH', (B % p) + '/' + path + '?' + mask, {'fields': fields})
    return s == 200


def unset(p, key, path='config/app'):
    s, _ = call('PATCH', (B % p) + '/' + path + '?updateMask.fieldPaths=' + urllib.parse.quote(key), {})
    return s == 200


if MODE == 'read':
    for p in (MAIN, ALT):
        d = get(p)
        print(p, 'MISSING' if d is None else json.dumps(flat(d), ensure_ascii=False))
    raise SystemExit(0)

if MODE == 'set':
    url = os.environ.get('APKURL') or 'https://filmko-cron.maser0000000.workers.dev/app.apk'
    size = (os.environ.get('APKSIZE') or '').strip()
    sha = (os.environ.get('APKSHA') or '').strip()
    url2 = os.environ.get('APKURL2') or 'https://huggingface.co/datasets/maser0000000/filmko-storage/resolve/main/filmko.apk'
    name = (os.environ.get('APKNAME') or '2.8.21').strip()
    latest = (os.environ.get('LATEST') or '105').strip()
    mini = (os.environ.get('MINC') or '').strip()
    want = {'latestCode': {'integerValue': latest},
            'apkUrl': {'stringValue': url}, 'apkUrl2': {'stringValue': url2},
            'latestName': {'stringValue': name},
            'notesAr': {'stringValue': 'نسخة جديدة %s: تحسينات في الأداء والاستقرار' % name}}
    if mini:
        want['minCode'] = {'integerValue': mini}
    if size:
        want['apkSize'] = {'integerValue': size}
    if sha:
        want['apkSha256'] = {'stringValue': sha}
    bad = []
    for p in (MAIN, ALT):
        before = get(p)
        if before is None:
            print(p, 'config/app MISSING - nothing written')
            bad.append(p + ':missing')
            continue
        print(p, 'BEFORE', json.dumps(flat(before), ensure_ascii=False))
        ok = patch(p, want, 'config/app')
        after = get(p) or {}
        fa = flat(after)
        print(p, 'WRITE', ok, 'AFTER', json.dumps(fa, ensure_ascii=False))
        checks = {'latestCode': latest, 'apkUrl': url, 'apkUrl2': url2, 'latestName': name}
        if mini:
            checks['minCode'] = mini
        if size:
            checks['apkSize'] = size
        if sha:
            checks['apkSha256'] = sha
        for k, v in checks.items():
            if str(fa.get(k)) != v:
                bad.append(f'{p}.{k}={fa.get(k)} want {v}')
        lost = [k for k in flat(before) if k not in fa]
        if lost:
            bad.append(p + ' lost ' + ','.join(lost))
    print('APPCFG: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'url':
    url = (os.environ.get('APKURL') or '').strip()
    url2 = (os.environ.get('APKURL2') or '').strip()
    want = {}
    if url:
        want['apkUrl'] = {'stringValue': url}
    if url2:
        want['apkUrl2'] = {'stringValue': url2}
    if not want:
        print('url: nothing to write')
        raise SystemExit(1)
    bad = []
    for p in (MAIN, ALT):
        before = flat(get(p) or {})
        print(p, 'BEFORE apkUrl', before.get('apkUrl'), '| apkUrl2', before.get('apkUrl2'))
        ok = patch(p, want, 'config/app')
        after = flat(get(p) or {})
        print(p, 'WRITE', ok, 'AFTER apkUrl', after.get('apkUrl'), '| apkUrl2', after.get('apkUrl2'))
        for k, v in want.items():
            if str(after.get(k)) != v['stringValue']:
                bad.append(f'{p}.{k}={after.get(k)}')
    print('APPCFG URL: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'urls':
    raw = (os.environ.get('APKURLS') or '').strip()
    urls = [u.strip() for u in raw.split(',') if u.strip()]
    if not urls:
        print('urls: nothing to write')
        raise SystemExit(1)
    want = {'apkUrls': {'arrayValue': {'values': [{'stringValue': u} for u in urls]}}}
    bad = []
    for p in (MAIN, ALT):
        before = flat(get(p) or {})
        print(p, 'BEFORE apkUrls', before.get('apkUrls'))
        ok = patch(p, want, 'config/app')
        after = flat(get(p) or {})
        print(p, 'WRITE', ok, 'AFTER apkUrls', after.get('apkUrls'), '| apkUrl', after.get('apkUrl'))
        if after.get('apkUrls') != urls:
            bad.append(p)
        if 'github.com' in str(after.get('apkUrl')) + str(after.get('apkUrl2')) + str(after.get('apkUrls')):
            bad.append(p + ':github-left')
    print('APPCFG URLS: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'credset':
    did = (os.environ.get('CREDID') or '').strip()
    prov = (os.environ.get('CREDPROV') or '').strip().lower()
    name = (os.environ.get('CREDNAME') or prov).strip()
    sealed = (os.environ.get('CREDSEALED') or '').strip()
    db = (os.environ.get('CREDDB') or 'main').strip().lower()
    if not did or not prov or not sealed.startswith('1.1.'):
        print('credset: need CREDID, CREDPROV and a sealed _c')
        raise SystemExit(1)
    fields = {'provider': {'stringValue': prov}, 'name': {'stringValue': name},
              'at': {'integerValue': str(int(time.time() * 1000))},
              '_c': {'stringValue': sealed}}
    targets = [MAIN, ALT] if db == 'both' else ([ALT] if db == 'alt' else [MAIN])
    for p in targets:
        code, err = call('PATCH', (B % p) + '/provider_creds/' + urllib.parse.quote(did), {'fields': fields})
        if code != 200:
            print(p, 'credset error', code, json.dumps(err)[:400])
        back = get(p, 'provider_creds/' + did) or {}
        ok = (code == 200 and (back.get('provider') or {}).get('stringValue') == prov
              and (back.get('_c') or {}).get('stringValue', '').startswith('1.1.'))
        print(p, 'credset', 'OK' if ok else 'FAILED', 'code', code, 'provider', (back.get('provider') or {}).get('stringValue'),
              'name', (back.get('name') or {}).get('stringValue'),
              'sealed chars', len((back.get('_c') or {}).get('stringValue', '')))
        if not ok:
            raise SystemExit(1)
    print('CREDSET: PASS')
    raise SystemExit(0)

if MODE == 'codes':
    latest = (os.environ.get('LATEST') or '').strip()
    mini = (os.environ.get('MINC') or '').strip()
    if not latest or not mini:
        print('codes: need LATEST and MINC')
        raise SystemExit(1)
    want = {'latestCode': {'integerValue': latest}, 'minCode': {'integerValue': mini}}
    bad = []
    for p in (MAIN, ALT):
        before = flat(get(p) or {})
        ok = patch(p, want, 'config/app')
        after = flat(get(p) or {})
        print(p, 'WRITE', ok, 'latestCode', before.get('latestCode'), '->', after.get('latestCode'),
              '| minCode', before.get('minCode'), '->', after.get('minCode'),
              '| apkUrl', after.get('apkUrl'), '| latestName', after.get('latestName'))
        if str(after.get('latestCode')) != latest or str(after.get('minCode')) != mini:
            bad.append(p)
        if after.get('apkUrl') != before.get('apkUrl') or str(after.get('apkSha256')) != str(before.get('apkSha256')):
            bad.append(p + ':other-field-changed')
    print('APPCFG CODES: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'provstate':
    key = (os.environ.get('PSKEY') or '').strip()
    val = (os.environ.get('PSVAL') or '').strip().lower()
    if not key or val not in ('true', 'false'):
        print('provstate: need PSKEY and PSVAL true|false')
        raise SystemExit(1)
    p = MAIN
    ok = patch(p, {key: {'booleanValue': val == 'true'}}, 'hub/provider_state')
    got = (get(p, 'hub/provider_state') or {}).get(key, {}).get('booleanValue')
    print(p, 'WRITE', ok, key, '=', got)
    if got != (val == 'true'):
        print('PROVSTATE: FAIL')
        raise SystemExit(1)
    print('PROVSTATE: PASS')
    raise SystemExit(0)

if MODE == 'creddel':
    ids = [x.strip() for x in (os.environ.get('CREDID') or '').split(',') if x.strip()]
    if not ids:
        print('creddel: need CREDID')
        raise SystemExit(1)
    for p in (MAIN, ALT):
        for did in ids:
            code, _ = call('DELETE', (B % p) + '/provider_creds/' + urllib.parse.quote(did))
            print(p, 'delete', did, code)
    for p in (MAIN, ALT):
        left = list_docs(p, 'provider_creds')
        print(p, 'provider_creds left:', left or 'none')
    print('CREDDEL: done')
    raise SystemExit(0)

if MODE == 'unset':
    key = (os.environ.get('UNSETKEY') or '').strip()
    keys = [k.strip() for k in key.split(',') if k.strip()]
    path = (os.environ.get('UNSETPATH') or 'config/app').strip()
    if not key:
        print('unset: need UNSETKEY')
        raise SystemExit(1)
    for p in (MAIN, ALT):
        before = get(p, path) or {}
        ok = True
        for k in keys:
            ok = unset(p, k, path) and ok
        after = get(p, path) or {}
        print(p, 'unset', ','.join(keys), 'from', path, 'OK' if ok else 'FAILED',
              '| before', [k for k in keys if k in before], '| after', [k for k in keys if k in after])
    print('UNSET: done')
    raise SystemExit(0)

if MODE == 'dump':
    path = (os.environ.get('DUMPPATH') or 'titles').strip()
    limit = int(os.environ.get('DUMPN') or 3)
    for p in (MAIN,):
        if path == 'titles':
            ids = list_docs(p, 'titles')
            print(p, 'titles', len(ids))
            for did in ids[:limit]:
                f = get(p, 'titles/' + did) or {}
                show = {k: (list(v.values())[0] if v else None) for k, v in f.items() if k in
                        ('name', 'nameAr', 'year', 'kind', 'type', 'section', 'published', 'qn', 'poster', 'tmdbId', 'createdAt')}
                print(' T', did, json.dumps(show, ensure_ascii=False)[:300], '| fields', len(f))
            if ids:
                did = ids[0]
                f = get(p, 'titles/' + did) or {}
                print('FULL', did, sorted(f))
                eps = list_docs(p, 'titles/' + did + '/episodes')
                print('EPISODES', did, len(eps), eps[:5])
                if eps:
                    ef = get(p, 'titles/' + did + '/episodes/' + eps[0]) or {}
                    print('EP', eps[0], json.dumps({k: list(v.values())[0] for k, v in ef.items()}, ensure_ascii=False)[:600])
                vm = list_docs(p, 'vmirrors')
                print('vmirrors count', len(vm), vm[:5])
                if vm:
                    vf = get(p, 'vmirrors/' + vm[0]) or {}
                    print('VM', vm[0], json.dumps({k: (v.get('arrayValue', {}).get('values', []) and
                          [x.get('stringValue', '')[:60] for x in v['arrayValue']['values']][:2]) for k, v in vf.items()}, ensure_ascii=False)[:600])
        elif "/" not in path:
            ids = list_docs(p, path)
            print(p, path, len(ids), "documents")
            for did in ids[:limit]:
                d = get(p, path + "/" + did) or {}
                flatd = {}
                for k, v in d.items():
                    if "arrayValue" in v:
                        flatd[k] = "[%d]" % len(v["arrayValue"].get("values", []))
                    else:
                        flatd[k] = list(v.values())[0] if v else None
                print(" D", did, json.dumps(flatd, ensure_ascii=False)[:400])
        else:
            d = get(p, path) or {}
            print(p, path, json.dumps({k: list(v.values())[0] for k, v in d.items()}, ensure_ascii=False)[:800])
    raise SystemExit(0)

if MODE == 'vmorphans':
    for p in (MAIN,):
        vm = list_docs(p, 'vmirrors')
        refs = {}
        titles = list_docs(p, 'titles')
        pub = {}
        for tid in titles:
            f = get(p, 'titles/' + tid) or {}
            pub[tid] = bool((f.get('published') or {}).get('booleanValue'))
            for k, v in f.items():
                if not (k.startswith('play') or k.startswith('dl')):
                    continue
                u = (v or {}).get('stringValue') or ''
                for vid in vm:
                    if vid in u:
                        refs.setdefault(vid, set()).add('titles/' + tid)
            for ed in list_docs(p, 'titles/' + tid + '/episodes'):
                ef = get(p, 'titles/%s/episodes/%s' % (tid, ed)) or {}
                for k, v in ef.items():
                    if not (k.startswith('play') or k.startswith('dl')):
                        continue
                    u = (v or {}).get('stringValue') or ''
                    for vid in vm:
                        if vid in u:
                            refs.setdefault(vid, set()).add('titles/%s/episodes/%s' % (tid, ed))
        print(p, 'vmirrors', len(vm), 'titles', len(titles), 'published', sum(1 for x in pub.values() if x))
        orphans = [v for v in vm if v not in refs]
        print(p, 'ORPHAN VIDEOS (copies but nothing points at them):', len(orphans))
        for vid in orphans:
            f = get(p, 'vmirrors/' + vid) or {}
            quals = sorted({k.rsplit('_', 1)[-1] for k in f})
            urls = sum(len((v or {}).get('arrayValue', {}).get('values', [])) for v in f.values())
            provs = set()
            for v in f.values():
                for x in (v or {}).get('arrayValue', {}).get('values', []):
                    u = x.get('stringValue', '')
                    provs.add('tg' if u.startswith('tg://') else 'kd' if u.startswith('kd://') else 'pd' if 'pixeldrain' in u else 'hf' if 'huggingface' in u else 'other')
            print('  ORPHAN', vid, 'qualities', quals, 'urls', urls, 'providers', sorted(provs))
        unpub = [(t, refs.get(t, set())) for t in titles if not pub.get(t)]
        print(p, 'unpublished titles:', [(t, sorted(r)[:3]) for t, r in unpub][:20])
        for t, r in unpub[:20]:
            f = get(p, 'titles/' + t) or {}
            nm = (f.get('name') or {}).get('stringValue')
            yr = (f.get('year') or {}).get('stringValue')
            tm = (f.get('tmdbId') or {}).get('stringValue')
            print('   UNPUB', t, json.dumps(nm, ensure_ascii=False)[:40], yr, 'tmdb', tm, 'refs', sorted(r)[:2])
    raise SystemExit(0)

if MODE == 'epcreate':
    # create the episode docs for a series before publish_ext fills their play/dl fields:
    # an episode doc that does not exist gets created by publish_ext with links only, and the
    # app never lists it (no season/number/published). EPS = s01e001,s01e002,...
    tid = (os.environ.get('TID') or '').strip()
    eps = [x.strip() for x in (os.environ.get('EPS') or '').split(',') if x.strip()]
    if not tid or not eps:
        print('epcreate: need TID and EPS')
        raise SystemExit(1)
    bad = []
    for p in (MAIN, ALT):
        for e in eps:
            m = re.match(r'^s(\d+)e(\d+)$', e)
            if not m:
                bad.append(p + ':' + e + ':badid'); continue
            sn, en = int(m.group(1)), int(m.group(2))
            path = 'titles/%s/episodes/%s' % (tid, e)
            fields = {'season': i(sn), 'number': i(en), 'episode': i(en), 'published': b(True),
                      'at': s(int(time.time() * 1000))}
            existing = get_at(p, path)
            if existing is None:
                ok = create_at(p, path, fields)
                print(p, path, 'CREATE', ok)
            else:
                ok = patch(p, {k: v for k, v in fields.items() if k in ('season', 'number', 'episode')}, path)
                print(p, path, 'PATCH', ok, '(already existed)')
            back = (get_at(p, path) or {}).get('fields') or {}
            if str(fget(back, 'season')) != str(sn) or str(fget(back, 'number')) != str(en) or fget(back, 'published') is not True:
                bad.append(p + ':' + e + ':readback ' + json.dumps({k: fget(back, k) for k in ('season','number','published')}, ensure_ascii=False))
    print('APPCFG EPCREATE: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'qrn':
    # numbered QR: every published title gets a "no" assigned once from hub/qrno.
    # The allocation and every title write go in ONE commit whose counter write carries the
    # counter's updateTime as a precondition - if anything else moved the counter, the whole
    # commit fails and nothing is assigned, so a number can never be handed out twice.
    dry = (os.environ.get('DRYRUN') or '0') == '1'
    bad = []
    # commit wants a bare resource name, not the https url the REST reads return
    def dn(url_or_path):
        tail = url_or_path.split('/documents/', 1)[1] if '/documents/' in url_or_path else url_or_path.lstrip('/')
        return 'projects/%s/databases/(default)/documents/%s' % (p, tail)
    for p in (MAIN, ALT):
        cpath = 'hub/qrno'
        s, cdoc = call('GET', (B % p) + '/' + cpath)
        nextno = 1
        ctime = None
        if s == 200 and isinstance(cdoc, dict):
            nextno = int(fget(cdoc.get('fields'), 'next') or 1)
            ctime = cdoc.get('updateTime')
        print(p, 'counter hub/qrno next=', nextno, 'exists=', s == 200)
        # every published title
        titles, page = [], ''
        while True:
            q = '?pageSize=300' + (('&pageToken=' + page) if page else '')
            s2, r2 = call('GET', (B % p) + '/titles' + q)
            docs = (r2 or {}).get('documents') or []
            titles += docs
            page = (r2 or {}).get('nextPageToken') or ''
            if not page:
                break
        pub = [d for d in titles if fget(d.get('fields'), 'published') is True]
        have = [d for d in pub if fget(d.get('fields'), 'no') not in (None, '')]
        need = [d for d in pub if fget(d.get('fields'), 'no') in (None, '')]
        print(p, 'titles=%d published=%d already=%d to_assign=%d' % (len(titles), len(pub), len(have), len(need)))
        if dry:
            print(p, 'DRY - would assign %d..%d' % (nextno, nextno + len(need) - 1) if need else p + ' DRY - nothing to assign')
            continue
        if not need:
            continue
        writes = []
        if ctime:
            writes.append({'update': {'name': dn(cpath),
                                      'fields': {'next': i(nextno + len(need))}},
                           'updateMask': {'fieldPaths': ['next']},
                           'currentDocument': {'updateTime': ctime}})
        else:
            writes.append({'update': {'name': dn(cpath),
                                      'fields': {'next': i(nextno + len(need))}},
                           'updateMask': {'fieldPaths': ['next']}})
        assigned = []
        for k, d in enumerate(need):
            no = nextno + k
            writes.append({'update': {'name': dn(d['name']), 'fields': {'no': i(no)}},
                           'updateMask': {'fieldPaths': ['no']}})
            assigned.append((d['name'].rsplit('/', 1)[-1], no))
        s3, r3 = call('POST', (B % p) + ':commit', {'writes': writes})
        print(p, 'COMMIT', s3, ('writes=%d' % len(writes)) if s3 == 200 else str(r3)[:300])
        if s3 != 200:
            bad.append(p + ':commit')
            continue
        # read back: unique, and every assigned number is exactly what we wrote
        s4, cdoc2 = call('GET', (B % p) + '/' + cpath)
        print(p, 'counter now next=', fget((cdoc2 or {}).get('fields'), 'next'))
        nos = {}
        for tid, no in assigned:
            s5, t = call('GET', '%s/titles/%s' % (B % p, tid))
            got = fget((t or {}).get('fields'), 'no')
            if str(got) != str(no):
                bad.append('%s:%s no=%s want %s' % (p, tid, got, no))
            nos[str(got)] = nos.get(str(got), 0) + 1
        dup = [k for k, v in nos.items() if v > 1]
        print(p, 'assigned=%d unique=%d dup=%s sample=%s' % (len(assigned), len(nos), dup, assigned[:3]))
        if dup:
            bad.append(p + ':dup ' + ','.join(dup))
    print('APPCFG QRN: ' + ('FAIL ' + ','.join(bad) if bad else 'PASS'))
    raise SystemExit(1 if bad else 0)

if MODE == 'docdel':
    paths = [x.strip() for x in (os.environ.get('DELPATHS') or '').split(',') if x.strip()]
    if not paths:
        print('docdel: need DELPATHS')
        raise SystemExit(1)
    for p in (MAIN, ALT):
        for path in paths:
            before = get(p, path)
            code, _ = call('DELETE', (B % p) + '/' + path)
            after = get(p, path)
            print(p, 'delete', path, code, '| was', 'present' if before else 'absent', '| now', 'present' if after else 'gone')
    print('DOCDEL: done')
    raise SystemExit(0)

if MODE == 'linkfill':
    tid = (os.environ.get('TID') or '').strip()
    vid = (os.environ.get('VID') or '').strip()
    dry = (os.environ.get('DRYRUN') or '0') == '1'
    if not tid or not vid:
        print('linkfill: need TID and VID')
        raise SystemExit(1)
    for p in (MAIN, ALT):
        t = get(p, 'titles/' + tid)
        if t is None:
            print(p, 'title', tid, 'absent - skipped')
            continue
        vm = get(p, 'vmirrors/' + vid) or {}
        if not vm:
            print(p, 'vmirrors', vid, 'absent - skipped')
            continue
        fields = {}
        for k, v in sorted(vm.items()):
            if not k.startswith(vid + '_'):
                continue
            q = k.rsplit('_', 1)[-1]
            urls = [x.get('stringValue', '') for x in (v.get('arrayValue') or {}).get('values', [])]
            urls = [u for u in urls if u.startswith('http')]
            if not urls:
                continue
            urls.sort(key=lambda u: 0 if 'pixeldrain' in u else (1 if 'huggingface' in u else 2))
            # the app resolves flk://<videoId>/<file>.flk through vmirrors, exactly like publish_ext writes it;
            # a raw provider url here is not the shape the player expects.
            ref = 'flk://%s/%s-%s.flk' % (vid, vid, q)
            fields['play' + q] = {'stringValue': ref}
            fields['dl' + q] = {'stringValue': ref}
        if not fields:
            print(p, 'no usable http url for', vid)
            continue
        fields['published'] = {'booleanValue': True}
        print(p, 'title', tid, 'name', (t.get('name') or {}).get('stringValue'),
              'poster', ((t.get('poster') or {}).get('stringValue') or '')[:50],
              'tmdbId', (t.get('tmdbId') or {}).get('stringValue'), '| writing', sorted(fields))
        if dry:
            print(p, 'DRY - nothing written')
            continue
        ok = patch(p, fields, 'titles/' + tid)
        back = get(p, 'titles/' + tid) or {}
        got = {}
        for k in sorted(fields):
            if k == 'published':
                got[k] = (back.get(k) or {}).get('booleanValue')
            else:
                got[k] = (back.get(k) or {}).get('stringValue')
        missing = [k for k in fields if got.get(k) in (None, '')]
        print(p, 'WRITE', ok, '| read back:', json.dumps(got, ensure_ascii=False)[:600])
        print(p, 'RESULT', 'OK' if ok and not missing else 'MISSING ' + ','.join(missing))
    raise SystemExit(0)

if MODE == 'vmfull':
    vid = (os.environ.get('VID') or '').strip()
    if not vid:
        print('vmfull: need VID')
        raise SystemExit(1)
    for p in (MAIN,):
        vm = get(p, 'vmirrors/' + vid) or {}
        print(p, 'vmirrors/' + vid, len(vm), 'fields')
        for k, v in sorted(vm.items()):
            for x in (v.get('arrayValue') or {}).get('values', []):
                print('  ', k, '=', x.get('stringValue', ''))
    raise SystemExit(0)

if MODE == 'repair':
    import re as _re
    dry = (os.environ.get('DRYRUN') or '1') == '1'
    totals = {}
    for p in (MAIN, ALT):
        fixed_t, fixed_f, skipped = 0, 0, []
        for tid in list_docs(p, 'titles'):
            f = get(p, 'titles/' + tid) or {}
            docs = [('titles/' + tid, f, tid)]
            for ed in list_docs(p, 'titles/' + tid + '/episodes'):
                docs.append(('titles/%s/episodes/%s' % (tid, ed), get(p, 'titles/%s/episodes/%s' % (tid, ed)) or {}, ed))
            for path, d, label in docs:
                plays = {k: (v or {}).get('stringValue', '') for k, v in d.items() if k.startswith('play')}
                vids = set()
                for u in plays.values():
                    m = _re.match(r'^flk://([^/]+)/', u or '')
                    if m:
                        vids.add(m.group(1))
                if not vids:
                    if (d.get('name') or {}).get('stringValue'):
                        skipped.append((label, 'no play field to learn the video id from'))
                    continue
                fields = {}
                for vid in vids:
                    vm = get(p, 'vmirrors/' + vid) or {}
                    for k in sorted(vm):
                        if not k.startswith(vid + '_'):
                            continue
                        q = k.rsplit('_', 1)[-1]
                        if plays.get('play' + q):
                            continue
                        ref = 'flk://%s/%s-%s.flk' % (vid, vid, q)
                        fields['play' + q] = {'stringValue': ref}
                        fields['dl' + q] = {'stringValue': ref}
                if not fields:
                    continue
                print(p, path, 'fill', sorted(fields), ('DRY' if dry else ''))
                if dry:
                    fixed_t += 1
                    continue
                if patch(p, fields, path):
                    back = get(p, path) or {}
                    bad = [k for k in fields if not (back.get(k) or {}).get('stringValue')]
                    if bad:
                        print(p, path, 'READBACK MISSING', bad)
                    else:
                        fixed_t += 1
                        fixed_f += len(fields)
                else:
                    print(p, path, 'WRITE FAILED')
        totals[p] = [fixed_t, fixed_f, len(skipped)]
        print(p, 'repair:', fixed_t, 'docs updated,', fixed_f, 'fields,', len(skipped), 'without a video id')
        for lbl, why in skipped[:10]:
            print('   skipped', lbl, '-', why)
    print('REPAIR:', json.dumps(totals), 'DRY' if dry else 'WRITTEN')
    raise SystemExit(0)
