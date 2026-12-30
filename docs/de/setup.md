# Einrichtung

Verwandte Seiten: [Konfiguration](configuration.md) · [Sicherheit](security.md) ·
[Phone und Zugang](access.md)

## Voraussetzungen

- Windows 10 oder 11
- Python 3.10+ (nur Standardbibliothek — keine pip-Pakete)
- NVIDIA-Treiber (`nvidia-smi`) für die GPU-Werte
- Die Hilfsskripte für die Dienste-Knöpfe des Dashboards — sie liegen als Vorlagen in `templates/` und werden **nicht
  automatisch installiert**: du oder ein KI-Assistent kopieren sie in die in `config.json` (`paths`) hinterlegten Ordner
  (siehe [Umfang, WSL-Modul und Skript-Vorlagen](#umfang-wsl-modul-und-skript-vorlagen))
- `openssl` zum Erzeugen der Zertifikate (liegt [Git for Windows](https://git-scm.com/download/win) bei)

## Einrichtung

1. `config.example.json` nach `config.json` kopieren und Pfade, Subnetz,
   Host-Adressen und Links anpassen. In `allowed_networks` dein echtes LAN-
   oder VPN-Subnetz eintragen, in `allowed_hosts` die Adressen, die du im
   Browser eintippst (zum Beispiel `192.168.1.10` oder `my-pc`). Alle Schlüssel:
   [Konfiguration](configuration.md).
2. Eine Passwortdatei anlegen (mindestens 24 Zeichen) **außerhalb** dieses
   Ordners und `password_file` darauf zeigen lassen. Das Passwort gehört nicht
   in `config.json` und nicht in dieses Repository.
3. Zertifikat erzeugen (PowerShell):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\make-cert.ps1
   ```

4. Den Port in der Windows-Firewall nur für dein LAN zulassen. Dieses Skript
   **einmalig als Administrator** ausführen:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\firewall-locaidash.ps1
   ```

   Details: [Firewall](security.md#firewall).
5. locAIdash starten und die lokale Seite öffnen:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Das Phone koppeln (siehe [Geräte koppeln](access.md#geräte-koppeln)). Das
   Phone erhält einen eigenen Schlüssel und meldet sich ohne Passwort an. Um die
   Browser-Warnung zu entfernen, installiere die öffentliche CA auf dem Phone
   (siehe [HTTPS](security.md#https)).
7. Optional: locAIdash bei der Anmeldung automatisch starten:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

`config.json`, `data/` (Gerätespeicher und TLS-Schlüssel) und `logs/` werden von
Git ignoriert.

## Umfang, WSL-Modul und Skript-Vorlagen

Der Kern ist nur Windows: Basalt, Strata, Open WebUI, SearXNG und OpenCode Phone. WSL (Odysseus, WSL Ollama) ist ein optionales
Modul und standardmäßig aus: Mit `"wsl": {"enabled": true}` in `config.json` erscheinen die WSL-Statuszeilen und WSL wird
bei AI Full Stop mit gestoppt.

**Die Dienste-Skripte werden nicht automatisch installiert.** Neutrale Vorlagen liegen im Repo, aber du oder ein
KI-Assistent (siehe [Installation mit KI-Assistent](#installation-mit-ki-assistent)) musst sie in die Ordner
kopieren, in denen das Dashboard sie sucht. Vorhandene Skripte werden nicht still überschrieben; vor einer
Ersetzung durch eine Vorlage ist eine Sicherung erforderlich:

| Dienst | Vorlage im Repo | Wo locAIdash sie auf dem Rechner des Anwenders erwartet |
| --- | --- | --- |
| OpenCode Phone | `templates/opencode/OpenCode-Server-start.ps1`, `OpenCode-Server-stop.ps1` | `paths.tools_dir` |
| SearXNG | `templates/searxng/SearXNG-start.ps1`, `SearXNG-stop.ps1` | `paths.tools_dir` |
| Strata (Stopp; optionaler Start) | `templates/strata/Strata-stop.ps1`, `templates/strata/Strata-start.ps1` | `paths.tools_dir` für den Stopp; das optionale Startskript liegt unter dem Pfad aus `paths.strata_start` |
| Open WebUI | `templates/open-webui/start-owui.ps1`, `stop-owui.ps1` | `paths.owui_dir` |
| Basalt (Modell-Helfer) | `templates/basalt/basalt-model.py` | `paths.basalt_root` |
| Sicherung und Wiederherstellung (optional, Wiederherstellung experimentell) | `templates/backup/` (ganzer Ordner) | beliebiger fester Ordner; die Pfade kommen in `backup.script` und `backup.restore_script` |

Jeder Vorlagen-Ordner hat auch eine `*.config.example.json`: nur kopieren als `*.config.json` neben dem Skript, wenn
die Standardwerte nicht passen. Die OpenCode-Vorlage nimmt Engine und Modell automatisch vom laufenden Modell
(Basalt zuerst – ohne API-Schlüssel; sonst die neueste Strata-Instanz-Datei) und zeigt den Strata-Schlüssel nie an,
er lebt nur als Umgebungsvariable des Servers. Läuft gar kein Modell, verweigert der Start (Exit-Code 7) mit einer
klaren Meldung. Schalter dazu: `basalt_pickup` und `basalt_helper` (Modell-Anmeldung über `basalt-model.py
ensure-opencode`), analog zu `strata_pickup`.
Ein Button, dessen Skript fehlt, meldet das sofort und verweist auf `templates/`. Wer ohne KI-Assistent einrichtet,
bearbeitet `config.json` selbst (siehe `config.example.json`); der Assistent erkennt gängige Pfade zuerst und fragt
nur den Rest.

**Vorlage für Sicherung und Wiederherstellung.** `templates/backup/` enthält ein neutrales Sicherungsskript und ein
**experimentelles** Wiederherstellungsskript (nur Python-Standardbibliothek, keine weiteren Programme):

1. Den ganzen Ordner an einen festen Platz kopieren, `backup.config.example.json` als `backup.config.json` kopieren und
   darin die eigenen Ordner und das Ziel eintragen.
2. In `config.json` `backup.script`, `backup.target_dir` und `backup.selectable: true` setzen, dazu
   `backup.restore_script`, wenn der Eintrag zum Wiederherstellen erscheinen soll.
3. Im ⚙-Menü eine Sicherung starten und das Ergebnis lesen.
4. Vor dem ersten echten Wiederherstellen eine eigene, getrennte Kopie der Daten anlegen und dann den **Probelauf**
   wählen. Er schreibt nichts und zeigt, welche Dateien neu, geändert oder gleich sind.

<p align="center">
  <img src="../../docs/screenshots/backup-dialog.png" alt="Sicherungsdialog mit den wählbaren Teilen und ihren Größen" width="360">
</p>
<p align="center">
  <sub><b>Sicherungsdialog</b> — Teile wählen und die Größe mit dem freien Platz vergleichen (Bild auf Englisch)</sub>
</p>

Der Dialog nennt den Teil mit den Einstellungen immer *Einstellungen und Schlüssel*. Diese Vorlage lässt bekannte
Schlüsseldateien aus; ein eigenes Skript kann sie enthalten.

Die Fragen im Fenster zum Wiederherstellen sind auf Englisch:

| Frage im Fenster | Antwort |
| --- | --- |
| `Which parts? …` | Nummern mit Komma, zum Beispiel `1,3`; `a` für alle; nur Enter beendet, ohne etwas zu tun |
| `Type RESTORE to continue` | `RESTORE` in Großbuchstaben startet das echte Wiederherstellen, alles andere bricht ab |
| `Press Enter to check again, or q to stop` | Das genannte Programm schließen und Enter drücken, oder mit `q` abbrechen |
| `Type "closed" to continue, or q to stop` | Prüfen, dass Open WebUI beendet ist, dann `closed` eintippen |

Vor jedem Überschreiben kommt eine Kopie der vorhandenen Datei in den Ordner `pre-restore` im Sicherungsziel. Eigene
Dateien werden nie gelöscht.

Die Sicherung ist **nicht verschlüsselt**. Bekannte Schlüssel- und Passwortdateien werden am Namen erkannt, ausgelassen
und im Protokoll genannt. Chats in Datenbanken oder Zugangsdaten in Einstellungsdateien können trotzdem enthalten sein:
Bewahre sie auf einem Laufwerk auf, dem du vertraust. Das Wiederherstellen wurde mit Beispieldaten getestet, Datenbanken
und Einstellungen an ihren echten Orten noch nicht. Einzelheiten: [README der Vorlage](../../templates/backup/README.md)
(Englisch).

## Installation mit KI-Assistent

Du willst die Einrichtung nicht von Hand machen? Lass sie von einem KI-Coding-Assistenten (OpenCode,
Claude Code, Codex und ähnlichen) zusammen mit dir erledigen. [`AGENTS.md`](../../AGENTS.md) ist für solche
Assistenten geschrieben: Die Datei führt auch Nicht-Techniker Schritt für Schritt durch Voraussetzungen,
`config.json`, Passwortdatei, Zertifikat (und die CA-Installation auf dem Phone über `/ca.crt`), die
Open-WebUI-Skripte, den ersten Start, das Koppeln von Geräten (Familiengeräte bekommen die Rolle *Familie*)
und die Fehlersuche. Öffne den locAIdash-Ordner in deinem Assistenten und sag ihm, er soll "locAIdash nach
AGENTS.md installieren".

Die Anleitung enthält harte Regeln für den Assistenten: Er macht nichts aus dem Internet erreichbar und leitet
keinen Port weiter, gibt nie Passwörter oder Schlüssel aus, sichert Dateien vor jeder Änderung und fragt dich,
bevor er die Firewall (`firewall-locaidash.ps1`) anfasst, den Autostart (`install-autostart.ps1`) einrichtet
oder etwas löscht.

**Open-WebUI-Vorlagen.** In [`templates/open-webui/`](../../templates/open-webui/) liegen neutrale Start- und
Stopp-Skripte (`start-owui.ps1`, `stop-owui.ps1`, `owui.config.example.json`), die die Open-WebUI-Knöpfe des
Dashboards benutzen. Kopiere sie in deinen Open-WebUI-Ordner (`paths.owui_dir`). Sie brauchen keine Konsole und
fragen nichts ab, starten `open-webui.exe serve` im Hintergrund mit sauberer Python-Umgebung, schreiben Logs und
eine PID-Datei, warten auf Port und `/health` und melden eindeutige Exit-Codes. Fehlt das Skript, sagt das
Dashboard es sofort und verweist auf die Vorlagen; stürzt es ab, zeigt der Knopf den Exit-Code und die letzten
Logzeilen, statt drei Minuten zu warten. Siehe die [Vorlagen-README](../../templates/open-webui/README.md).

## Starten und Stoppen

```powershell
.\start-locaidash.ps1          # im Hintergrund starten (pythonw, kein Fenster)
.\start-locaidash.ps1 -Browser # starten und https://127.0.0.1:<Port>/ öffnen
.\stop-locaidash.ps1           # nur diesen locAIdash-Prozess beenden
```

`start-locaidash.ps1` liest Port, TLS-Einstellung und Python-Pfad aus
`config.json`. Ist der Port schon belegt, bleibt der laufende Prozess unberührt;
mit `-Browser` wird nur der Browser geöffnet.

## Testmodus (Trockenlauf)

Mit `"dry_run": true` in `config.json` startet oder stoppt locAIdash nichts. Jede
Aktion, der Speed-Test und die Sicherung melden nur, was sie tun würden, samt den
genauen, fest hinterlegten Befehlen. Praktisch zum Ausprobieren oder zum Testen
von Änderungen.