# Free capacity registry (runner + storage)

Status: WIRED = in use today with a credential we hold. NEEDS-MAILBOX = real free option, blocked only on an account we cannot create. DEAD = not free for our volume, or cannot run our job.
"checked" says whether the row was verified against the service itself today or is from knowledge and still unverified.

## Runners

| service | can do | needs | free for our volume | status | checked |
|---|---|---|---|---|---|
| Hugging Face Spaces (Docker) | full chain | HF token (have) | NO - Docker Spaces on free cpu-basic require PRO | DEAD | yes, API refused today |
| GitHub Actions | full chain | token (have) | 20 concurrent per account, 2000 min/mo private | WIRED (primary) | yes |
| GitLab CI | full chain | account/token (none) | 400 compute-min/month per namespace = ~4 films | NEEDS-MAILBOX | yes, earlier |
| Kaggle Notebooks | full chain, 12h sessions | account + API key | 30 h/week CPU or GPU | NEEDS-MAILBOX | no |
| Oracle Cloud always-free | 4 ARM cores / 24 GB VM | account + card for verification | yes, indefinite | NEEDS-MAILBOX (+card) | no |
| Render free | web only, sleeps | account | no long CPU jobs, 512 MB | DEAD | no |
| Railway | containers | account | trial credit, then paid | DEAD | no |
| Fly.io | VMs | account + card | no real free tier now | DEAD | no |
| Colab free | notebooks | Google account | interactive only, no reliable API trigger | DEAD | no |
| PythonAnywhere free | small web | account | no heavy CPU, restricted outbound | DEAD | no |
| Replit free | small apps | account | sleeps, low CPU | DEAD | no |
| Deno Deploy / Cloudflare Workers | edge JS | account | no ffmpeg-class CPU or runtime | DEAD | no |
| this sandbox | full chain | none | 495 GB disk, ~870 KiB/s download | WIRED (trickle) | yes, measured |

## Storage

| service | can hold | needs | free for our volume | status | checked |
|---|---|---|---|---|---|
| Telegram (bots) | full copy, 18 MiB parts | bot token (have), chat id (missing here) | yes, large | WIRED | yes |
| Hugging Face Hub | datasets/repos | token (have) | yes, target 300-500 GB | WIRED | yes |
| pixeldrain | files | api key (have) | yes | WIRED | yes |
| kdrive | files | token (have) | yes, flaky | WIRED (best-effort) | yes |
| pCloud | files | token (have) | yes | WIRED | yes |
| Cloudinary | files | key (have) | free tier 25 GB | WIRED | yes |
| gofile | files | none for upload | free, temporary unless account | NEEDS-CHECK | no |
| buzzheavier | files | none | free, no expiry claimed | NEEDS-CHECK | no |
| archive.org | files | account + S3 keys | free, unlimited for public items | NEEDS-MAILBOX | no |
| Backblaze B2 | files | account | 10 GB free only | DEAD for bulk | no |
| Dropbox / Google Drive / OneDrive / Yandex | files | OAuth account | small free quotas | NEEDS-MAILBOX | no |
