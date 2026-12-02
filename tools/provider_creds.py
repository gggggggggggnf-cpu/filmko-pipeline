#!/usr/bin/env python3
"""provider_creds.py - target lines added from the admin app, no deploy needed.

Reads provider credentials out of Firestore, unseals the _c field with SEAL_KEY
(same envelope as the other sealed docs: "1.1." + base64url of iv(12) ||
ciphertext || tag(16), AES-256-GCM, AAD = the doc path), and prints one target
line per credential in ext_lib's shape:

    provider|name|credential|base

Two shapes are read, because Firestore cannot store a document at
config/provider_creds/<provider> (three segments - a document path alternates
collection/document):
  a) top-level collection provider_creds, one doc per provider
  b) one document config/provider_creds with a map field per provider

Warnings go to stderr. A doc that cannot be used is skipped by name and the run
carries on with the targets it already had. A token is never printed: only the
target line carries it, and that goes to the caller's loop, not to a log.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ADAPTERS = {"pixeldrain", "hf", "kdrive", "pcloud", "cloudinary", "telegram"}
COLLECTION = "provider_creds"          # shape (a)
MAP_DOC = "config/provider_creds"      # shape (b)
PROJECTS = ["filmko-main", "filmko-alt"]
B = "https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents"


def warn(msg):
    sys.stderr.write("provider_creds: %s\n" % msg)
    sys.stderr.flush()


def token():
    import jwt
    sa = json.loads(os.environ["FIREBASE_SA"])
    now = int(time.time())
    claim = {"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/datastore",
             "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3000}
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": jwt.encode(claim, sa["private_key"], algorithm="RS256"),
    }).encode()
    r = urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=body), timeout=30)
    return json.load(r)["access_token"]


def get(tok, url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer " + tok}), timeout=30)
        return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise


def list_docs(tok, project, coll):
    out, page = [], None
    while True:
        u = (B % project) + "/" + coll + "?pageSize=100" + ("&pageToken=" + urllib.parse.quote(page) if page else "")
        j = get(tok, u)
        out.extend(j.get("documents", []) or [])
        page = j.get("nextPageToken")
        if not page:
            return out


def unseal(sealed, candidates):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    seal = os.environ.get("SEAL_KEY", "")
    if not seal:
        raise ValueError("SEAL_KEY is not set")
    if not sealed.startswith("1.1."):
        raise ValueError("no sealed payload in _c")
    raw = base64.urlsafe_b64decode(sealed[4:] + "=" * (-len(sealed[4:]) % 4))
    iv, tag, ct = raw[:12], raw[-16:], raw[12:-16]
    key = base64.b64decode(seal)
    for aad in candidates:
        try:
            return json.loads(AESGCM(key).decrypt(iv, ct + tag, aad.encode()).decode())
        except Exception:
            continue
    raise ValueError("cannot unseal with this SEAL_KEY")


def disabled(tok):
    out = set()
    for p in PROJECTS:
        try:
            d = get(tok, (B % p) + "/hub/provider_state")
        except Exception as e:
            warn("provider_state on %s unreadable (%s) - ignored" % (p, e.__class__.__name__))
            continue
        for k, v in (d.get("fields") or {}).items():
            if v.get("booleanValue") is False:
                out.add(k)
    return out


def candidates(doc_id):
    return [COLLECTION + "/" + doc_id, MAP_DOC + "/" + doc_id, doc_id]


def entries(tok, project):
    """-> (doc_id, fields, doc_path) for every credential doc in this project."""
    out = []
    try:
        for d in list_docs(tok, project, COLLECTION):
            doc_id = d["name"].rsplit("/", 1)[-1]
            out.append((doc_id, d.get("fields") or {}, COLLECTION + "/" + doc_id))
    except Exception as e:
        warn("%s/%s unreadable (%s) - skipped" % (project, COLLECTION, e.__class__.__name__))
    try:
        d = get(tok, (B % project) + "/" + MAP_DOC)
        for k, v in (d.get("fields") or {}).items():
            m = v.get("mapValue", {}).get("fields")
            if m:
                out.append((k, m, MAP_DOC + "/" + k))
    except Exception as e:
        warn("%s/%s unreadable (%s) - skipped" % (project, MAP_DOC, e.__class__.__name__))
    return out


def main():
    if not os.environ.get("FIREBASE_SA"):
        warn("FIREBASE_SA is not set - no provider credentials added")
        return 0
    try:
        tok = token()
    except Exception as e:
        warn("cannot get a Firestore token (%s) - no provider credentials added" % e.__class__.__name__)
        return 0
    off = disabled(tok)
    seen = set()
    for project in PROJECTS:
        for doc_id, f, doc_path in entries(tok, project):
            prov = (f.get("provider", {}).get("stringValue") or doc_id).strip().lower()
            if not prov:
                warn("%s: no provider name - skipped" % doc_path)
                continue
            if prov in seen:
                continue
            if prov not in ADAPTERS:
                warn("%s: no adapter for this provider - skipped" % doc_path)
                seen.add(prov)
                continue
            label = (f.get("name", {}).get("stringValue") or "").strip() or prov
            if prov in off or label in off:
                warn("%s: provider_state says off - skipped" % doc_path)
                seen.add(prov)
                continue
            sealed = (f.get("_c", {}).get("stringValue") or "")
            if not sealed:
                warn("%s: no sealed payload - skipped" % doc_path)
                seen.add(prov)
                continue
            try:
                payload = unseal(sealed, candidates(doc_id))
            except Exception as e:
                warn("%s: %s - skipped" % (doc_path, e))
                seen.add(prov)
                continue
            cred = str(payload.get("key") or payload.get("priv") or "").strip()
            base = str(payload.get("base") or "").strip()
            name = str(payload.get("name") or label).strip() or prov
            if not cred:
                warn("%s: unsealed but has no key - skipped" % doc_path)
                seen.add(prov)
                continue
            if not base:
                warn("%s: unsealed but has no base - skipped" % doc_path)
                seen.add(prov)
                continue
            seen.add(prov)
            seen.add(name)
            sys.stdout.write("%s|%s|%s|%s\n" % (prov, name, cred, base))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # never take a publish down with this
        warn("unexpected %s - no provider credentials added" % e.__class__.__name__)
        sys.exit(0)
