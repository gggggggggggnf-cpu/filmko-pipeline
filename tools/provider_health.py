#!/usr/bin/env python3
"""provider_health.py - the rule that removes a provider that stops.

The user's rule: anything that stops is removed. A single bad upload is not a stop,
so a provider is dropped only after it fails in two consecutive runs - and dropping
it means replacing it in the same change, so the library never sits at the floor.

State lives in Firestore hub/provider_health:
  { <provider>: { "fails": <int>, "last": "<iso>", "lastResult": "ok"|"fail" } }

Modes:
  record <provider> <ok|fail> [detail]   update one provider's counter (exit 0 always)
  fails                                  print one provider per line whose fails >= 2
  report                                 print the whole state as json

Never prints a credential. Exit 0 on every failure path so it can never take a run down.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DOC = "hub/provider_health"
THRESHOLD = int(os.environ.get("PROVIDER_FAIL_LIMIT", "2"))


def warn(m):
    sys.stderr.write("provider_health: %s\n" % m)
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
    return json.load(r)["access_token"], sa.get("project_id") or "filmko-main"


def base(pid):
    return "https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents" % pid


def read(t, pid):
    u = base(pid) + "/" + DOC
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"Authorization": "Bearer " + t}), timeout=30)
        return json.load(r).get("fields") or {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise


def write(t, pid, fields):
    u = base(pid) + "/" + DOC
    body = json.dumps({"fields": fields}).encode()
    req = urllib.request.Request(u, data=body, headers={"Authorization": "Bearer " + t, "Content-Type": "application/json"}, method="PATCH")
    urllib.request.urlopen(req, timeout=30)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "fails"
    if not os.environ.get("FIREBASE_SA"):
        warn("FIREBASE_SA is not set")
        return 0
    try:
        t, pid = token()
    except Exception as e:
        warn("no token (%s)" % e.__class__.__name__)
        return 0
    try:
        fields = read(t, pid)
    except Exception as e:
        warn("state unreadable (%s) - treating every provider as healthy" % e.__class__.__name__)
        return 0
    if mode == "fails":
        for name, v in sorted(fields.items()):
            n = int((v.get("mapValue", {}).get("fields", {}).get("fails", {}) or {}).get("integerValue") or 0)
            if n >= THRESHOLD:
                print(name)
        return 0
    if mode == "report":
        out = {}
        for name, v in fields.items():
            f = v.get("mapValue", {}).get("fields", {})
            out[name] = {"fails": int((f.get("fails") or {}).get("integerValue") or 0),
                         "last": (f.get("last") or {}).get("stringValue", ""),
                         "lastResult": (f.get("lastResult") or {}).get("stringValue", "")}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    if mode == "record":
        name = (sys.argv[2] if len(sys.argv) > 2 else "").strip()
        result = (sys.argv[3] if len(sys.argv) > 3 else "").strip().lower()
        detail = " ".join(sys.argv[4:])[:120]
        if not name or result not in ("ok", "fail"):
            warn("record needs <provider> <ok|fail>")
            return 0
        prev = int(((fields.get(name, {}).get("mapValue", {}).get("fields", {}).get("fails", {}) or {}).get("integerValue")) or 0)
        fails = 0 if result == "ok" else prev + 1
        newf = dict(fields)
        newf[name] = {"mapValue": {"fields": {
            "fails": {"integerValue": str(fails)},
            "last": {"stringValue": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            "lastResult": {"stringValue": result},
            "detail": {"stringValue": detail},
        }}}
        try:
            write(t, pid, newf)
        except Exception as e:
            warn("write failed (%s)" % e.__class__.__name__)
            return 0
        print("%s %s -> fails=%d" % (name, result, fails))
        if fails == THRESHOLD:
            print("provider_health: %s has failed %d runs in a row - it is now dropped from the target list and must be replaced" % (name, fails))
        return 0
    warn("unknown mode %s" % mode)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        warn("unexpected %s" % e.__class__.__name__)
        sys.exit(0)
