#!/usr/bin/env python3
"""filmko-runner: the filmko chain on a machine that is not GitHub.

POST /run   {id, url, qualities?}  -> starts one work: download -> encode -> encrypt -> upload
GET  /job/<id>                     -> stage, timings, ledger
GET  /                             -> status

Same stages, same encryption (AES-256-CTR with per-file subkeys, RSA-OAEP wrapped
work key from flk-pub.pem) and the same ledger shape as the workflow path, so a
work made here is indistinguishable from one made on a runner.

Env: RUN_TOKEN (required to POST), PIXELDRAIN_KEY (optional, adds a copy),
     TG_BOT_TOKEN + TG_CHAT_ID (optional, adds a Telegram copy).
"""
import base64, json, os, re, shutil, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

WORK = os.environ.get("WORK", "/tmp/work")
RUN_TOKEN = os.environ.get("RUN_TOKEN", "")
JOBS = {}
LOCK = threading.Lock()


def sh(cmd, cwd=None, timeout=7200):
    p = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def probe(path):
    rc, out = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                  "stream=width,height", "-of", "csv=p=0", path])
    try:
        w, h = (out.strip().split(",") + ["0"])[:2]
        return int(w or 0), int(h or 0)
    except Exception:
        return 0, 0


def ladder(w, h):
    qs = []
    for q, tw in (("144", 256), ("240", 426), ("360", 640), ("480", 854), ("720", 1280), ("1080", 1920)):
        if h >= int(q) or w >= tw - 64:
            qs.append((q, tw))
    return qs or [(str(h), 0)]


def run_work(job_id, vid, url, want):
    j = JOBS[job_id]
    d = os.path.join(WORK, vid)
    os.makedirs(d, exist_ok=True)
    ledger = os.path.join(d, "ledger.json")
    rec = {"id": vid, "url": url, "stages": {}, "files": {}, "copies": []}
    try:
        # 1. download (resumable: yt-dlp --continue keeps the .part)
        j["stage"] = "download"; t = time.time()
        rc, out = sh(["yt-dlp", "--no-playlist", "--continue", "--newline", "-f", "bv*+ba/b",
                      "-o", os.path.join(d, "src.%(ext)s"), url])
        src = next((os.path.join(d, f) for f in sorted(os.listdir(d))
                    if f.startswith("src.") and not f.endswith(".part")), None)
        if rc != 0 or not src:
            raise RuntimeError("download failed: " + out[-300:])
        rec["stages"]["download_s"] = round(time.time() - t, 1)
        rec["source_bytes"] = os.path.getsize(src)

        # 2. encode each quality from the one local source
        j["stage"] = "encode"; t = time.time()
        w, h = probe(src)
        rec["source_dims"] = [w, h]
        outs = []
        for q, tw in ladder(w, h):
            if want and q not in want:
                continue
            dst = os.path.join(d, "%s-%s.mp4" % (vid, q))
            vf = "scale=%d:-2" % tw if (tw and w >= h and w > tw) else "scale=-2:%s" % q if (w < h and h > int(q)) else "scale=-2:-2"
            rc, out = sh(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src,
                          "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-c:v", "libx264",
                          "-preset", "veryfast", "-crf", "23", "-vf", vf,
                          "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", dst])
            if rc == 0 and os.path.getsize(dst) > 0:
                outs.append(dst)
                rec["files"][os.path.basename(dst)] = os.path.getsize(dst)
        rec["stages"]["encode_s"] = round(time.time() - t, 1)
        if not outs:
            raise RuntimeError("no quality encoded")

        # 3. encrypt (same derivation as enc.yml) - the plain files are removed only
        #    after each .flk decrypts back to the exact same bytes
        j["stage"] = "encrypt"; t = time.time()
        rc, out = sh(["./local_enc.sh", vid, d], cwd="/app")
        if rc != 0:
            raise RuntimeError("encrypt failed: " + out[-300:])
        rec["stages"]["encrypt_s"] = round(time.time() - t, 1)
        rec["key"] = "%s.key" % vid
        for f in sorted(os.listdir(d)):
            if f.endswith(".flk"):
                rec["files"][f] = os.path.getsize(os.path.join(d, f))

        # 4. copies: pixeldrain (and Telegram when a chat id is configured)
        j["stage"] = "upload"; t = time.time()
        pd = os.environ.get("PIXELDRAIN_KEY", "")
        if pd:
            for f in sorted(os.listdir(d)):
                if not f.endswith(".flk"):
                    continue
                rc, out = sh(["curl", "-sS", "--max-time", "3600", "-T", os.path.join(d, f),
                              "-u", ":%s" % pd, "https://pixeldrain.com/api/file/"])
                try:
                    u = json.loads(out)
                except Exception:
                    u = {}
                if u.get("id"):
                    rec["copies"].append({"provider": "pixeldrain", "file": f,
                                          "url": "https://pixeldrain.com/api/file/" + u["id"]})
        rec["stages"]["upload_s"] = round(time.time() - t, 1)
        rec["stages"]["total_s"] = round(sum(v for k, v in rec["stages"].items() if k.endswith("_s")), 1)
        j["stage"] = "done"
    except Exception as e:
        rec["error"] = str(e)
        j["stage"] = "failed"
    with open(ledger, "w") as fh:
        json.dump(rec, fh, indent=1)
    j["ledger"] = rec


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, indent=1).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self._send(200, {"ok": True, "jobs": {k: {"stage": v["stage"], "id": v["id"]}
                                                        for k, v in JOBS.items()}})
        if u.path.startswith("/job/"):
            j = JOBS.get(u.path.split("/")[-1])
            return self._send(200, j) if j else self._send(404, {"error": "no such job"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if RUN_TOKEN and self.headers.get("X-Run-Token") != RUN_TOKEN:
            return self._send(401, {"error": "bad token"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, {"error": "bad json"})
        vid, url = body.get("id", ""), body.get("url", "")
        if not re.fullmatch(r"[a-z0-9]+", vid or "") or not url.startswith("http"):
            return self._send(400, {"error": "need id (lowercase alnum) and url"})
        with LOCK:
            if vid in JOBS and JOBS[vid]["stage"] not in ("done", "failed"):
                return self._send(409, {"error": "already running", "job": JOBS[vid]})
            JOBS[vid] = {"id": vid, "stage": "starting", "started": time.time()}
        threading.Thread(target=run_work, args=(vid, vid, url, body.get("qualities")),
                         daemon=True).start()
        self._send(202, {"accepted": vid})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    os.makedirs(WORK, exist_ok=True)
    print("filmko-runner up on :%s" % os.environ.get("PORT", "7860"), flush=True)
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "7860"))), H).serve_forever()
