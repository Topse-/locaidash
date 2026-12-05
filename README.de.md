<p align="center">
  <img src="docs/logo.jpg" alt="locAIdash Logo" width="220">
</p>

# locAIdash

<p align="center">
  <a href="https://ko-fi.com/topse"><img src="docs/badges/kofi-de.svg" alt="Spendiere Topse einen Kaffee auf Ko-fi"></a>
</p>

[English](README.md) · **Deutsch**

Ein kleines, selbst gehostetes Steuerungs-Panel für einen Windows-PC, der lokale
AI-Engines (Basalt, Strata) und Dienste (Open WebUI, SearXNG, OpenCode) ausführt.
Für Handy und Desktop, dunkle Oberfläche, auf Deutsch und Englisch.

> **Nur fürs Heimnetz.** locAIdash kann Dienste starten und stoppen und den PC
> herunterfahren. Niemals ins Internet stellen und niemals den Port am Router
> freigeben. Von unterwegs nur über das eigene VPN erreichen.

Wenn dir das Projekt hilft, kannst du [Topse auf Ko-fi einen Kaffee spendieren](https://ko-fi.com/topse).

## Datenschutz

<p align="center">
  <img src="docs/badges/privacy-de.svg" alt="100 % lokal">
  <img src="docs/badges/account-de.svg" alt="kein Konto">
  <img src="docs/badges/telemetry-de.svg" alt="keine Telemetrie">
  <img src="docs/badges/network-de.svg" alt="nur LAN/VPN">
  <img src="docs/badges/license.svg" alt="AGPL-3.0">
</p>

- **100 % lokal.** Alles läuft auf deinem eigenen PC. Kein Konto, keine Registrierung, kein Cloud-Dienst.
- **Keine Telemetrie, kein Tracking.** Keine Analyse-, Nutzungs- oder Absturzdaten. Die App sendet
  nichts an den Entwickler oder an Dritte. Ihre einzigen ausgehenden HTTP-Anfragen gehen an lokale
  Dienste auf `127.0.0.1` (deine KI-Engines und Tools); die Seite lädt keine Schriften, Skripte
  oder Bilder aus dem Internet. Links in der Oberfläche (zum Beispiel zu Open WebUI oder zum
  Router) werden nur geöffnet, wenn du sie antippst.
- **Nur LAN/VPN.** Erreichbar nur aus den Netzen, die du in `config.json` erlaubst.
- **Deine Daten bleiben auf deinem PC.** Gerätekopplungen, Protokolle und Einstellungen liegen in
  `data/`, `logs/` und `config.json` (dazu die Passwortdatei, die du wählst). Protokolle können die
  IP-Adressen und Bezeichnungen deiner eigenen Geräte enthalten; sie verlassen den PC nicht.
- Es werden keine personenbezogenen Daten an den Entwickler oder an Dritte gesendet; du behältst
  die Kontrolle über deine Daten (Datenschutz durch Technikgestaltung).

> Hinweis, keine Rechtsberatung: Bei rein privater Nutzung zu Hause greift in der Regel die
> Haushaltsausnahme der DSGVO (Art. 2 Abs. 2 lit. c). Wenn du locAIdash geschäftlich einsetzt oder
> anderen Personen Zugang gibst, prüfe deine eigenen Pflichten. Dieses README erhebt keinen
> Konformitätsanspruch. Die Bilder in diesem README liegen im Repository; der Ko-fi-Link öffnet
> sich nur, wenn du ihn anklickst.

## Inhalt

- [Datenschutz](#datenschutz)
- [Screenshots](#screenshots)
- [Funktionen](#funktionen)
- [Sicherheitsmodell](#sicherheitsmodell)
- [HTTPS](#https)
- [Voraussetzungen](#voraussetzungen)
- [Einrichtung](#einrichtung)
- [Starten und Stoppen](#starten-und-stoppen)
- [Firewall](#firewall)
- [Geräte koppeln](#geräte-koppeln)
- [Passwort und Sperre](#passwort-und-sperre)
- [CSRF und Browser-Schutz](#csrf-und-browser-schutz)
- [Ressourcenverbrauch](#ressourcenverbrauch)
- [Konfiguration](#konfiguration)
- [Lizenz](#lizenz)
- [Mitwirken und Sicherheit](#mitwirken-und-sicherheit)

## Screenshots

Desktop (Englisch) und Handy (Deutsch). Die Bilder sind eine Demo der Oberfläche
mit Platzhaltern (`your-pc`, `192.168.1.10`) — kein Live-System.

<p align="center">
  <img src="docs/screenshots/desktop.png" alt="locAIdash Desktop-Dashboard" width="900">
</p>

<p align="center">
  <img src="docs/screenshots/phone.png" alt="locAIdash auf dem Handy" width="360">
  &nbsp;
  <img src="docs/screenshots/pair.png" alt="Koppel-Code auf dem Handy" width="360">
</p>

<p align="center">
  <img src="docs/screenshots/devices.png" alt="Gerätefreigabe am PC" width="700">
</p>

## Funktionen

- Live-Leistung: Doppelringe für VRAM + RAM und GPU- + CPU-Last, GPU-Temperatur
  und Aufnahme (`nvidia-smi`) sowie Verlauf der GPU-Last. Werte werden nur
  abgefragt, solange eine Seite offen ist.
- AI-Engines: Basalt (Start / Modell wechseln / Stopp) und Strata (Start / Stopp)
  mit einer harten Sperre — nur eine Engine darf ein Modell im VRAM halten.
- Aktuell geladenes Modell mit Kontextgröße, dazu ein integrierter Speed-Test
  (tok/s) gegen den OpenAI-kompatiblen `/v1`-Endpunkt der aktiven Engine.
- Dienste: Open WebUI, SearXNG, OpenCode-Server.
- **AI Full Stop**: stoppt alle AI-Dienste (und WSL, falls es läuft) — zum Beispiel
  vor dem Spielen — und warnt, wenn danach noch VRAM belegt ist.
- Energie: Standby, Neustart und Herunterfahren (30 Sekunden Vorlauf,
  abbrechbar), jeweils mit Bestätigung.
- Nur-Lese-Status von WSL, Odysseus, WSL SearXNG und WSL Ollama (locAIdash startet
  WSL niemals selbst).
- Protokollansicht (Geheimnisse werden maskiert) und Schnell-Links.
- Handy: kompakte Übersicht mit aufklappbaren Abschnitten. Desktop: alles auf
  einem Bildschirm.

Bekannte Einschränkung: Rückmeldungen zu Aktionen vom Backend sind derzeit nur
auf Deutsch. Die übrige Oberfläche lässt sich jederzeit zwischen Deutsch und
Englisch umschalten.

## Sicherheitsmodell

locAIdash ist für ein vertrautes Heimnetz oder das eigene VPN gedacht, nicht für
das öffentliche Internet.

1. **Netzfilter** — nur Clients aus `allowed_networks` (Loopback plus dein
   LAN- oder VPN-Subnetz) werden angenommen. `allowed_hosts` lehnt unbekannte
   `Host`-Header ab (Schutz gegen DNS-Rebinding).
2. **Geräte-Kopplung** — ein neues Gerät (Handy, Laptop) muss **einmalig direkt
   am PC** freigegeben werden: Das Gerät zeigt einen 6-stelligen Code, du öffnest
   am PC selbst `https://127.0.0.1:<Port>/devices`, meldest dich an und gibst den
   passenden Code frei. Das Gerät erhält danach ein langes zufälliges Geräte-Token
   (HttpOnly, SameSite=Strict-Cookie); gespeichert wird in `data/devices.json` nur
   der SHA-256-Hash. Geräte lassen sich dort jederzeit sperren (ihre Sitzungen
   enden sofort). Freigaben sind nur von einer Loopback-Verbindung aus möglich.
3. **Passwort** — nach dem Koppeln folgt die Anmeldung mit Passwort (Vergleich
   in konstanter Zeit). 5 Fehlversuche von einer IP sperren diese IP für
   15 Minuten; 30 Fehlversuche insgesamt sperren alle nicht-lokalen Anmeldungen
   für 15 Minuten. Sitzungen nutzen HttpOnly-, SameSite=Strict- und
   Secure-Cookies und gelten standardmäßig 12 Stunden.
4. **CSRF** — jeder POST braucht ein CSRF-Token der Sitzung; Anmeldung und
   Kopplung nutzen ein Double-Submit-Token; POSTs von anderen Origins werden
   abgelehnt. Dazu kommt eine strenge Content-Security-Policy mit Script-Nonces.
5. **Nur feste Aktionen** — der Server führt eine feste Liste von Aktionen aus,
   niemals beliebige Befehle.
6. **Nur HTTPS** — es gibt keinen stillen Fallback auf unverschlüsseltes HTTP.
   Fehlen Zertifikat oder Schlüssel, startet locAIdash nicht.

## HTTPS

locAIdash spricht **HTTPS** (`tls.enabled` in `config.json`). `make-cert.ps1`
erzeugt eine kleine eigene CA (10 Jahre) und ein Serverzertifikat (825 Tage) mit
den SANs aus `allowed_hosts`, `tls.extra_san`, dem PC-Namen und `localhost`. Die
Schlüssel liegen in `data\tls\` (von Git ignoriert, nur für dein Windows-Konto
lesbar). Cookies werden als `Secure` markiert. Unverschlüsselte `http://`-Anfragen
an den Port werden nicht beantwortet.

Serverzertifikat etwa alle zwei Jahre erneuern (Handys bleiben dabei gültig):

```powershell
.\make-cert.ps1 -Renew
```

Anschließend locAIdash neu starten.

### Zertifikat auf dem Handy installieren (entfernt die Browser-Warnung)

`make-cert.ps1` legt das **öffentliche** CA-Zertifikat als `locaidash-cert.crt`
auf den Desktop (niemals den privaten Schlüssel). Diese Datei aufs Handy übertragen
(USB, Cloud-Speicher oder eine E-Mail an dich selbst — das öffentliche Zertifikat
ist kein Geheimnis).

Den von `make-cert.ps1` ausgegebenen SHA-256-Fingerabdruck mit dem auf dem Handy
angezeigten vergleichen, wenn du sichergehen willst, dass du die richtige Datei
installiert hast.

- **Android (Chrome, Edge, Samsung Internet):** Einstellungen → Sicherheit
  (und Datenschutz) → Weitere Sicherheits­einstellungen → Verschlüsselung und
  Anmeldedaten → *Zertifikat installieren* → *CA-Zertifikat* → *Trotzdem
  installieren* → `locaidash-cert.crt` wählen.
  Danach `https://<PC-IP>:<Port>` öffnen. Firefox für Android ignoriert
  Benutzerzertifikate standardmäßig.
- **iPhone / iPad (Safari):** Datei öffnen → *Profil geladen* → Einstellungen →
  *Geladenes Profil* → Installieren. Dann Einstellungen → Allgemein → Info →
  *Zertifikatsvertrauenseinstellungen* → volles Vertrauen für *locAIdash Local CA*
  aktivieren.
- **Windows-PC (optional):** `certutil -user -addstore Root locaidash-cert.crt`
  (Dialog bestätigen).

Ohne Installation des Zertifikats funktioniert alles trotzdem; der Browser zeigt
dann nur einmal pro Sitzung eine Warnung.

## Voraussetzungen

- Windows 10 oder 11
- Python 3.10+ (nur Standardbibliothek — keine pip-Pakete)
- NVIDIA-Treiber (`nvidia-smi`) für die GPU-Werte
- Die in `config.json` (`paths`) hinterlegten Hilfsskripte deiner eigenen Installation
- `openssl` zum Erzeugen der Zertifikate (liegt [Git for Windows](https://git-scm.com/download/win) bei)

## Einrichtung

1. `config.example.json` nach `config.json` kopieren und Pfade, Subnetz,
   Host-Adressen und Links anpassen. In `allowed_networks` dein echtes LAN-
   oder VPN-Subnetz eintragen, in `allowed_hosts` die Adressen, die du im
   Browser eintippst (zum Beispiel `192.168.1.10` oder `my-pc`).
2. Eine Passwortdatei anlegen (mindestens 16 Zeichen) **außerhalb** dieses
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

5. locAIdash starten und die lokale Seite öffnen:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Das Handy koppeln (siehe [Geräte koppeln](#geräte-koppeln)) und mit demselben
   Passwort anmelden.
7. Optional: locAIdash bei der Anmeldung automatisch starten:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

`config.json`, `data/` (Gerätespeicher und TLS-Schlüssel) und `logs/` werden von
Git ignoriert.

## Starten und Stoppen

```powershell
.\start-locaidash.ps1          # im Hintergrund starten (pythonw, kein Fenster)
.\start-locaidash.ps1 -Browser # starten und https://127.0.0.1:<Port>/ öffnen
.\stop-locaidash.ps1           # nur diesen locAIdash-Prozess beenden
```

`start-locaidash.ps1` liest Port, TLS-Einstellung und Python-Pfad aus
`config.json`. Ist der Port schon belegt, bleibt der laufende Prozess unberührt;
mit `-Browser` wird nur der Browser geöffnet.

## Firewall

`firewall-locaidash.ps1` muss als Administrator ausgeführt werden. Es startet
nicht von allein. Es legt eine eingehende TCP-Regel für den Port aus
`config.json` an, nur im Profil **Privat**, begrenzt auf die Nicht-Loopback-
Einträge in `allowed_networks`.

Diesen Port nicht am Router freigeben und die Regel nicht auf „Beliebig“ oder
das Profil Öffentlich umstellen.

## Geräte koppeln

1. Am Handy (im selben WLAN oder über das eigene VPN, zum Beispiel ein
   Fritzbox-VPN) `https://<PC-IP>:<Port>/` öffnen. Der Standard-Port ist `8098`.
2. *Zugang anfragen* tippen. Das Handy zeigt einen 6-stelligen Code.
3. Am PC `https://127.0.0.1:<Port>/devices` öffnen, anmelden und denselben Code
   freigeben. Du kannst dem Gerät einen Namen geben; später lässt es sich wieder
   sperren.
4. Das Handy wechselt automatisch zur Anmeldeseite. Dort dasselbe Passwort wie
   am Desktop eingeben.

Die Freigabe funktioniert nur von einer Loopback-Verbindung am PC, ein Gerät im
LAN kann sich also nicht selbst freigeben.

## Passwort und Sperre

Nach dem Koppeln braucht jeder Besuch weiterhin das Passwort (bis ein
Sitzungs-Cookie gesetzt ist). Ein langes Passwort verwenden (mindestens
16 Zeichen), gespeichert in der Datei, auf die `password_file` zeigt.

- 5 Fehlversuche von einer IP sperren diese IP für 15 Minuten.
- 30 Fehlversuche insgesamt sperren alle Anmeldungen, die nicht vom PC selbst
  kommen, für 15 Minuten.
- Sitzungen gelten 12 Stunden (`session_hours` in `config.json`).
- Cookies sind HttpOnly, SameSite=Strict und Secure.

## CSRF und Browser-Schutz

- Jeder zustandsändernde POST braucht ein CSRF-Token der Sitzung.
- Anmeldung und Kopplung nutzen ein Double-Submit-Token (`lcsrf`).
- POSTs von anderen Origins werden abgelehnt.
- Eine strenge Content-Security-Policy mit Script-Nonces pro Seite ist gesetzt.
- `allowed_hosts` schützt vor DNS-Rebinding.

## Ressourcenverbrauch

Der Server ist ein einzelner Python-Prozess (gestartet mit `pythonw`, ohne
Konsolenfenster). Er braucht typischerweise etwa **35 MB RAM**. Live-Werte
werden nur abgefragt, solange eine Browserseite offen ist.

## Konfiguration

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
| `tls.extra_san` | Zusätzliche DNS-Namen für das Zertifikat, zum Beispiel `my-pc` |

## Lizenz

locAIdash ist freie Software unter der
[GNU Affero General Public License v3.0 only](LICENSE) (SPDX: `AGPL-3.0-only`).
Es ist Open Source im Sinne der [Open Source Definition](https://opensource.org/osd).
Copyright (C) 2026 Topse-.

Du darfst es nutzen, untersuchen, ändern und weitergeben, auch kommerziell,
sofern du die AGPL einhältst. Insbesondere: Wenn du eine geänderte Version
betreibst und andere darüber über ein Netz mit ihr interagieren, musst du ihnen
den zugehörigen Quellcode anbieten (AGPL Abschnitt 13).

Eine andere Lizenzierung (zum Beispiel, wenn die AGPL in deiner Organisation
nicht passt) ist auf Anfrage möglich. Kontakt: **topse.projects [at] pm [dot] me**
(`[at]` durch `@`, `[dot]` durch `.` ersetzen). Bitte in der ersten Mail keine
vertraulichen Daten senden.

„locAIdash“ und das Logo dürfen nicht als Name oder Marke eines eigenen Produkts
verwendet werden. Geänderte Versionen dürfen nicht als Original ausgegeben werden.

### Haftung
Die Software wird „wie sie ist“ bereitgestellt. Die Haftung ist ausgeschlossen,
soweit gesetzlich zulässig; unberührt bleibt die Haftung für Vorsatz, grobe
Fahrlässigkeit, Verletzung von Leben, Körper oder Gesundheit sowie nach zwingendem
Recht (z. B. Produkthaftungsgesetz). locAIdash kann Dienste starten/stoppen und den
PC herunterfahren; Windows-Einstellungen ändern nur die Skripte, die du selbst
ausführst (`firewall-locaidash.ps1`, `install-autostart.ps1`). Lies sie vor der
Ausführung. Nutzung auf eigene Gefahr, nur im vertrauenswürdigen Heimnetz oder
hinter dem eigenen VPN.

### Hinweis zu KI-Unterstützung
Mit Unterstützung von Grok erstellt. Große Teile dieses Projekts wurden mit Hilfe
von KI-Assistenten (Grok / Cursor) geschrieben. Das Logo wurde mit einem
KI-Bildgenerator erstellt (Created with Grok). Der Code wurde vom Maintainer
geprüft und getestet.

### Marken
Basalt, Strata, Open WebUI, SearXNG, OpenCode, Ko-fi, NVIDIA, AVM/Fritz!Box, GitHub
u. a. sind Marken ihrer jeweiligen Inhaber und werden nur zur Beschreibung der
Kompatibilität genannt. Keine Verbindung zu oder Billigung durch diese Inhaber.
Siehe auch [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Mitwirken und Sicherheit
Siehe [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) und
[CHANGELOG.md](CHANGELOG.md) (englisch).

## Unterstützung

[Spendiere Topse auf Ko-fi einen Kaffee](https://ko-fi.com/topse), wenn du die
Weiterentwicklung unterstützen möchtest (freiwillig; kein Anspruch auf
Funktionen, Support oder eine andere Lizenz).
