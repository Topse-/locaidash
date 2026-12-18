<p align="center">
  <img src="docs/logo.jpg" alt="locAIdash Logo" width="220">
</p>

# locAIdash

> [!WARNING]
> locAIdash ist für **Basalt und Strata** gebaut und getestet. Die zusätzlichen
> Engine-Typen (Ollama, llama.cpp / llama-swap, LM Studio, OpenAI-kompatibel),
> eigene Status-Kacheln und die abschaltbare Sperre „nur eine Engine“ sind
> **experimentell und noch nicht ausreichend getestet**.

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
> Details: [Installation mit KI-Assistent](#installation-mit-ki-assistent).

> **Nur fürs Heimnetz.** locAIdash kann Dienste starten und stoppen und den PC
> herunterfahren. Niemals ins Internet stellen und niemals den Port am Router
> freigeben (zum Beispiel in der Fritz!Box/MyFritz-App oder per UPnP-Portfreigabe).
> Von unterwegs nur über das eigene VPN erreichen.

> **Nutzung auf eigene Gefahr.** Der Autor haftet nicht für Schäden, die durch
> die Nutzung dieser Software entstehen. Rechtliche Details: Abschnitt
> [Haftung](#haftung) unter „Lizenz".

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
  oder Bilder aus dem Internet. Links in der Oberfläche (zum Beispiel zu Open WebUI) werden
  nur geöffnet, wenn du sie antippst.
- **Nur LAN/VPN.** Erreichbar nur aus den Netzen, die du in `config.json` erlaubst.
- **Deine Daten bleiben auf deinem PC.** Gerätekopplungen, Protokolle, Einstellungen, der Messwert-Verlauf und
  Speed-Test-Ergebnisse liegen in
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
- [Chat](#chat)
- [Sicherheitsmodell](#sicherheitsmodell)
- [HTTPS](#https)
- [Voraussetzungen](#voraussetzungen)
- [Einrichtung](#einrichtung)
- [Umfang, WSL-Modul und Skript-Vorlagen](#umfang-wsl-modul-und-skript-vorlagen)
- [Installation mit KI-Assistent](#installation-mit-ki-assistent)
- [Starten und Stoppen](#starten-und-stoppen)
- [Firewall](#firewall)
- [Geräte koppeln](#geräte-koppeln)
- [Rollen](#rollen)
- [Quellen (Einstellungsseite)](#quellen-einstellungsseite)
- [Hinzugefügte KI-Engines (experimentell)](#hinzugefügte-ki-engines-experimentell)
- [Eigene Status-Kacheln (experimentell)](#eigene-status-kacheln-experimentell)
- [Als App installieren](#als-app-installieren)
- [Testmodus (Trockenlauf)](#testmodus-trockenlauf)
- [Passwort und Sperre](#passwort-und-sperre)
- [CSRF und Browser-Schutz](#csrf-und-browser-schutz)
- [Ressourcenverbrauch](#ressourcenverbrauch)
- [Konfiguration](#konfiguration)
- [Lizenz](#lizenz)
- [Mitwirken und Sicherheit](#mitwirken-und-sicherheit)
- [Unterstützung](#unterstützung)

## Screenshots

Das Desktop-Dashboard auf einem Heim-PC: der Tab *Übersicht* mit den Live-Ringen.
Das Hero (Ringe, aktuelles Modell, AI Full Stop) bleibt auf jedem Tab sichtbar.
Die Oberfläche ist zweisprachig — der Button oben rechts stellt auf Englisch oder
Deutsch um. Die Screenshots der übrigen Tabs (Engines, Dienste, Verlauf,
Protokoll) stehen unten bei der passenden Funktion.

<p align="center">
  <img src="docs/screenshots/desktop.png" alt="locAIdash Desktop-Dashboard, Tab Übersicht" width="900">
</p>

Auf dem Phone (die Phone- und Geräte-Bilder verwenden Platzhalter-Namen und -Adressen):

<p align="center">
  <img src="docs/screenshots/phone.png" alt="locAIdash auf dem Phone" width="360">
  &nbsp;
  <img src="docs/screenshots/pair.png" alt="Koppel-Code auf dem Phone" width="360">
</p>

<p align="center">
  <img src="docs/screenshots/devices.png" alt="Gerätefreigabe am PC" width="700">
</p>

## Funktionen

Das Dashboard startet mit einem **Kopfbereich**, der auf jedem Tab sichtbar
bleibt: die Leistungs-Ringe, GPU-Temperatur und Aufnahme, das große aktuelle
Modell samt Engine, eine Leiste der laufenden Dienste und AI Full Stop. Sein
⚙-Knopf öffnet *Darstellung und Konto* — Farbe (Ember/Neon) und Form
(eckig/rund), pro Gerät gemerkt. Darunter organisieren **vier Tabs** den Rest
— **Engines · Dienste · Chat · Verlauf + Protokoll**. Ein Bereich nach dem
anderen, bei jeder Fenstergröße und mit mehr Engines nutzbar; der zuletzt
benutzte Tab bleibt gemerkt. Bereiche lassen sich einzeln per `config.json`
ausblenden (Schlüssel `ui.hide`, verwaltet auf der Seite *Quellen* im ⚙-Konto-
Menü, Karte *Bereiche*). Die folgende Gruppe zeigt jeweils den passenden Tab.

### Live-Werte und Übersicht

- **Live-Leistung** (`nvidia-smi`): Doppelringe für VRAM + RAM und GPU- +
  CPU-Last, GPU-Temperatur und Aufnahme im Kopfbereich; die GPU-Last-Sparkline
  und die Verlaufs-Graphen liegen im Tab *Verlauf + Protokoll*.
- **Aktuelles Modell** groß im Kopfbereich (Name und Engine), dazu der
  eingebaut **Speed-Test** (tok/s) gegen den OpenAI-kompatiblen `/v1`-Endpunkt
  der aktiven Engine im Tab *Verlauf*. Die letzten 50 Ergebnisse werden lokal
  in `data/speedtests.json` gespeichert und dort als Verlauf angezeigt. Ein
  tok/s-Wert, den die Engine nicht exakt gemessen hat, bekommt den Zusatz
  „· geschätzt".
- **Dienstleiste** (Kopfbereich): kompakter Zustand von Basalt, Strata,
  Open WebUI, SearXNG und OpenCode (Phone, Desktop, Terminal); der „+n"-Knopf
  zeigt den Rest. Die WSL-Zeilen (WSL, Odysseus, WSL SearXNG, WSL Ollama)
  erscheinen nur, wenn das optionale **WSL-Modul** aktiviert ist (neu in
  0.4.0, standardmäßig aus); locAIdash startet WSL niemals selbst.
- **Eigene Status-Kacheln (experimentell, neu in 0.3.0)**: zeigen den Zustand
  eigener lokaler Dienste mit Ampel und Antwortzeit (nur Anzeige). Siehe
  [Eigene Status-Kacheln](#eigene-status-kacheln-experimentell).

### Engines

<p align="center">
  <img src="docs/screenshots/engines-de.png" alt="Tab Engines" width="640">
</p>
<p align="center">
  <sub><b>Engines</b> — Modellauswahl, Basalt, hinzugefügte Engines und Strata</sub>
</p>

- **Modellauswahl**: listet die Modelle in `C:\basalt\models`, zeigt den
  geschätzten VRAM-Bedarf neben dem freien VRAM und startet das gewählte Modell
  mit einem Tippen. Geladene Modelle rücken nach oben und werden vorausgewählt
  (neu in 0.4.0). Hält Strata gerade ein Modell, fragt locAIdash nach und stoppt
  Strata, bevor Basalt startet — beide Engines halten nie gleichzeitig ein Modell.
- **Basalt**: Start / Modell wechseln / Stopp. Unterstützt Basalt 0.7 (neu in
  0.4.0): Modelle mit eigenen Flaggen liegen in separaten
  `basalt_config.<name>.json`-Dateien, und die Basalt-Ampel unterscheidet die
  Zustände — „Aktiv“ (Modell geladen), „lädt …“ und „Server läuft, kein Modell
  geladen“.
- **Strata**: zeigt das Modell, das Strata gerade bereitstellt (nur lesend), und
  startet die Strata-App. Das Modell wählst du in der Strata-App selbst: Die
  offene Schnittstelle von Strata bedient nur das aktuelle Modell, und
  locAIdash nutzt bewusst weder die Strata-Kommandozeile noch eine inoffizielle
  Schnittstelle, damit deine Einstellungen in der App nie umgangen werden.
- **Harte Sperre**: nur eine Engine darf ein Modell im VRAM halten. Für Rechner
  mit genug VRAM lässt sich die Sperre abschalten (Kästchen im Tab *Engines*
  oder auf der Seite *Quellen*, Schlüssel `engine_exclusive`).
- **Hinzugefügte KI-Engines (experimentell, neu in 0.3.0)**: Ollama (auch WSL
  Ollama), llama.cpp-Server, llama-swap, LM Studio oder einen beliebigen
  OpenAI-kompatiblen Server auf der Seite *Quellen* hinzufügen. Die harte
  Sperre gilt für alle Engines. Siehe
  [Hinzugefügte KI-Engines](#hinzugefügte-ki-engines-experimentell).

### Dienste

<p align="center">
  <img src="docs/screenshots/services-de.png" alt="Tab Dienste" width="640">
</p>
<p align="center">
  <sub><b>Dienste</b> — Open WebUI, SearXNG, OpenCode Phone, OpenCode PC (Desktop & Terminal), Energie und Sicherung</sub>
</p>

- **Dienste mit Ampel**: Open WebUI, SearXNG und OpenCode-Server — grün (Port
  offen und HTTP antwortet), gelb (Port offen, keine richtige Antwort), grau
  (aus) — jeweils mit Start / Neustart / Stopp über die konfigurierten Skripte.
  SearXNG hat zusätzlich einen eigenen Start-Knopf (neu in 0.4.0): kein
  Neustart nötig, wenn es einfach aus ist.
- **Fail-fast-Knöpfe (neu in 0.4.0)**: ein fehlendes Skript wird sofort mit
  einem Hinweis auf `templates/` gemeldet; ein Skript, das früh endet, zeigt
  seinen Exit-Code und die letzten Log-Zeilen, statt drei Minuten zu warten.
- **OpenCode PC · Terminal** (nur Admin): startet dein interaktives OpenCode
  auf dem PC selbst in einem eigenen Fenster. Kein Engine-Dropdown mehr: die
  Zeile übernimmt automatisch Engine und Modell des laufenden Modells
  (Basalt zuerst, dann Strata – gleiche Reihenfolge wie die Status-Karte) und
  gibt sie per `-Engine`/`-Modell` an dein Skript weiter. Läuft kein Modell,
  startet sie nicht („Kein Modell laeuft - bitte zuerst ein Modell starten.").
  Nutzt dein eigenes `Basalt-opencode.ps1` aus `paths.tools_dir`; dafür gibt es
  keine Vorlagen. Stoppen schließt nur das Terminal-Fenster, das das Dashboard
  selbst gestartet hat – nie Fenster, die du per Hand geöffnet hast.
  Optionales Projekt-Pulldown: setze `opencode_pc.projects_root` auf einen
  Ordner mit je einem Unterordner pro Projekt (plus
  `opencode_pc.default_project` für die Vorauswahl); der Start gibt dann
  `-Projekt <Ordner>` an dein Skript weiter, das direkt im gewählten Projekt
  startet (kein Ordner-Dialog am PC). Die letzte Auswahl wird gemerkt – gleiche
  Vorauswahl am Phone und am PC.
- **OpenCode PC · Desktop** (nur Admin): startet und stoppt die
  OpenCode-Desktop-App – wie ein Doppelklick, die App behält ihre eigene
  Konfiguration (Engine und Modell stellt sie selbst ein). Der Pfad kommt aus
  `paths.opencode_desktop` (Default: der übliche Installationsort unter
  `%LOCALAPPDATA%`). Das Projekt-Pulldown (gleiche Liste wie die
  Terminal-Zeile) gibt den Ordner als Start-Argument mit – die App kann es
  ignorieren, besonders wenn sie schon läuft. Stoppen fragt erst nach:
  laufende Sessions – auch Assistenten-Sessions – enden mit der App.
- **OpenCode Phone: Anmelde-Knopf (nur Admin)**: „Am Phone anmelden" erzeugt
  einen Anmeldelink für den laufenden Phone-Server: einen OpenCode-Kopplungscode
  plus Direkt-Link in einem Dialog (5 Minuten gültig, einmal nutzbar).
  Am Phone „Hier öffnen“ tippen – danach behält das Phone seine eigene
  langfristige Anmeldung und
  braucht das Server-Passwort nicht mehr. Das Passwort kommt aus der
  Passwort-Datei des Phone-Servers (`password_file` in
  `opencode.config.json`, gleiche Suche wie das Startskript) und wird nie
  angezeigt.
- **Sicherungs-Knopf** (nur Admin, optional): Ist nichts konfiguriert, bleibt
  der ganze Sicherungs-Block versteckt — sichere dann, wie es dir passt. Mit
  einem `backup`-Eintrag in `config.json` fragt der Knopf, was gesichert werden
  soll (Auswahl-Dialog, wenn `backup.options` dessen Schalter zuordnet), und
  zeigt den letzten Lauf mit Ergebnis. *Experimentell*: Dialog und
  Ergebnisanzeige hängen von den Schaltern und der Ausgabe deines eigenen
  Skripts ab — bei jedem Skript ist es nicht garantiert gleich.
- **AI Full Stop** (Hero): öffnet einen Dialog mit Ankreuz-Liste — Engines,
  Web (Open WebUI + SearXNG) und OpenCode Phone sind voreingestellt angehakt;
  die Desktop-App ist es nicht, ihr Eintrag warnt, dass laufende Sessions
  (auch Assistenten-Sessions) mit der App enden. WSL (falls aktiviert) stoppt
  immer mit und ist nicht im Dialog. Danach warnt das Dashboard, wenn noch
  VRAM belegt ist.
- **Energie**: Standby, Neustart und Herunterfahren (30 Sekunden Vorlauf,
  abbrechbar), jeweils mit Bestätigung.
- Hinweis zu Wake-on-LAN: locAIdash läuft auf dem PC, den es steuert, und kann ihn
  daher nicht aufwecken; das Dashboard zeigt einen Hinweis, die
  Wake-on-LAN-Funktion deines Routers zu nutzen.

### Chat

Ein nativer Chat-Tab zwischen „Dienste" und „Verlauf": Er spricht direkt mit dem
Modell, das gerade geladen ist (Basalt → Strata → deine eigenen Engines) — ohne
Open WebUI. Alles bleibt auf deinem PC und in deinem LAN/VPN.

<p align="center">
  <img src="docs/screenshots/chat.png" alt="Chat-Tab am PC: eine Frage, beantwortet auf Deutsch mit Pinyin und Tonangaben" width="700">
</p>
<p align="center">
  <sub><b>Chat</b> — Antwort, Modus-Chips und Eingabe am PC</sub>
  &nbsp;
  <img src="docs/screenshots/chat-gear-phone.png" alt="Chat-Tab am Phone: das Zahnrad-Menü mit allen Einträgen" width="220">
</p>
<p align="center">
  <sub><b>Zahnrad-Menü</b> — alle Einträge am Phone komplett sichtbar</sub>
</p>
<p align="center">
  <img src="docs/screenshots/chat-picker.png" alt="Datei-Wähler an der Chat-Eingabe: die abgelegten Dokumente des Chats für die nächste Nachricht" width="700">
</p>
<p align="center">
  <sub><b>Datei-Wähler</b> — die abgelegten Dokumente des Chats direkt an der Eingabe</sub>
</p>

- **Streaming**: Antworten kommen Token für Token; der Stopp-Knopf bricht den
  Lauf ab. Pro Antwort zeigt der Tab Engine/Modell, Tokens, tok/s und die Zeit
  bis zum ersten Token (wie beim Speed-Test). Denk-Modelle bekommen einen
  aufklappbaren Denk-Bereich.
- **Nachrichten**: Markdown-Darstellung (Überschriften, Fett, verschachtelte
  Listen, Tabellen mit Ausrichtung, Zitate, Durchgestrichenes, horizontale
  Linien, Codeblöcke — jeder mit eigenem Kopieren-Knopf — und Links) und Teilen
  als Text, `.md`-Download oder über das System-Teilen-Menü. Unter jeder
  Antwort fasst ein „Zusammenfassen"-Knopf die Antwort als kurze Notiz
  zusammen; der „Memory"-Knopf schlägt einen Eintrag zum Behalten vor (siehe
  unten).
- **Anhängen ohne Auswahler**: Strg+V (Screenshot oder Datei aus der
  Zwischenablage) und eine Datei aufs Chat-Feld ziehen hängen an wie der
  📎-Knopf (gleiches Limit von 2,5 MB).
- **Spracheingabe** (nur Admin): Der Mikrophon-Knopf neben „+" nimmt auf dem
  Phone Sprache auf; ein lokales faster-whisper-venv schreibt sie um, und der
  Text steht im Eingabefeld — zum Korrigieren, bevor er abgeschickt wird. Das
  Tonfile verlässt den PC nicht — keine Browser-Spracherkennung, keine Cloud.
  Einmalig einrichten: `templates/whisper/README.md` (eigene venv + Modell-
  Download, dann `chat.whisper` in `config.json`; standardmäßig aus). Alle
  Bausteine werden getrennt vom Nutzer installiert und stehen unter laxen
  Lizenzen (MIT/BSD); nichts wird mitgeliefert — siehe
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Kontext-Hinweis**: eine kleine Zeile über dem Eingabefeld zeigt die grobe
  Kontextgröße des offenen Chats (≈ Zeichen/4 Tokens + Nachrichtenzahl) — ein
  Richtwert, keine Messung.
- **Zahnrad-Menü (⚙)**: neu aufgebaut (17.12.) — oben die Zeile *Modi* (siehe
  unten), dann die zugeklappten Gruppen *Basis* (Prompt pro Chat und der
  Temperatur-Regler, nur Admin, dazu die Web-Such-„Quellen" und die
  Memory-Liste) und *Verwalten* (Chat-Ordner, Anheften — hält den Chat mit 📌
  vorne in der Reiter-Zeile —, Bibliothek und eine Volltext-Suche über alle
  gespeicherten Chats); Drucken und Teilen hängen am Ende desselben Menüs.
  Prompts haben eine Priorität: Chat-Prompt > persönlicher Standard (im
  Zahnrad gesetzt, liegt in `data/chat-settings.json`) > mitgelieferter Standard.
- **Temperatur** (Zahnrad): Regler von 0,0 bis 1,5. Ohne eigenen Wert gilt der
  Standard des Modells (bei Qwen4 im Thinking-Modell 1,0 — die offiziell
  empfohlene Einstellung).
- **Modi (Zahnrad)**: Schalter, die **pro Gerät** gemerkt werden (17.12.: ein
  Satz für das ganze Gerät statt pro Chat — zuletzt benutzt gewinnt; alte
  Werte pro Chat werden einmal migriert) und als kleine Chips über dem
  Eingabefeld erscheinen, solange sie aktiv sind:
  - „Recherche" gräbt in der Websuche tiefer: mehr Suchrunden, mehr Treffer als
    Kontext und Teilfragen statt einer einzelnen Suche;
  - „Ausführlich" erbittet eine lange, strukturierte Antwort statt der
    kurz-und-knappen Vorgabe;
  - „CJK-Filter" verbietet chinesische/japanische/koreanische Zeichen in der
    Antwort (Basalt ≥ 0.7.2, pro Anfrage `script_filter: ban-cjk`; ältere
    Engines ignorieren das Feld). Er wirkt nur bei deutschsprachigen Fragen —
    eine echte chinesische Frage behält ihre chinesische Antwort.
  - „Folgefragen" (18.12., standardmäßig an): Nach einer Antwort schlägt das
    Modell zwei bis drei Folgefragen als antippbare Chips unter die Antwort
    (Admin- und Familien-Chats gleich).
  - „Nur aus der Bibliothek antworten" (18.12., standardmäßig aus, nur mit
    Bibliothek): strenger Modus — jede Frage durchsucht die Bibliothek, auch
    wenn der RAG-Schnell-Schalter aus ist.
  - „Antworten mit Quellenangabe" (18.12., standardmäßig aus): die Antwort
    nennt die benutzten Dokumente und Seiten.
- **Zeitstempel & Neu generieren** (17.12.): Jede Nachricht zeigt ihre Uhrzeit
  (TT.MM.JJJJ HH:MM:SS); ein kleines ↻ unter der letzten Antwort schickt die
  gleiche Frage noch einmal raus — die Frage bleibt stehen (mit ihrem
  Zeitstempel), nur die Antwort wird neu geschrieben.
- **Admin-Chats** liegen auf dem PC in `data/chats/<id>/chat.json`: eine Reiter-
  Zeile für die letzten fünf Chats plus Dialog „Mehr …" für den Rest, lesbare
  Ordnernamen (der erste Prompt wird Titel), optionaler System-Prompt pro Chat,
  Löschen und eine automatische Zusammenfassung, wenn ein Chat lang wird
  (eine gestrichelte Marker-Linie ersetzt die alten Seiten).
- **Familie-Geräte**: Chat ist **standardmäßig aus**. Ein Admin schaltet es pro
  Gerät auf der Seite „Geräte" frei („Chat erlauben"). Familien-Chats werden
  **niemals auf dem Server gespeichert** — nur im localStorage dieses Browsers —
  und nutzen einen festen, einfachen Prompt mit Limits für die Antwortlänge
  (`chat.family` in `config.json`).
- **Websuche** (Schalter am Eingabefeld): Zuerst prüft das Modell, ob die Frage
  überhaupt aktuelle Informationen braucht — Begrüßungen, Small Talk und reine
  Wissensfragen überspringen die Suche still (wie die eingebaute Suche anderer
  Chat-Apps). Bei echten Info-Fragen werden die Top-Treffer des lokalen
  SearXNG als Kontext ergänzt — inklusive Datums-Hinweis der Suchmaschine.
  Eine kleine Zeile unter der Frage zeigt die Trefferzahl — oder eine klare
  Meldung, wenn keine Treffer da sind oder SearXNG nicht antwortet. Unter der
  Antwort erscheint eine Quellen-Liste mit Links zu den Treffern (wird pro
  Nachricht gespeichert). SearXNG muss das `json`-Format aktiviert haben;
  ohne SearXNG oder ohne Treffer läuft der Chat einfach weiter. Die „Quellen"
  im Zahnrad (nur Admin) nennen bevorzugte und ausgeschlossene Seiten — Einträge
  werden auf reine Hostnamen gekürzt (je höchstens 20). Öffnet der Admin den
  Chat-Tab, während SearXNG gestoppt ist, startet locAIdash es einmal pro
  Sitzung automatisch; ein kurzer Hinweis erscheint vorher.
- **Auffrischen & Identität:** Ein kleines ⟳ über dem Websuche-Schalter lädt
  den aktuellen Chat und die Chat-Liste neu — Nachrichten von einem anderen
  Gerät (Phone) erscheinen danach (laufende Antworten bleiben unberührt). Der
  Server hängt außerdem eine Runtime-Zeile mit dem aktiven Engine/Modell an,
  damit der Assistent sagen kann, welches Modell er ist.
- **Memory**: Der „Memory"-Knopf unter einer Antwort schlägt ein oder zwei
  Sätze zum Behalten vor. Im Zahnrad listet „Memory" die gespeicherten Einträge
  auf — Ansehen, Bearbeiten und Löschen (Admin: `data/memory.json`;
  Familien-Geräte: der localStorage dieses Browsers).
- **Dokumente**: Der 📎-Knopf nimmt auch `.txt`-, `.md`-, `.docx`- und
  `.pdf`-Dateien an (max. 2,5 MB). PDF-Text wird mit Bordmitteln extrahiert;
  ein gescanntes PDF hat keine Textebene und bekommt eine klare Meldung — am
  besten das Foto anhängen, das Modell kann Bilder lesen. Große Dokumente
  (mehr als ~12.000 Zeichen extrahierter Text)
  werden in drei Teilen genutzt: Der Anfang steht wörtlich im Kontext, eine
  Stichwortsuche durchsucht den Rest (Treffer behalten ihre originalen
  Zeilennummern), und Übersichtsfragen („worum geht es?") oder Fragen ohne
  Suchtreffer bekommen stattdessen eine begrenzte Zusammenfassung des Rests.
  Eine Marker-Zeile sagt dem Modell genau, welche Teile sichtbar sind — seine
  Antwort behauptet deshalb nie mehr (oder weniger), als sie tatsächlich
  bekommen hat. Der extrahierte Text ist Kontext nur für diese eine Antwort.
  Auf Familien-Geräten ist der Anhang auf `chat.family.doc_max_chars` Zeichen
  begrenzt (Standard 2000).
- **Anhang-Ablage**: Anhänge bleiben im Chat-Ordner (`data/chats/<id>/attachments/`)
  — Dokumente und Bilder — und spätere Fragen im selben Chat können sie ohne
  erneutes Anhängen wieder nutzen. Liegt nur ein Dokument im Ordner, wird es
  wie ein frischer Anhang durchsucht (kleine vollständig, große als Kopf +
  Treffer mit Zeilennummern, ohne Treffer nur genannt). Liegen mehrere
  Dokumente im Ordner und die Frage benennt keines, wird gar nicht erst
  gesucht, sondern das Modell fragt zuerst, welches gemeint ist — benennt die
  Frage ein File, nimmt sie dieses eine, und eine knappe Auswahl („die
  zweite") behält das Thema der vorherigen Frage bei. Neben dem Chat-Eingabefeld
  listet ein kleiner Datei-Wähler die abgelegten Dokumente des Chats — die
  Auswahl wandert mit der nächsten Nachricht mit, das Modell befragt dann
  genau dieses File. Bilder werden beim Namen
  genannt (ihre Daten nie erneut gesendet), und eine ehrliche Marker-Zeile sagt
  dem Modell genau, was es sieht. Nur Admin-Chats — Familien-Chats bleiben im
  Browser, es wird nichts serverseitig gespeichert.
- **Bibliothek** (nur Admin, optional): Dokumente über dem Anhang-Limit von
  2,5 MB (`.txt`, `.md`, `.docx`, `.pdf`, `.htm`, `.html`) werden nicht mehr
  abgelehnt, wenn die Bibliothek aktiv ist — sie landen stattdessen dort, mit
  Fortschritt und Status-Chip (wartet → wird indexiert → bereit;
  Standard-Limit 100 MB pro Dokument). Ein Knopf „Vom PC-Pfad" (nur Admin)
  importiert einen ganzen Ordner statt hochzuladen: Pfad eintippen, der Server
  durchläuft ihn und kopiert die erlaubten Dokumente selbst — Unterordner
  bleiben erhalten, symlinks und versteckte Dateien werden ignoriert, höchstens
  200 Dateien pro Import. Der Eintrag „Bibliothek" im Zahnrad-Menü (nur Admin)
  verwaltet Sammlungen, Uploads, die Freigabe pro Dokument und was jeder Chat
  durchsucht. Indexiert wird alles lokal — eigene venv, Einbettungs-Modell
  auf der CPU (die GPU bleibt frei), abgelegt in `data/rag.sqlite3` — und
  Fragen im Chat durchsuchen die Bibliothek automatisch; jeder Treffer zieht
  eine ehrliche Quellen-Zeile (Sammlung oder Chat-Ordner, Dokument, Seite)
  in den Kontext mit. Familien-Geräte sehen nur Dokumente, die ausdrücklich
  für alle freigegeben sind. Einmalig einrichten: `templates/rag/README.md`
  (eigene venv + einmaliger Modell-Download, dann `chat.rag` in `config.json`;
  standardmäßig aus). Alle Bausteine werden getrennt vom Nutzer installiert
  und stehen unter laxen Lizenzen (MIT / Apache / BSD); nichts wird
  mitgeliefert — siehe [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Umlaut-Chips**: Auf englischer Tastatur `ae`, `oe` oder `ue` im Wort tippen
  und den vorgeschlagenen Chip antippen für ä/ö/ü — im Chat-Eingabefeld, im
  Prompt-Feld und im Memory-Textfeld. Ersetzt wird nie automatisch.
- **Bilder**: Der Bild-Knopf erscheint nur, wenn das geladene Modell in
  `chat.vision_models` in `config.json` steht. Akzeptiert werden `.jpg`,
  `.jpeg`, `.png`, `.gif`, `.webp` und `.bmp` — max. 8 MB pro Bild.
- **Eine Antwort gleichzeitig**: Läuft eine Antwort, wird ein zweiter Versand
  mit „Belegt"-Hinweis abgelehnt (keine Warteschlange). Ohne geladenes Modell
  zeigt der Tab den Weg zu „Engines".

### Verlauf

<p align="center">
  <img src="docs/screenshots/history-de.png" alt="Tab Verlauf" width="640">
</p>
<p align="center">
  <sub><b>Verlauf</b> — Diagramme zu Temperatur, Aufnahme, Last und RAM/VRAM, Speed-Tests</sub>
</p>

- **Verlaufsgrafiken**: GPU-Temperatur, Aufnahme, Last und RAM/VRAM der letzten
  1, 3 oder 6 Stunden. Alle 30 s in einen kleinen Ringpuffer in `data/`
  geschrieben; als Inline-SVG gezeichnet (keine Diagramm-Bibliothek, nichts
  aus dem Internet).
- **Speed-Test-Verlauf**: die letzten 50 Ergebnisse mit kleinem Diagramm.

### Protokoll

<p align="center">
  <img src="docs/screenshots/logs.png" alt="Tab Protokoll" width="640">
</p>
<p align="center">
  <sub><b>Protokoll</b> — was das Dashboard getan hat, und der Zertifikat-Download (hier auf Englisch)</sub>
</p>

- **Protokollansicht** (nur Admin): das Aktions-Protokoll und die
  Dienst-Protokolle, Geheimnisse werden maskiert.
- **Zertifikat herunterladen**: installiert das öffentliche CA-Zertifikat auf
  dem Phone, damit die Browser-Warnung entfällt (siehe [HTTPS](#https)).

### Phone und Zugang

- **Als App installieren (PWA)** auf dem Startbildschirm des Phones. Der Service
  Worker speichert nur die Icons, das Manifest und eine statische Offline-Seite;
  Seiten und API-Antworten hinter der Anmeldung werden nie zwischengespeichert.
  (Phone-Screenshot oben.)
- **Rollen**: jedes gekoppelte Gerät ist *Admin* oder *Familie* (siehe
  [Rollen](#rollen)).
- **QR-Kopplung**: die Seite `/devices` am PC zeigt einen QR-Code mit
  Einmal-Link (Screenshot oben).
- **Deutsch und Englisch**, je nach Browsersprache, mit Umschalter; auch für die
  Rückmeldungen von Aktionen.

## Sicherheitsmodell

locAIdash ist für ein vertrautes Heimnetz oder das eigene VPN gedacht, nicht für
das öffentliche Internet.

1. **Netzfilter** — nur Clients aus `allowed_networks` (Loopback plus dein
   LAN- oder VPN-Subnetz) werden angenommen. `allowed_hosts` lehnt unbekannte
   `Host`-Header ab (Schutz gegen DNS-Rebinding).
2. **Geräte-Kopplung** — ein neues Gerät (Phone, Laptop) muss **einmalig direkt
   am PC** freigegeben werden: Das Gerät zeigt einen 6-stelligen Code, du öffnest
   am PC selbst `https://127.0.0.1:<Port>/devices`, meldest dich an und gibst den
   passenden Code frei. Erst dann erzeugt der Server einen **zufälligen Schlüssel
   nur für dieses Gerät** (`secrets.token_urlsafe(32)`) und übergibt ihn dem Gerät
   genau einmal, gebunden an dessen eigene Kopplungsanfrage. Der Schlüssel liegt
   als HttpOnly-, Secure-, SameSite=Strict-Cookie (ein Jahr) auf dem Gerät;
   gespeichert wird in `data/devices.json` nur sein SHA-256-Hash, verglichen wird
   in konstanter Zeit. Der Schlüssel wird nie protokolliert und nie angezeigt.
   Geräte lassen sich dort jederzeit sperren (Schlüssel und alle Sitzungen dieses
   Geräts enden sofort, andere Geräte bleiben unberührt). Freigaben sind nur von
   einer Loopback-Verbindung aus möglich.
3. **Anmeldung** — ein gekoppeltes Gerät meldet sich automatisch mit seinem
   eigenen Schlüssel an, **ein gemeinsames Passwort wird nicht getippt und muss
   niemand kennen**; Familiengeräte brauchen das Passwort nie. Die Rolle kommt
   immer vom Geräte-Eintrag, nie davon, wie man sich angemeldet hat. Das
   gemeinsame Passwort ist nur (a) die Anmeldung des PCs selbst unter
   `127.0.0.1` und (b) ein optionaler Ersatz für **Admin**-Geräte. Eine
   Passwort-Anmeldung wird für Familiengeräte abgelehnt und kann nie die Rolle
   eines Geräts erhöhen. 5 falsche Passwort-Versuche von einer IP sperren diese IP
   für 15 Minuten; 30 falsche Versuche insgesamt sperren alle nicht-lokalen
   Passwort-Anmeldungen für 15 Minuten. Sitzungen nutzen HttpOnly-,
   SameSite=Strict- und Secure-Cookies und gelten standardmäßig 12 Stunden;
   danach meldet sich das Gerät mit seinem Schlüssel neu an. *Abmelden* beendet
   die Sitzung und schaltet die automatische Anmeldung aus, bis du dich wieder
   anmeldest. Abwägung: Wer das Schlüssel-Cookie eines Geräts kopiert (zum
   Beispiel von einem entsperrten, unverschlüsselten Phone), ist dieses Gerät,
   bis du es sperrst. Geräte also gesperrt halten und verlorene sofort sperren.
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

Serverzertifikat etwa alle zwei Jahre erneuern (Phones bleiben dabei gültig):

```powershell
.\make-cert.ps1 -Renew
```

Anschließend locAIdash neu starten.

### Zertifikat auf dem Phone installieren (entfernt die Browser-Warnung)

Auf der Kopplungsseite, auf `/devices` und im Tab *Protokoll* auf dem Dashboard
gibt es den Knopf *Zertifikat herunterladen*. Er liefert nur
das öffentliche CA-Zertifikat unter `/ca.crt` (`data/tls/locaidash-ca.crt`, oder
`tls.ca`, falls gesetzt). Der private Schlüssel bleibt auf dem PC und wird nie
ausgeliefert. Auf dem Dashboard sehen den Knopf alle angemeldeten Rollen,
einschließlich Familie (schon gekoppelte Geräte überspringen die
Kopplungsseite). Beim ersten Aufruf musst du die Browser-Warnung einmal
bestätigen, danach kannst du die Datei herunterladen und installieren.

`make-cert.ps1` legt dasselbe öffentliche CA-Zertifikat zusätzlich als
`locaidash-cert.crt` auf den Desktop. Du kannst diese Datei stattdessen übertragen
(USB, Cloud-Speicher oder eine E-Mail an dich selbst — das öffentliche Zertifikat
ist kein Geheimnis).

Den von `make-cert.ps1` ausgegebenen SHA-256-Fingerabdruck mit dem auf dem Phone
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
- Die Hilfsskripte für die Dienste-Knöpfe des Dashboards — sie liegen als Vorlagen in `templates/` und werden **nicht
  automatisch installiert**: du oder ein KI-Assistent kopieren sie in die in `config.json` (`paths`) hinterlegten Ordner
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

6. Das Phone koppeln (siehe [Geräte koppeln](#geräte-koppeln)). Das Phone erhält
   einen eigenen Schlüssel und meldet sich ohne Passwort an.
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
kopieren, in denen das Dashboard sie sucht. Vorhandene Skripte werden nie überschrieben:

| Dienst | Vorlage im Repo | Wo locAIdash sie auf dem Rechner des Users erwartet |
| --- | --- | --- |
| OpenCode Phone | `templates/opencode/OpenCode-Server-start.ps1`, `OpenCode-Server-stop.ps1` | `paths.tools_dir` |
| SearXNG | `templates/searxng/SearXNG-start.ps1`, `SearXNG-stop.ps1` | `paths.tools_dir` |
| Strata (nur Stopp) | `templates/strata/Strata-stop.ps1` | `paths.tools_dir` |
| Open WebUI | `templates/open-webui/start-owui.ps1`, `stop-owui.ps1` | `paths.owui_dir` |
| Basalt (Modell-Helfer) | `templates/basalt/basalt-model.py` | `paths.basalt_root` |

Jeder Vorlagen-Ordner hat auch eine `*.config.example.json`: nur kopieren als `*.config.json` neben dem Skript, wenn
die Standardwerte nicht passen. Die OpenCode-Vorlage nimmt Engine und Modell automatisch vom laufenden Modell
(Basalt zuerst – ohne API-Schlüssel; sonst die neueste Strata-Instanz-Datei) und zeigt den Strata-Schlüssel nie an,
er lebt nur als Umgebungsvariable des Servers. Läuft gar kein Modell, verweigert der Start (Exit-Code 7) mit einer
klaren Meldung. Schalter dazu: `basalt_pickup` und `basalt_helper` (Modell-Anmeldung über `basalt-model.py
ensure-opencode`), analog zu `strata_pickup`.
Ein Button, dessen Skript fehlt, meldet das sofort und verweist auf `templates/`. Wer ohne KI-Assistent einrichtet,
bearbeitet `config.json` selbst (siehe `config.example.json`); der Assistent erkennt gängige Pfade zuerst und fragt
nur den Rest.

## Installation mit KI-Assistent

Du willst die Einrichtung nicht von Hand machen? Lass sie von einem KI-Coding-Assistenten (OpenCode,
Claude Code, Codex und ähnlichen) zusammen mit dir erledigen. [`AGENTS.md`](AGENTS.md) ist für solche
Assistenten geschrieben: Die Datei führt auch Nicht-Techniker Schritt für Schritt durch Voraussetzungen,
`config.json`, Passwortdatei, Zertifikat (und die CA-Installation auf dem Phone über `/ca.crt`), die
Open-WebUI-Skripte, den ersten Start, das Koppeln von Geräten (Familiengeräte bekommen die Rolle *Familie*)
und die Fehlersuche. Öffne den locAIdash-Ordner in deinem Assistenten und sag ihm, er soll "locAIdash nach
AGENTS.md installieren".

Die Anleitung enthält harte Regeln für den Assistenten: Er macht nichts aus dem Internet erreichbar und leitet
keinen Port weiter, gibt nie Passwörter oder Schlüssel aus, sichert Dateien vor jeder Änderung und fragt dich,
bevor er die Firewall (`firewall-locaidash.ps1`) anfasst, den Autostart (`install-autostart.ps1`) einrichtet
oder etwas löscht.

**Open-WebUI-Vorlagen.** In [`templates/open-webui/`](templates/open-webui/) liegen neutrale Start- und
Stopp-Skripte (`start-owui.ps1`, `stop-owui.ps1`, `owui.config.example.json`), die die Open-WebUI-Knöpfe des
Dashboards benutzen. Kopiere sie in deinen Open-WebUI-Ordner (`paths.owui_dir`). Sie brauchen keine Konsole und
fragen nichts ab, starten `open-webui.exe serve` im Hintergrund mit sauberer Python-Umgebung, schreiben Logs und
eine PID-Datei, warten auf Port und `/health` und melden eindeutige Exit-Codes. Fehlt das Skript, sagt das
Dashboard es sofort und verweist auf die Vorlagen; stürzt es ab, zeigt der Knopf den Exit-Code und die letzten
Logzeilen, statt drei Minuten zu warten. Siehe die [Vorlagen-README](templates/open-webui/README.md).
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

1. Am Phone (im selben WLAN oder über das eigene VPN, zum Beispiel ein
   Fritzbox-VPN) `https://<PC-IP>:<Port>/` öffnen. Der Standard-Port ist `8098`.
2. *Zugang anfragen* tippen. Das Phone zeigt einen 6-stelligen Code.
3. Am PC `https://127.0.0.1:<Port>/devices` öffnen, anmelden und denselben Code
   freigeben. Du kannst dem Gerät einen Namen geben; später lässt es sich wieder
   sperren.
4. Nach der Freigabe holt das Phone seinen eigenen zufälligen Schlüssel ab (nur
   einmal) und ist automatisch angemeldet. Das gemeinsame Passwort tippst du am
   Phone nie.

Die Freigabe funktioniert nur von einer Loopback-Verbindung am PC, ein Gerät im
LAN kann sich also nicht selbst freigeben. Sperrst du ein Gerät auf `/devices`,
ist sein Schlüssel sofort wertlos. Werden die Browserdaten des Phones gelöscht,
ist der Schlüssel weg und das Gerät muss neu gekoppelt werden (Admin-Geräte können
das Passwort als Ersatz nur nutzen, solange das Schlüssel-Cookie noch existiert).
Öffnest du die Kopplungsseite über
eine der eigenen LAN-Adressen des PCs statt über `127.0.0.1`, erscheint ein
Hinweis auf `https://127.0.0.1:<Port>/` (konfigurierter Port), wo du keinen Code
brauchst.

**Mit QR-Code:** Die Seite `/devices` zeigt einen QR-Code. Mit der Phone-Kamera
scannen; das Phone öffnet einen Einmal-Link (10 Minuten gültig, nur einmal nutzbar)
und die Anfrage erscheint am PC mit dem Hinweis *via QR*. Freigeben musst du sie
weiterhin dort. Der Link nutzt `pair_host` aus `config.json` oder den ersten
nicht-lokalen Eintrag in `allowed_hosts`. Die Kopplungsseite, `/devices` und
der Tab *Protokoll* auf dem Dashboard bieten außerdem *Zertifikat herunterladen*
an, damit du die öffentliche CA auf dem Phone installieren kannst (siehe
[HTTPS](#https)).

## Rollen

Jedes gekoppelte Gerät hat eine Rolle. Du wählst sie bei der Freigabe und kannst
sie später auf `/devices` ändern:

- **Admin**: alles.
- **Familie**: sieht Status, Grafiken und das geladene Modell. Kann nicht
  herunterfahren, keine Dienste neu starten, keine Sicherung starten, keine
  Protokolle sehen und nichts einstellen. Optional darf sie Modelle starten
  (`roles.family_can_start_models`) und den Speed-Test nutzen
  (`roles.family_can_speedtest`); beides ist standardmäßig aus.

Der Server prüft die Rolle bei jeder Anfrage; ausgeblendete Knöpfe sind nur
Komfort. Geräte, die vor v0.2.0 gekoppelt wurden, sind Admins. Der PC selbst
(localhost) ist immer Admin.

## Quellen (Einstellungsseite)

> [!WARNING]
> **Experimentell:** Das Hinzufügen weiterer Quellen, KI-Engines (Ollama,
> llama.cpp / llama-swap, LM Studio, allgemeine OpenAI-kompatible Server) und
> eigener Status-Kacheln auf der Seite *Quellen* ist **noch nicht ausreichend
> getestet**. Bitte mit Vorsicht nutzen und das Ergebnis im Dashboard prüfen.

Die Seite *Quellen* (`/settings`, nur Admins) erkennt, welche Quellen installiert
sind — Basalt, Strata, Open WebUI, SearXNG und OpenCode — anhand ihrer bekannten
Dateien und Ports (nur lesend).

- **Von jedem Admin-Gerät (auch vom Phone):** Quellen an- und ausschalten und die
  Reihenfolge ändern. Eine ausgeschaltete Quelle verschwindet aus dem Dashboard,
  und der Server lehnt ihre Aktionen ab.
- **Nur direkt am PC (`127.0.0.1`):** Pfade, Ports und den Basalt-Modellordner
  ändern oder eine nicht erkannte Quelle eintragen. Der Server erzwingt das. Pfade
  müssen existieren, Ports müssen Zahlen sein (1–65535). Ein Feld für Befehle gibt
  es nicht: Start und Stopp nutzen immer die fest hinterlegten Vorlagen je
  Engine-Typ, beliebige Befehle lassen sich also nicht ausführen.

Änderungen landen in `config.json` (Schlüssel `sources`, `paths`, `ports`). Vor
jedem Schreiben wird eine Sicherung `config.json.bak-JJJJMMTT-HHMMSS` angelegt.
`config.json` bleibt lesbar und lässt sich weiter von Hand bearbeiten. Geänderte
Pfade und Ports wirken nach einem Neustart von locAIdash; An/Aus und Reihenfolge
sofort. Grenze: Jeden fest eingebauten Quellentyp (Basalt, Strata, Open WebUI,
SearXNG, OpenCode) gibt es einmal. Hinzugefügte KI-Engines können mehrfach
vorkommen (bis zu 10), siehe unten.

## Hinzugefügte KI-Engines (experimentell)

> [!WARNING]
> **Experimentell, noch nicht ausreichend getestet.** Die Engine-Typen unten
> wurden streng nach der öffentlichen Dokumentation des jeweiligen Projekts
> gebaut und gegen lokale Test-Server (Mocks) geprüft. Gegen echte
> Installationen sind sie noch nicht ausreichend getestet. Bitte Probleme melden.

Auf der Seite *Quellen* kannst du **direkt am PC (`127.0.0.1`)** KI-Engines aus
einer festen Liste von Typen hinzufügen. Jede Engine braucht einen Namen und eine
Adresse der Form `http://127.0.0.1:<Port>` oder `http://localhost:<Port>` — andere
Hosts, HTTPS, Pfade und Befehlsfelder werden nicht angenommen. Eine optionale
API-Key-Datei (absoluter Pfad) wird als Bearer-Token gesendet und nie angezeigt.
Bis zu 10 Engines, mehrere vom selben Typ sind möglich. locAIdash schlägt Ollama
(Port 11434) und LM Studio (Port 1234) vor, wenn sie auf ihrem Standard-Port eine
reine Leseanfrage beantworten. Jede Änderung wird mit einer Sicherung in
`config.json` (Schlüssel `engines`) geschrieben und wirkt sofort. Admins können
Engines auf jedem Gerät wie andere Quellen an- und ausschalten und sortieren.

| Typ | Status und Modellliste | Laden / Entladen aus locAIdash | Genutzte dokumentierte API |
| --- | --- | --- | --- |
| Ollama | ja | ja | `GET /api/ps`, `GET /api/tags`; Laden `POST /api/generate` mit leerem Prompt und `keep_alive: -1`; Entladen `keep_alive: 0` |
| llama-swap | ja | ja | `GET /running`, `GET /v1/models`; Laden über eine Chat-Anfrage mit 1 Token, die das Modell nennt (Laden bei Bedarf); Entladen `POST /api/models/unload` |
| LM Studio (0.4.0+) | ja | ja | `GET /api/v1/models`; `POST /api/v1/models/load`, `POST /api/v1/models/unload` |
| llama.cpp-Server | ja | nein | `GET /v1/models` (das bereitgestellte Modell) |
| OpenAI-kompatibel | ja | nein | `GET /v1/models` (das bereitgestellte Modell) |

- **Nur eine Engine hält ein Modell.** Bevor irgendwo ein Modell geladen wird,
  prüft locAIdash alle anderen Engines — Basalt, Strata und alle hinzugefügten.
  Hält eine davon ein Modell, fragt locAIdash zuerst nach und entlädt oder stoppt
  sie dann über ihren offiziellen Weg (Basalt und Strata über die bestehenden
  Skripte). Ein llama.cpp-Server oder OpenAI-kompatibler Server, der ein Modell
  bereitstellt, lässt sich von hier nicht entladen und sperrt daher das Laden
  woanders, bis du ihn selbst beendest. Übersteigt die VRAM-Schätzung eines
  Modells den gesamten GPU-Speicher, gibt es eine Warnung (keine Sperre), weil
  Engines wie Basalt Teile eines Modells im Arbeitsspeicher laufen lassen können.
- **Die Sperre „nur eine Engine“ lässt sich ausschalten**, für Rechner mit genug
  VRAM: Haken unter der Sperre auf dem Hauptbildschirm, oder Seite *Quellen* →
  *Nur eine Engine hält ein Modell*, mit Sicherung von `config.json` (Schlüssel
  `engine_exclusive`, Standard `true`). Admins können das von jedem Gerät aus
  umschalten, auch am Phone (mit derselben Rückfrage); für die Familie ist der
  Haken nur sichtbar, nicht schaltbar. Ist die Sperre aus, stoppt oder entlädt
  locAIdash vor dem Laden keine andere Engine, und Basalt und Strata dürfen
  gleichzeitig laufen. Die VRAM-Prüfung läuft weiter: Übersteigen belegter VRAM
  plus Schätzung des neuen Modells den GPU-Speicher, gibt es eine Warnung (keine
  Sperre).
- **Speed-Test** funktioniert mit jeder Engine, die den OpenAI-kompatiblen
  Endpunkt `/v1/chat/completions` bereitstellt, wenn kein Basalt- oder
  Strata-Modell geladen ist.
- **Strata bleibt unverändert**: aktuelles Modell, Start-Knopf, Stopp über das
  bestehende Skript, keine Modellauswahl.
- Rollen gelten wie gewohnt: Laden braucht Admin oder Familie mit
  `roles.family_can_start_models`; Entladen braucht Admin.
- Im Testmodus (`dry_run`) zeigen Laden und Entladen nur die genauen Anfragen, die
  gesendet würden.

## Eigene Status-Kacheln (experimentell)

> [!WARNING]
> **Experimentell, noch nicht ausreichend getestet.**

Auf der Seite *Quellen* kannst du **direkt am PC (`127.0.0.1`)** Status-Kacheln aus
vier festen Prüf-Typen anlegen. Sie erscheinen im Bereich *Status* mit Ampel und
Antwortzeit. Kacheln sind **nur Anzeige**: Es gibt keine Neustart-Knöpfe und keine
Befehlsfelder.

| Typ | Ziel | Prüfung (nur lesend, mit Zeitlimit) |
| --- | --- | --- |
| HTTP | `http://127.0.0.1:<Port>/Pfad` oder `http://localhost:<Port>/Pfad`, optional erwarteter Statuscode | `GET`, keine Weiterleitungen, 3 s; grün = erwarteter Code (oder 2xx/3xx), gelb = andere Antwort |
| TCP-Port | `127.0.0.1:<Port>`, `localhost:<Port>` oder nur der Port | TCP-Verbindung, 2 s |
| Windows-Dienst | Dienstname (Buchstaben, Ziffern, `_ . -`) | `sc.exe query <Name>`, 5 s |
| Programm | Programmname wie `ollama.exe` (Buchstaben, Ziffern, `_ . -`) | `tasklist.exe` mit Filter auf den Namen, 5 s |

Bis zu 20 Kacheln. Jeder Wert wird streng geprüft, Befehle werden mit einer
Argumentliste gestartet (keine Shell), und vor jedem Schreiben in `config.json`
(Schlüssel `tiles`) wird eine Sicherung angelegt. Admins können Kacheln auf jedem
Gerät (auch vom Phone) an- und ausschalten und sortieren; Familien-Geräte sehen die
Kacheln wie den übrigen Status nur lesend.

## Als App installieren

locAIdash am Phone öffnen und *Zum Startbildschirm hinzufügen* wählen (Android:
Browsermenü → *App installieren*; iPhone: Teilen → *Zum Home-Bildschirm*). Das
Phone muss dem locAIdash-Zertifikat vertrauen (siehe [HTTPS](#https)), sonst
erlaubt der Browser den Service Worker nicht.

## Testmodus (Trockenlauf)

Mit `"dry_run": true` in `config.json` startet oder stoppt locAIdash nichts. Jede
Aktion, der Speed-Test und die Sicherung melden nur, was sie tun würden, samt den
genauen, fest hinterlegten Befehlen. Praktisch zum Ausprobieren oder zum Testen
von Änderungen.

## Passwort und Sperre

Gekoppelte Geräte melden sich mit ihrem eigenen Schlüssel an (siehe
[Sicherheitsmodell](#sicherheitsmodell)); das gemeinsame Passwort nutzt der PC selbst (`127.0.0.1`) und
es dient als optionaler Ersatz für Admin-Geräte. Ein langes Passwort verwenden
(mindestens 16 Zeichen), gespeichert in der Datei, auf die `password_file` zeigt.

- 5 falsche Passwort-Versuche von einer IP sperren diese IP für 15 Minuten.
- 30 falsche Passwort-Versuche insgesamt sperren alle Passwort-Anmeldungen, die
  nicht vom PC selbst kommen, für 15 Minuten.
- Sitzungen gelten 12 Stunden (`session_hours` in `config.json`). Sie liegen nur
  im Speicher: Nach einem Neustart von locAIdash sind alle Anmeldungen
  vergessen. Gekoppelte Geräte melden sich danach automatisch mit ihrem
  Schlüssel an; der PC braucht wieder sein Passwort.
- Cookies sind HttpOnly, SameSite=Strict und Secure.

Die Passwortdatei liegt als Klartext auf der Platte. Sie gehört außerhalb des
Repository-Ordners, und nur dein eigenes Windows-Konto soll sie lesen dürfen
(z. B. mit `icacls <Datei> /inheritance:r /grant:r "%USERNAME%":F`).

## CSRF und Browser-Schutz

- Jeder zustandsändernde POST braucht ein CSRF-Token der Sitzung.
- Anmeldung und Kopplung nutzen ein Double-Submit-Token (`lcsrf`).
- POSTs von anderen Origins werden abgelehnt.
- Eine strenge Content-Security-Policy mit Script-Nonces pro Seite ist gesetzt.
- `allowed_hosts` schützt vor DNS-Rebinding. Halte die Liste aktuell: Ist sie
  leer und locAIdash bindet an etwas anderes als localhost, warnt es beim Start.

## Ressourcenverbrauch

Der Server ist ein einzelner Python-Prozess (gestartet mit `pythonw`, ohne
Konsolenfenster). Er braucht typischerweise etwa **35 MB RAM**. Live-Werte
werden nur abgefragt, solange eine Browserseite offen ist. Für die
Verlaufsgrafiken läuft im Hintergrund alle 30 Sekunden eine `nvidia-smi`-Abfrage
(`history.interval_s`).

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
| `tls.ca` | Öffentliches CA-Zertifikat unter `/ca.crt` (Standard `data/tls/locaidash-ca.crt`) |
| `tls.extra_san` | Zusätzliche DNS-Namen für das Zertifikat, zum Beispiel `my-pc` |
| `pair_host` | Hostname im Kopplungs-QR-Code (Standard: erster nicht-lokaler Eintrag in `allowed_hosts`) |
| `roles` | `family_can_start_models`, `family_can_speedtest` (beide standardmäßig `false`) |
| `history` | `interval_s` (Standard 30) und `hours` (Standard 6) für die Grafiken |
| `vram_overhead_mib` | Wird für die VRAM-Schätzung zur Dateigröße addiert (Standard 1500) |
| `vram_estimates_mib` | Optionale feste VRAM-Schätzungen pro Modelldatei |
| `backup` | `script`, `args` und `target_dir` deines eigenen Sicherungsskripts (optional); `options` ordnet die Haken des Sicherungs-Dialogs den Schaltern deines Skripts zu (`basalt_all`, `qwen_skip`, `wsl`) |
| `dry_run` | `true` = Testmodus, nichts wird gestartet oder gestoppt |
| `sources` | `order` und `disabled` (Liste von Quellen-IDs), normalerweise über die Seite *Quellen* gesetzt |
| `paths.basalt_models_dir` | Basalt-Modellordner (Standard `<basalt_root>\models`) |
| `paths.opencode_desktop` | Pfad zur OpenCode-Desktop-App `OpenCode.exe` (Standard: `%LOCALAPPDATA%\Programs\ai.opencode.desktop\OpenCode.exe`) |
| `tiles` | Eigene Status-Kacheln (experimentell): Liste mit `id`, `type` (`http`, `tcp`, `service`, `process`), `name`, `target`, optional `expect`; normalerweise über die Seite *Quellen* gesetzt |
| `engine_exclusive` | `true` (Standard) = nur eine Engine hält ein Modell; `false` = Sperre aus, VRAM-Prüfung warnt nur. Änderbar auf dem Hauptbildschirm oder der Seite *Quellen* durch einen Admin (auch am Phone) |
| `engines` | Hinzugefügte KI-Engines (experimentell): Liste mit `id`, `type` (`ollama`, `llamaswap`, `lmstudio`, `llamacpp`, `openai`), `name`, `base_url` (`http://127.0.0.1:<Port>`), optional `api_key_file`; normalerweise über die Seite *Quellen* gesetzt |
| `ui.hide` | Auszublendende Dashboard-Bereiche: `overview`, `engines`, `services`, `history`, `logs`; leer (Standard) = alles sichtbar. Normalerweise über die Seite *Quellen* (Karte *Bereiche*) durch einen Admin gesetzt; Hero und Meldungsleiste bleiben immer sichtbar |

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
Fremdcode, Lizenzen der optionalen Integrationen) stehen in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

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
Mit Unterstützung von Grok Bot erstellt. Große Teile dieses Projekts wurden mit Hilfe
eines KI-Assistenten (Grok Bot) geschrieben. Das Logo wurde mit einem
KI-Bildgenerator erstellt (Created with Grok Bot). Die letzten Fixes und Tests wurden
mit OpenCode und dem Modell Qwen4 35B A3B (Basalt) gemacht. Der Code wurde vom
Maintainer geprüft und getestet.

### Marken
Basalt, Strata, Open WebUI, SearXNG, OpenCode, Ollama, llama.cpp, llama-swap,
LM Studio, OpenAI, Ko-fi, NVIDIA, AVM/Fritz!Box, GitHub u. a. sind Marken ihrer jeweiligen Inhaber und werden nur zur Beschreibung der
Kompatibilität genannt. Keine Verbindung zu oder Billigung durch diese Inhaber.
Siehe auch [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Mitwirken und Sicherheit
Siehe [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) und
[CHANGELOG.md](CHANGELOG.md) (englisch).

## Unterstützung

[Spendiere Topse auf Ko-fi einen Kaffee](https://ko-fi.com/topse), wenn du die
Weiterentwicklung unterstützen möchtest (freiwillig; kein Anspruch auf
Funktionen, Support oder eine andere Lizenz).
