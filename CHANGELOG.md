# Changelog
All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-05
### Added
- Install as an app (PWA): manifest, icons, cache-safe service worker (static files
  only) and an offline page.
- Basalt model picker: one tap to start a model, VRAM estimate vs. free VRAM; Strata
  is stopped first after a confirmation, so both engines never hold a model at once.
- Strata: current model shown read-only; the model is still chosen in the Strata app
  (no Strata CLI, no unofficial API).
- Speed test history stored locally (`data/speedtests.json`, last 50 results).
- Traffic lights for Open WebUI, SearXNG and OpenCode; OpenCode restart.
- Backup button for your own backup script, with last run and result.
- History graphs for GPU temperature, power, load and RAM/VRAM (ring buffer in
  `data/`, inline SVG).
- Roles per paired device (admin / family), enforced on the server.
- QR code pairing with a one-time link; approval stays localhost-only.
- Wake-on-LAN hint.
- Sources settings page: detected sources can be turned on/off and reordered by
  admins; paths and ports can only be edited at the PC (127.0.0.1), strictly
  validated, with a timestamped backup of `config.json` before every write.
- Test mode (`dry_run`) that only reports what actions would do.
### Changed
- Backend action messages are now available in English and German; the language
  follows the browser, with a manual toggle.
- Devices paired before 0.2.0 keep full access (role admin).

## [0.1.0] - 2026-12-05
### Added
- First release: dashboard, device pairing, password sign-in, HTTPS-only with
  local CA, bilingual UI (DE/EN).
