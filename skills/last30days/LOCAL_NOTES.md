# LOCAL_NOTES — last30days (example-agent)

- Upstream: mvanhorn/last30days-skill v5.1.2, commit d95277f2d684b4004383158cd71772e82dfd5cdb (2026-12-21), MIT.
  Installed copy here excludes assets/. Local redactions in references/grok-bot-x.md,
  scripts/lib/corpus.py, scripts/lib/entity_extract.py are kept (do not overwrite from upstream).
  Update: review the upstream diff first (new endpoints/auth/cookies/license), then update via a
  brainstitch PR and pin-bump the private instance (import_code). Keep this file + skill.yaml
  (+ wrapper.sh on the instance side). Do not copy upstream directly into custom-skills.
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
