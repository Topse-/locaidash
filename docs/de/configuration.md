# Konfiguration

Verwandte Seiten: [Einrichtung](setup.md) · [Dashboard](dashboard.md) ·
[Engines und Dienste](services.md)

Eine vollständige Vorlage steht in `config.example.json`. Wichtige Schlüssel:

| Schlüssel | Bedeutung |
| --- | --- |
| `port` | Port (Standard `8098`) |
| `bind` | Bind-Adresse (Standard `0.0.0.0`, weiterhin gefiltert durch `allowed_networks`) |
| `python_exe` | Pfad zu `pythonw.exe` |
| `password_file` | Pfad zur Passwortdatei, **außerhalb** dieses Ordners |
| `allowed_networks` | CIDR-Bereiche, die sich verbinden dürfen (Loopback + LAN oder VPN) |
| `allowed_hosts` | Hostnamen und IPs, die im `Host`-Header und im Zertifikat erlaubt sind |
| `paths` | Pfade zu Basalt, Strata, Open WebUI und zugehörigen Tools |
| `tls.enabled` | Muss für HTTPS `true` bleiben |
| `tls.cert` / `tls.key` | Serverzertifikat und Schlüssel (Standard unter `data/tls/`) |
| `tls.ca` | Öffentliches CA-Zertifikat unter `/ca.crt` (Standard `data/tls/locaidash-ca.crt`) |
| `tls.extra_san` | Zusätzliche DNS-Namen für das Zertifikat, zum Beispiel `my-pc` |
| `pair_host` | Hostname im Kopplungs-QR-Code (Standard: erster nicht-lokaler Eintrag in `allowed_hosts`) |
| `roles` | `family_can_start_models`, `family_can_speedtest` (beide standardmäßig `false`) |
| `updates.enabled` | `true` (Standard) prüft beim Start und danach etwa einmal täglich Release-Metadaten für Basalt und Strata bei GitHub; `false` schaltet die Prüfung aus |
| `updates.basalt` | `true` (Standard) bietet Basalt-Updates an (Prüfung + Knopf); `false` schaltet nur den Basalt-Teil ab, Strata bleibt. Verbirgt nur die Update-Funktion – es macht locAIdash **nicht** kompatibel mit der Basalt-Desktop-App |
| `history` | `interval_s` (Standard 30) und `hours` (Standard 6) für die Grafiken; `price_ct_kwh` = Strompreis in Cent je kWh (Standard 0 = nur kWh, keine Kosten); `base_w` = fester Zuschlag in Watt für den nicht gemessenen Rest des PCs (Standard 0 = kein Zuschlag, höchstens 1000) |
| `alerts` | Grenzwerte für Warnungen: `ram_pct` (92), `vram_pct` (97), `gpu_temp_c` (85); 0 schaltet die jeweilige Warnung aus. `hold_s` (60) = so lange muss der Wert anhalten |
| `vram_overhead_mib` | Wird für die VRAM-Schätzung zur Dateigröße addiert (Standard 1500) |
| `vram_estimates_mib` | Optionale feste VRAM-Schätzungen pro Modelldatei |
| `backup` | `script`, `args` und `target_dir` deines eigenen Sicherungsskripts oder der Vorlage `templates/backup/backup.ps1` (optional); `options` ordnet die Haken des Sicherungs-Dialogs den Schaltern deines Skripts zu (`basalt_all`, `qwen_skip`, `wsl`) |
| `backup.selectable` | `false` (Standard). Bei `true` lassen sich Sicherungsteile auswählen: Dein Skript antwortet auf `-Liste` mit einer JSON-Zeile `{"items":[{"id","group","label","bytes","default"}],"free_bytes":int\|null}` und sichert nur die gewählten Teile über `-Auswahl id1,id2` |
| `backup.restore_script` | **Experimentell** (Datenbanken und Einstellungen an ihren echten Orten sind noch nicht getestet; vorher eigene Kopie der Daten anlegen und mit dem Probelauf beginnen). Optionaler Pfad zu deinem eigenen Wiederherstellungsskript oder zur Vorlage `templates/backup/restore.ps1`; leer (Standard) = kein Eintrag. Wenn gesetzt, zeigt das ⚙-Menü *Aus Sicherung wiederherstellen* – nur direkt am PC (Admin, 127.0.0.1): Das Dashboard öffnet dein interaktives Skript in einem neuen Konsolenfenster, als *Probelauf* oder als *Wiederherstellen* (mit `-Echt`). Es stellt niemals selbst etwas wieder her |
| `dry_run` | `true` = Testmodus, nichts wird gestartet oder gestoppt (siehe [Einrichtung](setup.md#testmodus-trockenlauf)) |
| `sources` | `order` und `disabled` (Liste von Quellen-IDs), normalerweise über die Seite *Quellen* gesetzt |
| `paths.basalt_models_dir` | Basalt-Modellordner (Standard `<basalt_root>\models`) |
| `paths.strata_cmd` | Pfad zu `strata.cmd` für die Strata-Update-Aktion des Dashboards (Standard `%LOCALAPPDATA%\Strata\terminal\current\bin\strata.cmd`); das optionale Startskript verwendet stattdessen `strata_cmd` in seiner benachbarten `strata.config.json` |
| `paths.strata_start` | Optionales Startskript für Strata mit Modellauswahl (Vorlage `templates/strata/Strata-start.ps1`, Konfiguration über `strata.config.json` daneben); leer = Strata startet über die App wie bisher. Nutzt du eine eigene Kopie, ersetze sie durch die neue Vorlage (vorher sichern): Die neue nimmt die Auswahl *Nachdenken* an und gibt Vision, Parallel, Kv und Mtp weiter |
| `paths.strata_setup` | Optionaler Pfad zu Stratas `setup.py` für die automatische Modell-Erkennung (Standard: das neueste Versionsverzeichnis unter `%LOCALAPPDATA%\Strata\components\control`); wird nur als Text gelesen, nie ausgeführt |
| `strata_models` | Optionale Modellliste für die Strata-Karte: `id`, `label`, `family`, `model`, optional `context` und `est_mib` (positive MiB-Überschreibung für die VRAM-Schätzung). `family`, `model` und `context` erreichen das Startskript; `est_mib` nur das Dashboard. Konfigurierte Einträge gewinnen immer gegenüber den automatisch erkannten Modellen (siehe [Engines und Dienste](services.md)) |
| `paths.opencode_desktop` | Pfad zur OpenCode-Desktop-App `OpenCode.exe` (Standard: `%LOCALAPPDATA%\Programs\ai.opencode.desktop\OpenCode.exe`) |
| `tiles` | Eigene Status-Kacheln (experimentell): Liste mit `id`, `type` (`http`, `tcp`, `service`, `process`), `name`, `target`, optional `expect`; normalerweise über die Seite *Quellen* gesetzt |
| `engine_exclusive` | `true` (Standard) = nur eine Engine hält ein Modell; `false` = Sperre aus, VRAM-Prüfung warnt nur. Änderbar auf dem Hauptbildschirm oder der Seite *Quellen* durch einen Admin (auch am Phone) |
| `engines` | Hinzugefügte KI-Engines (experimentell): Liste mit `id`, `type` (`ollama`, `llamaswap`, `lmstudio`, `llamacpp`, `openai`), `name`, `base_url` (`http://127.0.0.1:<Port>`), optional `api_key_file`; normalerweise über die Seite *Quellen* gesetzt |
| `ui.hide` | Auszublendende Dashboard-Bereiche: `steuerung`, `chat`, `opencode`, `benchmark`, `history`; leer (Standard) = alles sichtbar. Normalerweise über die Seite *Quellen* (Karte *Bereiche*) durch einen Admin gesetzt; Hero und Meldungsleiste bleiben immer sichtbar |

Hinweise:

- Viele Schlüssel setzt man besser über die Seite *Quellen* statt von Hand
  ([Quellen (Einstellungsseite)](dashboard.md#quellen-einstellungsseite)); dort
  wird vor jedem Schreiben auf `config.json` eine Sicherung angelegt.
- Funktionsspezifische Schlüssel stehen bei der Funktion: der Chat
  (`chat.whisper`, `chat.family`, `chat.vision_models`) auf der Seite
  [Chat](chat.md), die Bibliothek (`chat.rag`, `chat.ocr`) auf der Seite
  [Bibliothek](library.md) und die Engines-/Dienst-Schlüssel (`wsl`,
  `opencode_pc`, `engine_exclusive`) auf der Seite
  [Engines und Dienste](services.md).
- Testmodus: `"dry_run": true` — siehe [Einrichtung](setup.md#testmodus-trockenlauf).