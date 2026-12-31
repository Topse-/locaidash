# Engines und Dienste

Verwandte Seiten: [Dashboard](dashboard.md) · [Chat](chat.md) ·
[Einrichtung](setup.md) · [Konfiguration](configuration.md)

## Engines

<p align="center">
  <img src="../../docs/screenshots/engines.png" alt="Engines im Tab Steuerung" width="640">
</p>
<p align="center">
  <sub><b>Engines</b> — die Sperre, Basalt und Strata; hinzugefügte Engines stehen dazwischen (Bild auf Englisch)</sub>
</p>

- **Modellauswahl**: listet die Modelle in `C:\basalt\models`, zeigt den
  geschätzten VRAM-Bedarf neben dem freien VRAM und startet das gewählte Modell
  mit einem Tippen. Geladene Modelle rücken nach oben und werden vorausgewählt
  (neu in 0.4.0). Hält Strata gerade ein Modell, fragt locAIdash nach und stoppt
  Strata, bevor Basalt startet, solange die exklusive Sperre aktiv ist. Ist die
  Sperre aus, dürfen Basalt und Strata gleichzeitig laufen. Läuft Basalt schon,
  lehnt locAIdash den Start eines anderen Basalt-Modells ab und bittet dich, es
  zuerst zu stoppen. Nichts wird automatisch gestoppt und kein
  Konfigurationswert geändert. Läuft das gewählte Modell, zeigt der
  Startknopf „Läuft“ und ist gesperrt, und eine Hinweisleiste darunter
  erklärt, es zuerst zu stoppen.
- **Basalt**: Start / Stopp; ein anderes Modell wählst du über die Modellauswahl. Unterstützt Basalt 0.7 (neu in
  0.4.0): Modelle mit eigenen Flaggen liegen in separaten
  `basalt_config.<name>.json`-Dateien, und die Basalt-Ampel unterscheidet die
  Zustände — „Aktiv“ (Modell geladen), „lädt …“ und „Server läuft, kein Modell
  geladen“.
  Basalt Desktop wird bisher nicht unterstützt: locAIdash beendet nur den
  Basalt aus seinem eigenen `basalt_root`; läuft ein Basalt außerhalb davon,
  zeigt locAIdash das an und beendet ihn nicht.
- **Strata**: zeigt das Modell, das Strata gerade bereitstellt (nur lesend), und
  startet die Strata-App. Ohne weitere Einrichtung wählst du das Modell in der
  Strata-App selbst. Optional kannst du ein Startskript konfigurieren
  (`paths.strata_start`): dann zeigt die Strata-Karte eine Modellauswahl, und
  der Startknopf startet Strata direkt mit dem gewählten Modell über die eigene
  Kommandozeile von Strata (`strata launch`, nur die konfigurierten Werte). Die
  Auswahl listet die konfigurierten `strata_models`-Einträge (sie gewinnen immer)
  plus die Modelle, die Strata aus seinen eigenen Laufkonfigurationen
  (`%LOCALAPPDATA%\Strata\install\strata-*.json`) und Familien-Tabellen
  (`setup.py`, nur als Text gelesen, nie ausgeführt) erkennt: Ein Modell wird
  nur gelistet, wenn jeder `--model`/`--pack`-Pfad aus seiner Laufkonfiguration
  existiert; unbekannte Familien werden übersprungen. `paths.strata_setup` kann
  auf `setup.py` zeigen. Ein Modell, das schon läuft,
  wird nie still ersetzt — dafür zuerst Strata stoppen. Siehe auch
  [Konfiguration](configuration.md). Der Stopp meldet, was tatsächlich geschah:
  Modell entladen, nichts geladen oder noch aktiv. Bleibt das Modell geladen,
  wird das als Fehler gemeldet.
- **Harte Sperre**: nur eine Engine darf ein Modell im VRAM halten. Für Rechner
  mit genug VRAM lässt sich die Sperre abschalten (Kästchen im Tab *Steuerung*
  oder auf der Seite *Quellen*, Schlüssel `engine_exclusive`).
- **Start-Sichtbarkeit**: Läuft ein Engine-Start, zeigt die Engine-Karte
  „startet … <Modell> · seit m:ss“ mit Spinner, und die andere Engine ist
  sofort auf allen Geräten gesperrt. Die Zeit zählt serverseitig, deshalb
  sehen alle Geräte denselben Stand; keine Prozentanzeige.
- **Hinzugefügte KI-Engines (experimentell, neu in 0.3.0)**: Ollama (auch WSL
  Ollama), llama.cpp-Server, llama-swap, LM Studio oder einen beliebigen
  OpenAI-kompatiblen Server auf der Seite *Quellen* hinzufügen. Die harte
  Sperre gilt für alle Engines. Siehe
  [Hinzugefügte KI-Engines](#hinzugefügte-ki-engines-experimentell).

<p align="center">
  <img src="../../docs/screenshots/model-start.png" alt="Engine-Karten während ein Strata-Modell startet" width="640">
</p>
<p align="center">
  <sub><b>Laufender Start</b> — Modellname und vergangene Zeit; die andere Engine ist gesperrt (Bild auf Englisch)</sub>
</p>

## Modell-Einstellungen und Updates

<p align="center">
  <img src="../../docs/screenshots/model-settings.png" alt="Modell-Einstellungen eines Strata-Modells mit Kontext und Nachdenken" width="640">
</p>
<p align="center">
  <sub><b>Modell-Einstellungen</b> — die Werte des letzten Starts und die Wahl für den nächsten, hier bei Strata (Bild auf Englisch)</sub>
</p>

- **Modellspezifische Einstellungen**: der einklappbare Bereich *Modell-Einstellungen*
  in der Modellauswahl zeigt die Werte für den nächsten Start. Basalt verwendet die
  gespeicherte Modellkonfiguration; gewählte Werte werden vor dem Start in diese
  Konfiguration gespeichert und dabei eine Sicherung mit Zeitstempel angelegt.
  **Bilder lesen** lässt sich bei beiden ein- und ausschalten; Basalt bietet „ein“ nur
  an, wenn die Modelldatei den Bildteil enthält. Bei Strata steht vor dem Wert des
  letzten Starts „zuletzt“. Strata
  verwendet die neueste echte Startdatei, danach die konfigurierte Installationsdatei
  und gespeicherte Auswahlen; fehlende Werte werden als „nicht gesetzt" angezeigt und
  können durch einen vorgeschlagenen Zielwert für den nächsten Start ersetzt werden.
  Das Startskript gibt `Context`, `Vision`, `Parallel`, `Kv`, `Mtp` und `Effort`
  (*Nachdenken*; nur Qwen4, Hy4, NemoChonk und Muse Glimmer) nur für diesen Start
  weiter und speichert sie nicht dauerhaft.
- **Nachdenken (Basalt)**: Die Auswahl *Nachdenken* (aus, niedrig, hoch, maximal)
  schreibt `reasoning-effort` in den Modell-Eintrag, mit Sicherung und
  *Ursprüngliche Werte* wie bei den anderen Einstellungen (braucht Basalt 0.4.1
  oder neuer). Für Mistral 5 und Qwen4 wird der dokumentierte Standard (*hoch*)
  angezeigt. *Aus* gibt es für Mistral 5 und Muse Glimmer nicht, weil Basalt es
  dort als *niedrig* behandelt. Die Wahl gilt ab dem nächsten Start für Anfragen,
  die selbst keine Stufe nennen.
- **Bei Inaktivität entladen (Basalt)**: Die Auswahl *Bei Inaktivität entladen*
  (aus, 15, 30, 60, 120 Minuten) schreibt `idle-unload` in den Modell-Eintrag, mit
  Sicherung und *Ursprüngliche Werte* wie bei den anderen Einstellungen. Nach dieser
  Zeit ohne Anfrage beendet Basalt den Engine-Prozess und gibt VRAM und RAM frei;
  Server und Port bleiben, die nächste Anfrage lädt das Modell wieder. *Aus* entfernt
  den Schlüssel und ist der Standard. Die Wahl gilt ab dem nächsten Basalt-Start
  (in Basalt 0.12.0 vorhanden).
- **Kontext, Zurücksetzen, Messwert**: Den Kontext wählst du aus 32k, 64k und 128k.
  Bei Basalt gelten Änderungen dauerhaft. Vor der ersten Änderung werden die Werte in
  `data/basalt-original.json` gemerkt; *Ursprüngliche Werte* (nur Admin) schreibt sie
  zurück. Änderungen aus der Zeit davor sind nicht erfasst. Nach einem neuen
  Basalt-Start zeigt der Bereich den belegten VRAM (Stand nach dem Start minus Stand
  davor, `data/basalt-vram.json`). In den Auswahllisten nennt Basalt den gespeicherten
  Wert, zum Beispiel *unverändert (niedrig)*. Bei geänderten Werten steht auch der
  ursprüngliche dabei (*Ursprünglich: …*). Bei Strata merkt sich der Browser deine
  Wahl pro Modell auf diesem Gerät; *keine Vorgabe* gibt für diesen Punkt nichts an.
- **VRAM-Schätzung und Passung**: Basalt verwendet eine feste Schätzung, falls
  konfiguriert, sonst Dateigröße plus Reserve; Teile, die die Einstellungen vom
  GPU-Laden ausschließen (Drafter mit `spec: 0`, Vision-Turm mit `vision: off`),
  werden von der Dateigröße abgezogen. Bei Strata hat ein konfigurierter Wert
  `strata_models[].est_mib` Vorrang; sonst verwenden Einzeldateien (`--model`)
  dasselbe Verfahren, während Pakete (`--pack`) oder nicht auflösbare Artefakte ohne
  diesen Wert neutral bleiben. Die Passungsanzeige vergleicht die Schätzung mit dem
  verfügbaren VRAM. Das ist eine Prognose, keine Startgarantie: Teile können im
  Arbeitsspeicher laufen, und der KV-Cache ist unbekannt. Übersteigt Basalts Schätzung
  den verfügbaren VRAM, kann ein Vorschlags-Dialog sichere Konfigurationsänderungen
  vor dem Start anbieten. Ein bereits geladenes Modell wird grün als „läuft gerade“
  angezeigt; die Schätzung färbt es nicht rot. Ein Basalt-Modell, das hier schon
  einmal geladen wurde, wird ebenso grün („bereits gelaufen“) angezeigt, da Basalt
  Teile in den RAM auslagern kann; gemerkt wird das lokal in `data/basalt-ran.json`.
  Bei Strata-Modellen stammt „bereits gelaufen“ dagegen aus echten Strata-Startdateien
  (Launch-Ordner, `paths.strata_launch`) und nicht aus dieser lokalen Datei.
  Bei aktivierter exklusiver Sperre ist Strata als „Gesperrt“ markiert, solange Basalt
  läuft; Schätzungen über dem verfügbaren VRAM werden ebenfalls rot markiert.
  Bei aktiver Sperre zählt zum verfügbaren VRAM auch der Speicher des Modells,
  das Basalt gerade hält, denn das Stoppen dieses Modells gibt ihn frei. Ist diese
  Menge unbekannt, bleibt die Passung offen, statt rot zu erscheinen.
- **Empfehlung**: die Modellauswahl schlägt das größte Basalt-Modell vor, dessen
  Schätzung passt, optional mit der zuletzt gemessenen tok/s-Zahl, und nennt das
  Modell, das Basalt gerade hält.
- **Engine-Updates**: Mit `updates.enabled` (Standard `true`) liest das Dashboard
  die lokalen Versionen und prüft beim Start und danach etwa einmal täglich
  Release-Metadaten für Basalt und Strata bei GitHub. Eine Version, die außerhalb
  von locAIdash geändert wurde (zum Beispiel in der Strata-Desktop-App), zeigt
  sich innerhalb von etwa einer Minute von selbst, ohne Anfrage bei GitHub.
  Fehler bleiben still. Strata bietet einen Update-Knopf,
  der nach Bestätigung `strata update` ausführt und das Update verweigert, solange
  Strata oder Basalt läuft. Er aktualisiert Engine und Control; die Desktop-App
  aktualisierst du separat in der Strata-App. Das Sternchen öffnet diese
  Erklärung. Sind Engine und Control schon aktuell und gibt es nur für die
  Desktop-App eine neuere Version, zeigt die Zeile nur den Hinweis
  „Engine aktuell · Desktop-App: v… in der Strata-App aktualisieren“ (ohne
  Knopf); die Control-Version wird aus `%LOCALAPPDATA%\Strata\components\control`
  gelesen, die neueste aus dem schon geladenen Release-JSON (keine zweite Anfrage).
  Admins können die Prüfung auf der Seite *Quellen* (`/settings`,
  Schalter „Update-Prüfung“) ausschalten; `updates.basalt` (Standard `true`)
  schaltet nur den Basalt-Teil ab: keine GitHub-Anfrage, kein Basalt-Knopf, die
  installierte Version bleibt sichtbar. Das verbirgt nur die Update-Funktion –
  es macht locAIdash nicht kompatibel mit der Basalt-Desktop-App.
- **Basalt aktualisieren (nur Admin)**: Die Basalt-Zeile bietet neben der
  Release-Seite einen „Aktualisieren"-Knopf; nach Rückfrage startet der Lauf. Er
  lädt das offizielle Windows-x64-Archiv der aktuellen Veröffentlichung von
  GitHub (`jesdga95/basalt`), prüft Größe und SHA-256-Prüfsumme und entpackt es
  in einen frischen Zwischenordner, der danach wieder entfernt wird. Vor dem
  Übernehmen sichert locAIdash jede überschriebene Datei in `basalt_root` unter
  `backup-v<alt>-<Zeitstempel>`; Konfigurationen (`basalt_config*.json`),
  Modelle (`models/`), `basalt-model.py`, `last-model.txt`, `.venv`,
  `cuda-libs` und `backup-*`-Ordner werden nie überschrieben. Hat sich
  `uv.lock` geändert, läuft danach `uv sync` (kann Python-Pakete von PyPI laden;
  ohne `uv` wird schon vorher abgelehnt). Zum Schluss prüft locAIdash die
  installierte Version und `basalt.exe --help` (kein Modell wird geladen);
  schlägt danach etwas fehl, werden alle gesicherten Dateien zurückgesetzt.
  Verweigert wird das Update, solange Basalt oder Strata läuft oder ein anderes
  Update läuft – und sofort, wenn `updates.basalt` in der Konfiguration
  ausgeschaltet ist. *Grenzen*: Die SHA-256-Prüfsumme stammt vom selben
  GitHub-Release — ein kompromittiertes GitHub-Konto würde die Prüfung bestehen
  lassen, denn die Release-Signatur wird nicht geprüft. Basalt Desktop wird
  nicht aktualisiert: aktualisiert wird nur das `basalt_root` von locAIdash.
- **„Update läuft"-Anzeige**: Solange ein Update läuft, das in locAIdash
  gestartet wurde, zeigt die betroffene Engine-Zeile „Update läuft …" mit dem
  Schritt (Download, Installation, Prüfung) statt der Knöpfe; die Start-Knöpfe
  von Basalt und Strata sind dann gesperrt, die Statusabfrage läuft weiter.
  Es läuft immer nur ein Update zur Zeit. Updates außerhalb von locAIdash zeigt
  das Dashboard nicht an.

## Dienste

<p align="center">
  <img src="../../docs/screenshots/services.png" alt="Dienste im Tab Steuerung" width="640">
</p>
<p align="center">
  <sub><b>Dienste</b> — Open WebUI, SearXNG, OpenCode Phone, OpenCode PC (Desktop & Terminal); jede Zeile bietet die Aktionen, die zum Zustand passen (Bild auf Englisch)</sub>
</p>

- **Dienste mit Ampel**: Open WebUI, SearXNG und OpenCode-Server — grün (Port
  offen und HTTP antwortet), gelb (Port offen, keine richtige Antwort), grau
  (aus) — mit Start / Neustart / Stopp über die konfigurierten Skripte. Eine Zeile
  zeigt nur die Aktionen, die zum Zustand passen; ist er unklar (gelb), bleiben
  alle sichtbar.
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
- **Sicherung im ⚙-Menü** (nur Admin, optional): Der Punkt „Sicherung" sitzt
  im Zahnrad-Menü unter „Zertifikat herunterladen" (19.12.) — nicht mehr als
  Karte in der linken Leiste. Ist nichts konfiguriert, bleibt der Punkt
  versteckt — sichere dann, wie es dir passt. Mit einem `backup`-Eintrag in
  `config.json` fragt der Punkt, was gesichert werden soll (Auswahl-Dialog,
  wenn `backup.options` dessen Schalter zuordnet), und zeigt den letzten Lauf
  mit Ergebnis direkt am Punkt. Außerdem listet er die Fehlerzeilen des
  letzten Sicherungs-Protokolls (höchstens 5) und warnt, wenn die letzte
  Sicherung 7 Tage oder älter ist. Läuft eine Sicherung, zeigt der Punkt einen
  Balken mit Prozent, GB (fertig/gesamt), Bezeichnung und Minuten seit Start,
  wenn das Skript Zeilen der Form `##P|<doneBytes>|<totalBytes>|<label>`
  ausgibt; Skripte ohne diese Zeilen verhalten sich genau wie bisher. Die
  Meldungsleiste unten zeigt dann auch eine Live-Zeile mit Prozent, Größe,
  vergangener Zeit und kleinem Balken. Das Zahnrad-Menü muss dafür nicht offen
  bleiben; die Zeile verschwindet, wenn die Sicherung endet. Mit
  `backup.selectable` (Standard `false`)
  listet der Dialog stattdessen die Teile auf, die dein Skript auf `-Liste`
  antwortet, samt Größen, rechnet die Summe gegen den freien Platz und merkt
  sich die letzte Wahl; gesichert wird dann nur die Auswahl über
  `-Auswahl id1,id2`. Einzelne Projekte stehen unter der eigenen Überschrift
  *Projekte*; neue Projekte sind von Anfang an angehakt.
  *Experimentell*: Dialog und Ergebnisanzeige
  hängen von den Schaltern und der Ausgabe deines eigenen Skripts ab — bei
  jedem Skript ist es nicht garantiert gleich.
- **AI Full Stop** (Hero): öffnet einen Dialog mit Ankreuz-Liste — Engines,
  Web (Open WebUI + SearXNG) und OpenCode Phone sind voreingestellt angehakt;
  die Desktop-App ist es nicht, ihr Eintrag warnt, dass laufende Sessions
  (auch Assistenten-Sessions) mit der App enden. WSL (falls aktiviert) stoppt
  immer mit und ist nicht im Dialog. Danach warnt das Dashboard, wenn noch
  VRAM belegt ist.
- **Energie**: Standby, Neustart und Herunterfahren (30 Sekunden Vorlauf),
  jeweils mit Bestätigung. Läuft ein Countdown, bietet ein Banner oben
  *Abbrechen* an. Der Pfeil unter AI Full Stop klappt die drei Knöpfe ein, der
  Kopf den ganzen System-Block — beides wird pro Gerät gemerkt.
- **Wieder da nach Neustart und Herunterfahren**: Beide nutzen die Windows-Varianten
  `shutdown /g` und `/sg`. Erlaubt Windows die automatische Anmeldung nach einem
  Neustart (Einstellungen → Konten → Anmeldeoptionen), meldet es sich beim nächsten
  Start an und sperrt den PC. Mit eingerichtetem Autostart ist locAIdash dann
  erreichbar, ohne dass jemand am PC ist. Sonst startet es erst nach deiner Anmeldung.
- **Wake-on-LAN**: locAIdash läuft auf dem PC, den es steuert, und kann ihn
  daher nicht aufwecken. Nutze dafür die Wake-on-LAN-Funktion deines Routers.
  Standby lässt das Wecken in Windows eingeschaltet. Probiere das Wecken einmal zu
  Hause aus, bevor du dich unterwegs darauf verlässt.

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
- **Speed-Test** verwendet zuerst das geladene Basalt-Modell, dann das
  geladene Strata-Modell und sonst ein geladenes Modell einer hinzugefügten
  Engine. Jede Engine muss den OpenAI-kompatiblen Endpunkt
  `/v1/chat/completions` bereitstellen.
- **Strata**: aktuelles Modell, Start-Knopf, Stopp über das bestehende Skript;
  eine Modellauswahl gibt es nur mit konfiguriertem Startskript (siehe oben).
- Rollen gelten wie gewohnt: Laden braucht Admin oder Familie mit
  `roles.family_can_start_models`; Entladen braucht Admin.
- Im Testmodus (`dry_run`) zeigen Laden und Entladen nur die genauen Anfragen, die
  gesendet würden.