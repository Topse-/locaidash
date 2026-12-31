# Dashboard — Live-Werte, Verlauf und Protokoll

Das Dashboard startet mit einem **Kopfbereich**, der auf jedem Tab sichtbar
bleibt: die Leistungs-Ringe mit GPU-Temperatur und Aufnahme, das aktuelle
Modell und eine Leiste der laufenden Dienste. Sein ⚙-Knopf öffnet
*Darstellung und Konto* — Farbe (Ember/Neon), Form (eckig/rund), Breite
(normal/breit/voll) und Höhe (normal/voll) am PC, auch frei
mit der Maus an der Ecke unten rechts (Doppelklick stellt zurück), Größe (70 bis 200 %) und Schrift, pro
Gerät gemerkt und auch auf den Seiten *Quellen*, *Geräte*, Anmeldung und Kopplung
verwendet. Daneben (am Phone darunter) organisieren **fünf Tabs** den Rest — **Steuerung
(Engines + Dienste) · Chat · OpenCode · Benchmark · Verlauf + Protokoll**. Der System-Block (nur
Admin) bündelt AI Full Stop und die Energie-Aktionen und lässt sich per Kopf
ein- und ausklappen; die Sicherung sitzt im ⚙-Menü. Ein Bereich nach dem
anderen, bei jeder Fenstergröße und mit mehr Engines nutzbar; der zuletzt
benutzte Tab bleibt gemerkt. Bereiche lassen sich einzeln per `config.json`
ausblenden (Schlüssel `ui.hide`, verwaltet auf der Seite *Quellen* im ⚙-Konto-
Menü, Karte *Bereiche*).

<p align="center">
  <img src="../../docs/screenshots/gear-menu.png" alt="Das ⚙-Menü „Darstellung und Konto“ offen über dem Tab Steuerung" width="700">
</p>
<p align="center">
  <sub><b>⚙-Menü</b> — Abmelden, Sprache, Quellen, Geräte, Zertifikat und Sicherung mit letztem Lauf, dazu Farbe, Form und Schrift (Bild auf Englisch)</sub>
</p>

Verwandte Seiten: [Engines und Dienste](services.md) · [Chat](chat.md) ·
[Bibliothek](library.md) · [Phone und Zugang](access.md) ·
[Sicherheit](security.md) · [Konfiguration](configuration.md)

## Live-Werte und Übersicht

- **Live-Leistung** (`nvidia-smi`): Doppelringe für VRAM + RAM mit
  GPU-Temperatur und Aufnahme in der Mitte, GPU- und CPU-Last als Werte darunter;
  die Verlaufs-Graphen liegen im Tab *Verlauf + Protokoll*.
- **Aktuelles Modell** im Kopfbereich, dazu der
  eingebaute **Speed-Test** (tok/s) im Tab *Benchmark*. Die Auswahl
  bietet **Text** (den konfigurierten `speedtest.prompt`), **Chat**, **JSON**
  und **Vorfüllung** (eine Assistenten-Fortsetzung). Jeder Test sendet eine
  vom Nutzer ausgelöste Anfrage an `/v1/chat/completions`. Die letzten 50
  Ergebnisse werden lokal in `data/speedtests.json` gespeichert; die Verlaufsliste
  zeigt die letzten acht, neueste oben, mit der Benchmark-Art in jeder Zeile. Ein
  tok/s-Wert, den die Engine nicht exakt gemessen hat, bekommt den Zusatz
  „· geschätzt".
- **Speicher und Laufwerke**: die Übersicht zeigt belegten und gesamten RAM
  sowie VRAM. Die Laufwerksansicht listet freien und gesamten Speicher der
  erkannten festen Laufwerke; entfernbare, Netz- und optische Laufwerke werden
  übersprungen. Der Haken *Speicher anzeigen* im Zahnrad-Menü blendet diese
  Ansicht ein oder aus; die Auswahl wird pro Gerät gespeichert und ist standardmäßig an.
  Darunter zeigt die Ansicht die von Windows gemeldeten **physischen Festplatten**
  (Nummer, Medientyp, Größe, Zustand) als kurze Zeilen, zum Beispiel
  „SSD 3 · 932 GB · in Ordnung“. Die Abfrage (`Get-PhysicalDisk`) läuft in einem
  Hintergrund-Thread beim Start und danach alle sechs Stunden (nach einem Fehlschlag
  nach 15 Minuten), mit 30 Sekunden Zeitlimit; ein Status-Request wartet nie darauf. Ein unbekannter Wert, eine
  fehlgeschlagene Abfrage und der Zustand vor dem ersten Ergebnis erscheinen als
  *unbekannt*, nie als *in Ordnung*. Weicht der Zustand von *in Ordnung* ab, wird
  das je Festplatte einmal ins Aktionsprotokoll geschrieben. Verschleiß, Temperatur
  und Fehlerzähler (`Get-StorageReliabilityCounter`) fehlen bewusst: sie brauchen
  Administratorrechte, die locAIdash nicht anfordert. Physische Festplatten sind
  keine Laufwerksbuchstaben; die Ansicht sagt nicht, welcher Buchstabe zu welcher
  Festplatte gehört.
- **Dienstleiste** (Kopfbereich): kompakter Zustand von Basalt, Strata,
  Open WebUI, SearXNG und OpenCode (Phone, Desktop). Hinzugefügte KI-Engines und
  Status-Kacheln erscheinen dort von selbst, solange sie laufen; die Leiste wächst
  mit, ab 17 Einträgen zeigt ein Knopf den Rest. Die WSL-Zeilen (WSL, Odysseus, WSL SearXNG, WSL Ollama)
  erscheinen nur, wenn das optionale **WSL-Modul** aktiviert ist (neu in
  0.4.0, standardmäßig aus); locAIdash startet WSL niemals selbst.
- **Meldungsleiste** (unten in jeder Ansicht, auch im Vollbild-Chat): Ergebnisse
  und Fehler mit Uhrzeit, die neueste oben. Sie behält die letzten 50 Meldungen
  der geöffneten Seite, zählt Wiederholungen und lässt sich mit × leeren.
- **Eigene Status-Kacheln (experimentell, neu in 0.3.0)**: zeigen den Zustand
  eigener lokaler Dienste mit Ampel und Antwortzeit (nur Anzeige). Siehe
  [Eigene Status-Kacheln](#eigene-status-kacheln-experimentell).
- **Eigene Links**: persönliche Lesezeichen auf dem Steuerung-Tab, verwaltet auf
  der Seite *Quellen*. Siehe [Eigene Links](#eigene-links).

## Eigene Links

Auf dem **Steuerung-Tab** werden eigene Lesezeichen als Liste angezeigt.
Verwaltet werden sie auf der Seite *Quellen* (Karte *Eigene Links*; die Seite ist
nur für Admins erreichbar): anlegen, bearbeiten, sortieren (↑/↓) und löschen
(mit Rückfrage).

- Höchstens **20 Links**. Name: 1–40 Zeichen. Adresse: `http://` oder `https://`
  mit Host, höchstens 500 Zeichen, ohne Leerzeichen, Steuerzeichen und ohne
  Benutzerdaten — alles andere wird abgelehnt.
- Pro Link lässt sich einstellen, ob er für **Familie** sichtbar ist.
  Familien-Geräte erhalten nur die markierten Links; das filtert der Server.
- Der Server **ruft die Links nie ab** — sie öffnen sich nur im Browser
  (neuer Tab). Gespeichert werden sie in `data/links.json`.

## Eigene Status-Kacheln (experimentell)

> [!WARNING]
> **Experimentell, noch nicht ausreichend getestet.**

Auf der Seite *Quellen* kannst du **direkt am PC (`127.0.0.1`)** Status-Kacheln aus
vier festen Prüf-Typen anlegen. Solange sie antworten, stehen sie in der
Dienstleiste (grün oder gelb); die Seite *Quellen* zeigt auch die Antwortzeit. Kacheln sind **nur Anzeige**: Es gibt keine Neustart-Knöpfe und keine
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

## Quellen (Einstellungsseite)

> [!WARNING]
> **Experimentell:** Das Hinzufügen weiterer Quellen, KI-Engines (Ollama,
> llama.cpp / llama-swap, LM Studio, allgemeine OpenAI-kompatible Server) und
> eigener Status-Kacheln auf der Seite *Quellen* ist **noch nicht ausreichend
> getestet**. Bitte mit Vorsicht nutzen und das Ergebnis im Dashboard prüfen.

Die Seite *Quellen* (`/settings`, nur Admins) erkennt, welche Quellen installiert
sind — Basalt, Strata, Open WebUI, SearXNG und OpenCode — anhand ihrer bekannten
Dateien und Ports (nur lesend).

<p align="center">
  <img src="../../docs/screenshots/sources-masked-version.png" alt="Seite Quellen: die Liste der Quellen, bei Basalt sind die Pfade aufgeklappt" width="700">
</p>
<p align="center">
  <sub><b>Quellen</b> — Reihenfolge, Sichtbarkeit und die einklappbaren Pfade je Quelle (Beispieldaten, auf Englisch)</sub>
</p>

Die Seite ist in einklappbare Abschnitte gegliedert: **KI-Engines**,
**Dienste**, **Eigene Kacheln**, **Eigene Links**, **Updates und Version**,
**Ansicht** (Bereiche ausblenden) und **Hilfe zu Meldungen**. Nur *KI-Engines* ist standardmäßig offen; der Zustand
wird im Browser gemerkt. Die Pfeile verschieben eine Quelle nur innerhalb
ihres Abschnitts. Häkchen und Pfeile speichern sofort, Eingetipptes (Pfade,
Ports, Adressen) erst mit *Speichern* im jeweiligen Formular. Meldungen
erscheinen immer am unteren Rand. Der Abschnitt **Hilfe zu Meldungen**
erklärt typische Meldungen (Bedeutung, woher sie kommen, was zu tun ist); ein
Suchfeld filtert die Einträge direkt im Browser.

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
vorkommen (bis zu 10) — siehe
[Hinzugefügte KI-Engines](services.md#hinzugefügte-ki-engines-experimentell); die
eigenen Status-Kacheln stehen oben; Dashboard-Bereiche werden im Abschnitt
*Ansicht* ausgeblendet (Schlüssel `ui.hide`, siehe
[Konfiguration](configuration.md)).

## OpenCode

<p align="center">
  <img src="../../docs/screenshots/opencode-list.png" alt="Tab OpenCode mit der Liste der Sitzungen" width="640">
</p>
<p align="center">
  <sub><b>OpenCode</b> — die Sitzungen auf dem PC mit Projekt, Modell und Zeit (Beispieldaten, Bild auf Englisch)</sub>
</p>

Der Tab *OpenCode* (nur Admin-Geräte) zeigt die Sitzungen auf diesem PC. Zuerst
wird der Hintergrunddienst benutzt, der Phone-Server ist die Reserve. Das
OpenCode-Programm am PC muss dafür nicht offen sein. Der Start-Knopf startet den
Hintergrunddienst (Admin-Aktion `opencode_service_start`). Sitzung öffnen, Nachricht
senden, abbrechen und Rückfragen sowie Formulare beantworten. Es gibt bewusst kein
„Immer erlauben“ — jede Freigabe gilt nur einmal. Eine offene Sitzung lässt sich
über den Knopf ⛶ im Kopfbereich groß anzeigen; der Knopf oder Esc beendet es wieder.
Unter dem Kopf zeigt der Modell-Knopf das aktuelle Modell und öffnet ein kleines
Panel zum Wechsel von Modell und Stufe. Die Liste kommt aus dem Ordner der
Sitzung; die Änderung gilt ab der nächsten Antwort und nur für diese Sitzung.
Auch die Listenzeilen nennen das Modell.
Rückfragen kommen von dem Server, mit dem der Tab gerade verbunden ist (steht unter
der Liste). Das OpenCode-Programm am PC nutzt denselben Hintergrunddienst, seine
Rückfragen erscheinen also auch hier. Läuft eine Sitzung über einen anderen Server,
zum Beispiel den Phone-Server, fragt sie nur dort nach. Die Zugangsdaten bleiben
im locAIdash-Prozess und werden nie an den Browser geliefert. Wie andere Bereiche
lässt sich der Tab über `ui.hide` ausblenden.

- **Statuszeile** über der Eingabe: bereit, wartet auf deine Antwort oder arbeitet, mit
  Modell, aktuellem Schritt und Zeit seit deiner Nachricht. Laufende Helfer-Sitzungen
  stehen darunter.
- **Schritte**: Werkzeuge und Denkschritte zwischen zwei Texten sind in einer Zeile
  zusammengefasst, zum Beispiel „12 Schritte · shell 5 · write 2“; ein Tippen zeigt sie.
  Auch die Einzelheiten einer Freigabe lassen sich einklappen, die Knöpfe bleiben sichtbar.
- **Bilder**: Der Knopf **+** (oder Einfügen) hängt bis zu vier Bilder pro Nachricht an.
  Große Bilder und andere Formate verkleinert der Browser zu JPEG; der Server nimmt PNG,
  JPEG, WebP und GIF bis je 1 MB an und gibt nur Bilddaten weiter, nie Dateipfade. Im
  Verlauf steht die Zahl der Anhänge, nicht das Bild.

OpenCode kann auf dem PC Dateien ändern und Befehle ausführen. Eine Freigabe am Phone wirkt
also genauso wie eine direkt am PC. Nachrichten gehen an das Modell der Sitzung; bei einem
Cloud-Modell sendet OpenCode sie an dessen Anbieter.

## Benchmark

<p align="center">
  <img src="../../docs/screenshots/benchmark.png" alt="Tab Benchmark mit Speed-Tests und Modellvergleich" width="640">
</p>
<p align="center">
  <sub><b>Benchmark</b> — Speed-Tests und Modellvergleich (Beispieldaten, Bild auf Englisch)</sub>
</p>

Der Tab *Benchmark* enthält den Speed-Test und den Modellvergleich.

- **Speed-Test-Verlauf**: die letzten 50 Ergebnisse werden mit kleinem Diagramm
  gespeichert; die Liste zeigt die letzten acht, neueste oben, mit der Benchmark-Art.
- **Modellvergleich**: eine Tabelle pro Modell mit dem letzten Speed-Test
  (tok/s, erstes Token), der Ladezeit bei erfolgreichen Basalt-/Strata-Starts,
  der VRAM-Schätzung für bekannte Modelle und einer Notiz pro Modellzeile
  (nur Admins, max. 200 Zeichen; eine leere Notiz entfernt sie). Gespeichert
  in `data/model-compare.json`, höchstens 100 Modelle; fehlende Speed-Werte
  werden aus der Speed-Historie gefüllt.

## Verlauf

<p align="center">
  <img src="../../docs/screenshots/history.png" alt="Tab Verlauf" width="640">
</p>
<p align="center">
  <sub><b>Verlauf</b> — Diagramme zu Temperatur, Aufnahme, Last und RAM/VRAM, Strom und Dienste-Ausfälle (Bild auf Englisch)</sub>
</p>

- **Verlaufsgrafiken**: GPU-Temperatur, Aufnahme, Last und RAM/VRAM der letzten
  1, 3 oder 6 Stunden. Alle 30 s in einen kleinen Ringpuffer in `data/`
  geschrieben; als Inline-SVG gezeichnet (keine Diagramm-Bibliothek, nichts
  aus dem Internet).
- **Längere Zeiträume**: 24 Stunden, 7 und 30 Tage. Dafür speichert locAIdash
  je 10 Minuten eine Zeile mit Mittel- und Höchstwerten in
  `data/metrics-long.json` und behält sie 31 Tage.
- **Strom**: kWh für heute, 7 und 30 Tage, mit `history.price_ct_kwh` auch in
  Euro. Gemessen werden **GPU** und **CPU** (Windows-Zähler *Energy Meter*, ohne
  Administratorrechte; nicht jeder PC hat ihn). Für Mainboard, RAM, Laufwerke,
  Lüfter und Netzteil-Verluste kommt der feste Zuschlag `history.base_w` dazu; die
  Anzeige heißt dann *geschätzt*. Den Zuschlag bestimmst du mit einer
  Messsteckdose: deren Wert minus GPU und CPU. Standby und Zeiten ohne locAIdash
  fehlen.
- **Dienste-Ausfälle**: wann Basalt, Open WebUI, SearXNG oder OpenCode (Phone)
  aufgehört haben zu antworten und wie lange. Geprüft wird einmal pro Minute, ob
  der Port offen ist; kürzere Ausfälle können fehlen. Dabei steht, ob kurz vorher
  eine Aktion über locAIdash lief. Strata wird nicht erfasst.
- **Warnungen**: Bleiben RAM, VRAM oder GPU-Temperatur etwa eine Minute an ihrer
  Grenze, erscheint oben ein gelber Hinweis (`alerts`, siehe
  [Konfiguration](configuration.md)).

## Protokoll

<p align="center">
  <img src="../../docs/screenshots/logs.png" alt="Tab Protokoll" width="640">
</p>
<p align="center">
  <sub><b>Protokoll</b> — was das Dashboard getan hat (hier auf Englisch)</sub>
</p>

- **Protokollansicht** (nur Admin): das Aktions-Protokoll und die
  Dienst-Protokolle, Geheimnisse werden maskiert.
- **Live-Schalter** (nur Admin, neben der Log-Auswahl): lädt das gewählte
  Protokoll alle 3 Sekunden, solange dieser Tab offen und die Seite sichtbar
  ist; bei jedem Seitenladen ist er wieder aus. Geladen wird nur das gewählte
  Protokoll; die Ansicht springt nur nach unten, wenn sie schon unten war.
- **Zertifikat herunterladen** (im ⚙-Menü, nicht mehr in diesem Tab):
  installiert das öffentliche CA-Zertifikat auf dem Phone, damit die
  Browser-Warnung entfällt (siehe [HTTPS](security.md#https)).

## Ressourcenverbrauch

Der Server ist ein einzelner Python-Prozess (gestartet mit `pythonw`, ohne
Konsolenfenster). Er braucht typischerweise etwa **35 MB RAM**. Live-Werte
werden nur abgefragt, solange eine Browserseite offen ist. Für die
Verlaufsgrafiken läuft im Hintergrund alle 30 Sekunden eine `nvidia-smi`-Abfrage
(`history.interval_s`).