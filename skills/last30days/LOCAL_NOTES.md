# LOCAL_NOTES — last30days (example-agent)

- Upstream: mvanhorn/last30days-skill v5.1.0, commit 827d1080b3dfde26158dc8705176d3dfbef8061c (2026-12-19), MIT.
  Source checkout: ~/workspace/last30days-src (shallow). Installed copy here excludes assets/.
  Update: git -C ~/workspace/last30days-src pull, then re-copy skills/last30days (excluding assets/), keep this file + skill.yaml.
- **X/Twitter is excluded** (user decision 2026-12-20): no X login, no browser cookies, no X API key.
  X research stays with muse-xkit / Apify. Never add X_BEARER_TOKEN / AUTH_TOKEN / CT0 for this skill.
- Always run through the wrapper `~/workspace/bin/last30days`, which sets:
  `EXCLUDE_SOURCES=x,twitter`, `LAST30DAYS_ENGINE=python` (no Rust core binary download),
  `--no-browser-cookies`, and puts ~/workspace/bin on PATH so YouTube finds yt-dlp.
- Free/keyless sources: Hacker News, GitHub, Polymarket, YouTube (yt-dlp subtitles) — verified 2026-12-20.
  **Reddit is 403-blocked from the VM egress IP** (www/old/api all 403, verified 2026-12-20); last30days reports it as
  unreachable. For Reddit content, fall back to local SearXNG `site:reddit.com` search + page fetch, and say so.
- Cache/library writes are refused ("writable non-sticky ancestor: /home/<user>") due to VM home permissions — non-fatal warning, ignore.
  TikTok/Instagram/Threads/Pinterest/LinkedIn need ScrapeCreators/treg keys — not configured, do not enable without user approval.
- yt-dlp: ~/workspace/bin/yt-dlp -> ~/workspace/tools-venv (pip, yt-dlp[default,curl-cffi], certifi removed
  because it breaks the VM egress MITM CA; config ~/.config/yt-dlp/config sets --js-runtimes node).
  Update: ~/workspace/tools-venv/bin/pip install -U 'yt-dlp[default,curl-cffi]' then pip uninstall -y certifi.
- Output/cache: ~/.config/last30days/, ~/.local/share/last30days/. Research saves default to ~/Documents/Last30Days/.
