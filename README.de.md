<p align="center">
  <img src="docs/logo.jpg" alt="locAIdash Logo" width="220">
</p>

# locAIdash

> [!WARNING]
> locAIdash ist für **Basalt und Strata** gebaut und getestet. Die zusätzlichen
> Engine-Typen (Ollama, llama.cpp / llama-swap, LM Studio, OpenAI-kompatibel),
> eigene Status-Kacheln, die lokale Bibliothek (RAG) und die abschaltbare Sperre
> „nur eine Engine" sind **experimentell und noch nicht ausreichend getestet**.
>
> **Basalt Desktop wird nicht unterstützt.** Wenn du es nutzt, schalte auf der
> Seite *Quellen* den Punkt *Basalt-Update anbieten* aus (`updates.basalt`). Das
> verbirgt nur die Update-Funktion und macht locAIdash nicht mit Basalt Desktop
> kompatibel.
>
> **Das Wiederherstellen aus einer Sicherung ist experimentell.** Lege vorher
> eine eigene, getrennte Kopie deiner Daten an, beginne mit dem Probelauf und
> nutze es nur direkt am PC. Datenbanken und Einstellungen an ihren echten Orten
> sind nicht getestet. Siehe [Einrichtung](docs/de/setup.md#umfang-wsl-modul-und-skript-vorlagen).

<p align="center">
  <a href="https://ko-fi.com/topse"><img src="docs/badges/kofi-banner.svg" alt="Spendiere Topse einen Kaffee auf Ko-fi" width="223"></a>
</p>

[English](README.md) · **Deutsch**

Ein kleines, selbst gehostetes Steuerungs-Panel für einen Windows-PC, der lokale
AI-Engines (Basalt, Strata) und Dienste (Open WebUI, SearXNG, OpenCode) ausführt.
Für Phone und Desktop, dunkle Oberfläche, auf Deutsch und Englisch.

> **Der einfachste Weg zur Einrichtung:** Lass ein KI-Coding-Tool (OpenCode,
> Claude Code, Codex und ähnliche) die Installation für dich machen. Dieses
> Repository bringt eigene Schritt-für-Schritt-Anweisungen für KI-Agenten mit
> ([AGENTS.md](AGENTS.md)) — der Agent arbeitet die Checkliste ab, fragt vor
> jeder Änderung an deinem System nach und zeigt Geheimnisse nie im Klartext.
> Details: [Einrichtung](docs/de/setup.md#installation-mit-ki-assistent).

> **Nur fürs Heimnetz.** locAIdash kann Dienste starten und stoppen und den PC
> herunterfahren. Niemals ins Internet stellen und niemals den Port am Router
> freigeben (zum Beispiel in der Fritz!Box/MyFritz-App oder per UPnP-Portfreigabe).
> Von unterwegs nur über das eigene VPN erreichen.

> **Nutzung auf eigene Gefahr.** Der Autor haftet nicht für Schäden, die durch
> die Nutzung dieser Software entstehen. Rechtliche Details: Abschnitt
> [Haftung](#haftung) unter „Lizenz".

## Datenschutz

<p align="center">
  <img src="docs/badges/privacy-de.svg" alt="standardmäßig lokal">
  <img src="docs/badges/account-de.svg" alt="kein Konto">
  <img src="docs/badges/telemetry-de.svg" alt="keine Telemetrie">
  <img src="docs/badges/network-de.svg" alt="nur LAN/VPN">
  <img src="docs/badges/license.svg" alt="AGPL-3.0">
</p>

- **Standardmäßig lokal.** Dashboard und KI-Engines laufen auf deinem eigenen PC.
  Kein Konto, keine Registrierung, kein Cloud-Dienst.
- **Keine Telemetrie, kein Tracking.** Es werden keine Analyse-, Nutzungs- oder Absturzdaten
  an den Entwickler oder an Dritte gesendet. Die ausgehenden HTTP-Anfragen gehen an lokale
  Dienste auf `127.0.0.1` (deine KI-Engines und Tools). Internet-Zugriffe sind auf klar
  gekennzeichnete Funktionen beschränkt: Die Websuche des Chats darf die Volltexte ihrer
  Treffer laden, und der Knopf „Link laden" in der Bibliothek lädt eine Seite, deren Adresse
  du eingibst (siehe [Chat](docs/de/chat.md) und [Bibliothek](docs/de/library.md)). Bei
  `updates.enabled` (Standard `true`) fragt eine Prüfung außerdem bei GitHub
  Release-Metadaten für Basalt und Strata ab: beim Start und danach etwa einmal
  täglich, solange locAIdash läuft; dort werden keine Chat-, Bibliotheks-,
  Geräte- oder Einstellungsdaten gesendet. Der Strata-Knopf „Aktualisieren" startet
  `strata update` von Strata selbst und lädt die neue Version aus dem Internet herunter;
  der Basalt-Knopf „Aktualisieren“ lädt das offizielle Windows-Archiv der GitHub-
  Veröffentlichung herunter (Größe und SHA-256-Prüfsumme werden geprüft) und kann
  danach `uv sync` laufen lassen, das Python-Pakete von PyPI lädt; das optionale
  Strata-Startskript kann außerdem ein fehlendes Modell laden
  (`strata launch --yes`). Der Tab OpenCode spricht nur mit OpenCode auf deinem PC; OpenCode
  selbst verbindet sich mit dem Anbieter des dort gewählten Modells. Die Seite selbst lädt keine Schriften, Skripte
  oder Bilder aus dem Internet. Links in der Oberfläche (zum Beispiel zu Open WebUI) werden
  nur geöffnet, wenn du sie antippst.
- **Nur LAN/VPN.** Erreichbar nur aus den Netzen, die du in `config.json` erlaubst.
- **Deine Daten bleiben auf deinem PC.** Gerätekopplungen, Protokolle, Einstellungen, eigene Links, der Messwert-Verlauf und
  Speed-Test-Ergebnisse liegen in
  `data/`, `logs/` und `config.json` (dazu die Passwortdatei, die du wählst). Protokolle können die
  IP-Adressen und Bezeichnungen deiner eigenen Geräte enthalten; sie verlassen den PC nicht.
- **Du behältst die Kontrolle.** Es werden keine personenbezogenen Daten an den Entwickler
  gesendet. Bei Internet-Funktionen erhält der jeweilige Anbieter die für diese Anfrage
  erforderlichen Daten (Datenschutz durch Technikgestaltung).

> Hinweis, keine Rechtsberatung: Bei rein privater Nutzung zu Hause greift in der Regel die
> Haushaltsausnahme der DSGVO (Art. 2 Abs. 2 lit. c). Wenn du locAIdash geschäftlich einsetzt oder
> anderen Personen Zugang gibst, prüfe deine eigenen Pflichten. Dieses README erhebt keinen
> Konformitätsanspruch. Die Bilder in diesem README liegen im Repository; der Ko-fi-Link öffnet
> sich nur, wenn du ihn anklickst.

## Screenshots

Das Desktop-Dashboard mit dem Tab *Steuerung*: Engine-Sperre, Modellwahl und
Dienste. Die linke Spalte (Ringe, aktuelles Modell, laufende Dienste,
System-Block) bleibt auf jedem Tab sichtbar, ebenso die Meldungsleiste ganz
unten. AI Full Stop und die Energie-Aktionen sieht nur der Admin; die Sicherung
sitzt im ⚙-Menü, mit einem optionalen, experimentellen Eintrag (`backup.restore_script`), der dein
eigenes Wiederherstellungsskript nur direkt am PC öffnet. Die Oberfläche ist
zweisprachig, umgeschaltet wird im ⚙-Menü.
Die Screenshots zeigen die echte Oberfläche auf Englisch mit Beispieldaten, im
Farbschema *Neon*. Weitere Bilder (Steuerung, Chat, Benchmark, Verlauf, Protokoll) stehen
auf den passenden Themenseiten unten.

<p align="center">
  <img src="docs/screenshots/desktop.png" alt="locAIdash Desktop-Dashboard, Tab Steuerung" width="900">
</p>

Auf dem Phone: das Dashboard und der Koppel-Code. Darunter die Gerätefreigabe am PC:

<p align="center">
  <img src="docs/screenshots/phone.png" alt="locAIdash auf dem Phone" width="360">
  &nbsp;
  <img src="docs/screenshots/pair.png" alt="Koppel-Code auf dem Phone" width="360">
</p>

<p align="center">
  <img src="docs/screenshots/devices.png" alt="Gerätefreigabe am PC" width="700">
</p>

## OpenCode

Im Tab **OpenCode** setzt du die Programmier-Sitzungen deines PCs am Phone oder Tablet fort,
zu Hause oder über dein eigenes VPN. locAIdash nutzt dafür den Hintergrunddienst von OpenCode
auf dem PC. Das OpenCode-Programm muss nicht offen sein. Läuft der Dienst nicht, bietet der
Tab einen Start-Knopf an.

<p align="center">
  <img src="docs/screenshots/opencode.png" alt="Tab OpenCode am PC: eine Sitzung mit einer wartenden Freigabe" width="620">
  &nbsp;
  <img src="docs/screenshots/opencode-phone.png" alt="OpenCode-Sitzung am Phone im Vollbild mit offener Modellwahl" width="260">
</p>

- **Sitzungen und Chat:** eine Sitzung öffnen oder in einem bekannten Projektordner neu
  anlegen, Nachrichten senden, eine laufende Antwort abbrechen und auf Vollbild umschalten.
- **Wer gerade arbeitet:** Eine Zeile über der Eingabe zeigt, ob die Sitzung bereit ist, auf
  deine Antwort wartet oder arbeitet: das Modell, der aktuelle Schritt und die Zeit, dazu
  laufende Helfer.
- **Bilder:** Der Knopf **+** hängt bis zu vier Fotos oder Bildschirmfotos an; große verkleinert
  der Browser. Einfügen aus der Zwischenablage geht auch. Das gewählte Modell muss Bilder lesen
  können.
- **Freigaben:** Fragt OpenCode um Erlaubnis, siehst du, was es tun will, und erlaubst es
  einmal oder lehnst es ab. Ein „Immer erlauben“ gibt es nicht. Auch Formulare lassen sich
  beantworten.
- **Modell pro Sitzung:** Modell und Stufe für eine einzelne Sitzung wechseln. Ein lokales
  Modell muss auf dem PC schon laufen.

> **Gut zu wissen.** OpenCode kann auf deinem PC Dateien ändern und Befehle ausführen. Der Tab
> ist deshalb **nur für Admin-Geräte** da, Familiengeräte sehen ihn nie. Deine Nachrichten
> gehen an das Modell, das in der Sitzung gewählt ist: Bei einem lokalen Modell bleiben sie
> auf dem PC, bei einem Cloud-Modell sendet OpenCode sie an dessen Anbieter.

Du brauchst dafür die installierte Desktop-App von OpenCode; getestet mit OpenCode 2.7.
Details: [Dashboard](docs/de/dashboard.md#opencode).

## Funktionen

Das Dashboard startet mit einem **Kopfbereich**, der auf jedem Tab sichtbar
bleibt: die Leistungs-Ringe mit GPU-Temperatur und Aufnahme, das aktuelle
Modell und eine Leiste der laufenden Dienste. Daneben (am Phone darunter) ordnen
**fünf Tabs** den Rest an — **Steuerung (Engines + Dienste) · Chat · OpenCode ·
Benchmark · Verlauf + Protokoll**. Der System-Block links (nur Admin) bündelt AI Full Stop
und die Energie-Aktionen und lässt sich einklappen; die Sicherung sitzt im
⚙-Menü. Eine schmale Meldungsleiste am unteren Rand jeder Ansicht sammelt
Ergebnisse und Fehler. Jeder Bereich hat eine eigene Seite:

- **[Dashboard](docs/de/dashboard.md)** — Live-Ringe (VRAM + RAM), GPU- und
  CPU-Last, Temperatur und Aufnahme, Zustand der Festplatten, Verlaufs-Graphen bis 30 Tage
  mit Stromverbrauch und Dienste-Ausfällen, Speed-Test und Modellvergleich, Protokollansicht;
  dazu eigene Links, eigene Status-Kacheln (experimentell) und die Einstellungsseite *Quellen*.
- **[OpenCode](docs/de/dashboard.md#opencode)** — die OpenCode-Sitzungen deines PCs lesen
  und fortsetzen, siehe [oben](#opencode).
- **[Engines und Dienste](docs/de/services.md)** — Basalt- und Strata-
  Modellverwaltung mit der Ein-Modell-Sperre, optionaler Strata-Modellwahl und
  optionalem Startskript, hinzugefügte KI-Engines (experimentell), die
  Open-WebUI-/SearXNG-/OpenCode-Knöpfe mit Fail-fast-Meldung, AI Full Stop,
  Energie und Sicherung.
- **[Chat](docs/de/chat.md)** — nativer Chat mit Streaming, Websuche (sie darf
  die Volltexte ihrer Treffer aus dem Internet laden), Anhängen, Spracheingabe,
  Memory, Autocomplete und Modi.
- **[Bibliothek](docs/de/library.md)** — große Dokumente und ganze Ordner mit
  lokaler Suche (RAG), optionaler Texterkennung (OCR) für Fotos und Scans;
  ihr Knopf „Link laden" lädt auf Anfrage eine Seite aus dem Internet.
- **[Phone und Zugang](docs/de/access.md)** — Geräte-Kopplung (6-stelliger Code
  oder QR), Rollen (Admin/Familie) und die PWA-Installation.
- **[Sicherheit](docs/de/security.md)** — Sicherheitsmodell, HTTPS und das
  Phone-Zertifikat, Firewall, Passwort und Sperre, CSRF.
- **[Einrichtung](docs/de/setup.md)** — Voraussetzungen, die Schritt-für-Schritt-
  Einrichtung, Umfang und Skript-Vorlagen, die Installation mit KI-Assistent,
  Starten und Stoppen, Testmodus.
- **[Konfiguration](docs/de/configuration.md)** — die `config.json`-Schlüssel.

## Schnellstart

Der kurze Weg; die ganzen Details und der Weg mit dem KI-Assistenten stehen in
der [Einrichtung](docs/de/setup.md).

1. `config.example.json` nach `config.json` kopieren und Pfade, Subnetz,
   Host-Adressen und Links anpassen ([Konfiguration](docs/de/configuration.md)).
2. Eine Passwortdatei anlegen (mindestens 24 Zeichen) **außerhalb** dieses
   Ordners und `password_file` darauf zeigen lassen.
3. Zertifikat erzeugen (PowerShell):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\make-cert.ps1
   ```

4. Den Port in der Windows-Firewall nur für dein LAN zulassen — dieses Skript
   **einmalig als Administrator** ausführen:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\firewall-locaidash.ps1
   ```

5. locAIdash starten und die lokale Seite öffnen:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Das Phone koppeln (siehe [Phone und Zugang](docs/de/access.md)) und auf dem
   Phone das Zertifikat installieren, damit die Browser-Warnung entfällt (siehe
   [Sicherheit](docs/de/security.md)).
7. Optional: locAIdash bei der Anmeldung automatisch starten:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

`config.json`, `data/` (Gerätespeicher und TLS-Schlüssel) und `logs/` werden von
Git ignoriert.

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

Die Zusammensetzung des Projekts und Hinweise zu Dritten (kein mitgelieferter
Fremdcode, eine mitgelieferte Schrift unter der SIL Open Font License, Lizenzen
der optionalen Integrationen) stehen in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Haftung
Die Software wird „wie sie ist" bereitgestellt. Die Haftung ist ausgeschlossen,
soweit gesetzlich zulässig; unberührt bleibt die Haftung für Vorsatz, grobe
Fahrlässigkeit, Verletzung von Leben, Körper oder Gesundheit sowie nach zwingendem
Recht (z. B. Produkthaftungsgesetz). locAIdash kann Dienste starten/stoppen und den
PC herunterfahren; Windows-Einstellungen ändern nur die Skripte, die du selbst
ausführst (`firewall-locaidash.ps1`, `install-autostart.ps1`). Lies sie vor der
Ausführung. Nutzung auf eigene Gefahr, nur im vertrauenswürdigen Heimnetz oder
hinter dem eigenen VPN.

### Hinweis zu KI-Unterstützung
Große Teile dieses Projekts (Code, Oberfläche, Tests und Dokumentation) sind mit
Hilfe verschiedener KI-Assistenten entstanden. Der Maintainer entscheidet, was
übernommen wird, prüft und testet die Änderungen und trägt die Verantwortung für
das Ergebnis. Das Logo ist eine eigene Idee des Maintainers und wurde nach seinen
Vorgaben mit einem KI-Bildgenerator erstellt (Created with Grok Bot).

### Marken
Basalt, Strata, Open WebUI, SearXNG, OpenCode, Ollama, llama.cpp, llama-swap,
LM Studio, OpenAI, Ko-fi, NVIDIA, AVM/Fritz!Box, GitHub u. a. sind Marken ihrer jeweiligen Inhaber und werden nur zur Beschreibung der
Kompatibilität genannt. Keine Verbindung zu oder Billigung durch diese Inhaber.
Siehe auch [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Fehler und Funktionswünsche

Dieses Projekt führt Topse allein: keine Code-Beiträge, keine Pull Requests,
keine Mitarbeiter. Fehler und Funktionswünsche gehören ins
[Issue-Board](https://github.com/Topse-/locaidash/issues).
Sicherheitslücken werden privat gemeldet — siehe [SECURITY.md](SECURITY.md).

## Unterstützung

[Spendiere Topse auf Ko-fi einen Kaffee](https://ko-fi.com/topse), wenn du die
Weiterentwicklung unterstützen möchtest (freiwillig; kein Anspruch auf
Funktionen, Support oder eine andere Lizenz).