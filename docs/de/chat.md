# Chat

Ein nativer Chat-Tab zwischen „Steuerung" und „Verlauf + Protokoll": Er spricht
direkt mit dem Modell, das gerade geladen ist (Basalt → Strata → deine eigenen
Engines) — ohne Open WebUI. Alles bleibt auf deinem PC und in deinem LAN/VPN —
mit einer Ausnahme, die der Chat selbst auslösen kann: Die Websuche darf die
Volltexte ihrer Treffer aus dem Internet laden (unten gekennzeichnet).

Verwandte Seiten: [Bibliothek](library.md) · [Engines und Dienste](services.md) ·
[Phone und Zugang](access.md) · [Sicherheit](security.md)

<p align="center">
  <img src="../../docs/screenshots/chat-en.png" alt="Chat-Tab am PC: eine Antwort mit Tabelle und Codeblock, darunter der Eingaberahmen mit den aktiven Optionen" width="700">
  <img src="../../docs/screenshots/chat-phone-en.png" alt="Chat am Phone im Vollbild" width="300">
</p>
<p align="center">
  <sub><b>Chat</b> — Antworten, Eingabe und aktive Optionen am PC, Vollbild am Phone (Beispieldaten, auf Englisch)</sub>
  &nbsp;
  <img src="../../docs/screenshots/chat-gear-phone-en.png" alt="Das Zahnrad-Menü des Chats am Phone" width="220">
</p>
<p align="center">
  <sub><b>Zahnrad-Menü</b> — oben die Modi, darunter die zugeklappten Gruppen</sub>
</p>
<p align="center">
  <img src="../../docs/screenshots/chat-account-settings.png" alt="Das Zahnrad-Menü des Chats am PC mit aufgeklappter Gruppe Basis" width="700">
</p>
<p align="center">
  <sub><b>Chat-Einstellungen</b> — dasselbe Menü am PC, <i>Basis</i> aufgeklappt</sub>
</p>
<p align="center">
  <img src="../../docs/screenshots/chat-picker.png" alt="Datei-Wähler im Eingaberahmen: ein abgelegtes Dokument des Chats ist für die nächste Nachricht gewählt" width="700">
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
  📎-Knopf. Für Dokumente gilt dasselbe Limit von 2,5 MB; größere JPEG-,
  PNG- und WebP-Bilder werden vor dem Upload verkleinert (siehe *Bilder* unten).
- **Spracheingabe** (nur Admin): Der Mikrofon-Knopf neben „+" nimmt auf dem
  Phone Sprache auf; eine lokale faster-whisper-Umgebung schreibt sie um, und
  der Text steht im Eingabefeld — zum Korrigieren, bevor er abgeschickt wird.
  Die Audio-Datei verlässt den PC nicht — keine Browser-Spracherkennung, keine
  Cloud.
  Einmalig einrichten: `templates/whisper/README.de.md` (eigene venv + Modell-
  Download, dann `chat.whisper` in `config.json`; standardmäßig aus). Alle
  Bausteine werden getrennt vom Nutzer installiert und stehen unter laxen
  Lizenzen (MIT/BSD); nichts wird mitgeliefert — siehe
  [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).
- **Kontext-Hinweis**: eine kleine Zeile im Eingaberahmen zeigt die grobe
  Kontextgröße des offenen Chats (≈ Zeichen/4 Tokens + Nachrichtenzahl) — ein
  Richtwert, keine Messung.
- **Zahnrad-Menü (⚙)**: neu aufgebaut (17.12.) — oben die Zeile *Modi* (siehe
  unten), dann die zugeklappten Gruppen *Basis* (Prompt pro Chat und der
  Temperatur-Regler, nur Admin, dazu die Web-Such-„Quellen", die Memory-Liste
  und die Prompt-*Sammlung*) und *Verwalten* (Chat-Ordner, Anheften — hält den
  Chat mit 📌 vorne in der Reiter-Zeile —, Bibliothek und eine Volltext-Suche
  über alle gespeicherten Chats); Drucken und Teilen hängen am Ende desselben
  Menüs. Prompts haben eine Priorität: Chat-Prompt > persönlicher Standard (im
  Zahnrad gesetzt, liegt in `data/chat-settings.json`) > mitgelieferter Standard.
- **Temperatur** (Zahnrad): Regler von 0,0 bis 1,5. Ohne eigenen Wert gilt der
  Standard des Modells (bei Qwen4 im Thinking-Modell 1,0 — die offiziell
  empfohlene Einstellung).
- **Modi (Zahnrad)**: Schalter, die **pro Gerät** gemerkt werden (17.12.: ein
  Satz für das ganze Gerät statt pro Chat — zuletzt benutzt gewinnt; alte
  Werte pro Chat werden einmal migriert) und, wenn sie die Antwort verändern,
  als kleine Schilder im Eingaberahmen stehen, solange sie aktiv sind
  (*Recherche*, *Ausführlich*, *CJK-Filter*, *Nur Bibliothek*, *Quellenangabe*):
  - „Recherche" gräbt in der Websuche tiefer: mehr Suchrunden, mehr Treffer als
    Kontext und Teilfragen statt einer einzelnen Suche. Sie hebt auch die
    Grenzen für die Volltexte an, die die Websuche aus dem Internet lädt:
    8 Seiten und 24.000 Zeichen statt 3–5 und 12.000;
  - „Ausführlich" erbittet eine lange, strukturierte Antwort statt der
    kurz-und-knappen Vorgabe;
  - „CJK-Filter" verbietet chinesische/japanische/koreanische Zeichen in der
    Antwort (Basalt ≥ 0.7.2, pro Anfrage `script_filter: ban-cjk`; ältere
    Engines ignorieren das Feld). Er wirkt nur, wenn die letzte Nutzerfrage als
    deutschsprachig erkannt wird — eine echte chinesische Frage behält ihre
    chinesische Antwort; englische Fragen bleiben unberührt.
  - „Folgefragen" (18.12., standardmäßig an): Nach einer Antwort schlägt das
    Modell zwei bis drei Folgefragen als antippbare Chips unter die Antwort
    (Admin- und Familien-Chats gleich).
  - „Autocomplete" (18.12., standardmäßig an, siehe unten);
  - „Nur aus der Bibliothek antworten" (18.12., standardmäßig aus, nur mit
    Bibliothek): strenger Modus — jede Frage durchsucht die Bibliothek, auch
    wenn der RAG-Schnell-Schalter aus ist.
  - „Antworten mit Quellenangabe" (18.12., standardmäßig aus): die Antwort
    nennt die benutzten Dokumente und Seiten.
- **Autocomplete** (18.12.): Beim Tippen öffnet sich über dem Eingabefeld ein
  Vorschlags-Menü — die eigenen gespeicherten Fragen (die *Sammlung*: einen
  Vorschlag mit dem Stern merken, mit dem Bleistift bearbeiten; die Gruppe
  *Basis* im Zahnrad listet alle Einträge) und die eigenen älteren Fragen aus
  **allen** Chats, nach Benutzung sortiert (Stufe 2, 18.12.: Admins bekommen
  ein lesendes Index über alle Admin-Chats auf dem PC, Familien-Geräte nur die
  eigenen lokalen Chats aus dem Browserspeicher). Pfeiltasten wählen,
  Tab/Enter übernimmt die Zeile, Esc schließt; eine Zeile „Neu anlegen"
  sichert den getippten Text. Der Speicher folgt der Rolle: Admin-Einträge
  liegen in `data/prompts.json` (alle Admin-Geräte synchronisieren darüber),
  Familien-Einträge bleiben im Browserspeicher des Geräts — nie auf dem Server.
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
  Chat-Apps). Bei echten Info-Fragen fragt locAIdash das lokale SearXNG ab und
  lädt danach die Top-Treffer-Seiten als Volltext nach — **eine von genau zwei
  Funktionen, die Inhalte aus dem öffentlichen Internet laden**
  (`chat_search_rounds` → `_chat_fetch_articles` → `_chat_fetch_page_text`):
  nur http/https-HTML-/Textseiten, keine PDFs, mit Größen-, Zeit- und
  Zeichen-Limits; hochgeladen werden nie Inhalte. Der Modus „Recherche"
  hebt nur diese Grenzen an (8 Volltexte und 24.000 Zeichen statt 3–5 und
  12.000). Eine kleine Zeile unter der Frage zeigt die Trefferzahl — oder eine
  klare Meldung, wenn keine Treffer da sind oder SearXNG nicht antwortet. Unter
  der Antwort erscheint eine Quellen-Liste mit Links zu den Treffern (wird pro
  Nachricht gespeichert). SearXNG muss das `json`-Format aktiviert haben; ohne
  SearXNG oder ohne Treffer läuft der Chat einfach weiter. Die „Quellen" im
  Zahnrad (nur Admin) nennen bevorzugte und ausgeschlossene Seiten — Einträge
  werden auf reine Hostnamen gekürzt (je höchstens 20). Öffnet der Admin den
  Chat-Tab, während SearXNG gestoppt ist, startet locAIdash es einmal pro
  Sitzung automatisch; ein kurzer Hinweis erscheint vorher.
- **Auffrischen & Identität:** Ein kleines ⟳ neben dem Websuche-Schalter lädt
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
  ein gescanntes PDF (ohne Textebene) liest eine optionale Texterkennung
  (OCR — einmalig einrichten: `templates/ocr/README.de.md`, dann `chat.ocr` in
  `config.json`). Ohne OCR bekommt der Scan eine klare Meldung — am besten
  das Foto anhängen, das Modell kann Bilder lesen. Große Dokumente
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
  Frage eine Datei, nimmt sie diese, und eine knappe Auswahl („die
  zweite") behält das Thema der vorherigen Frage bei. Neben dem Chat-Eingabefeld
  listet ein kleiner Datei-Wähler die abgelegten Dokumente des Chats — die
  Auswahl wandert mit der nächsten Nachricht mit, das Modell befragt dann
  genau diese Datei. Bilder werden beim Namen
  genannt (ihre Daten nie erneut gesendet), und eine ehrliche Marker-Zeile sagt
  dem Modell genau, was es sieht. Nur Admin-Chats — Familien-Chats bleiben im
  Browser, es wird nichts serverseitig gespeichert.
- **Große Dokumente und die Bibliothek**: Dokumente über dem Anhang-Limit von
  2,5 MB, Ordner-Importe und die lokale RAG-Suche gehören zur Bibliothek —
  siehe die Seite [Bibliothek](library.md) (ihr Knopf „Link laden" ist die
  zweite Funktion, die aus dem öffentlichen Internet lädt).
- **Umlaut-Chips**: Auf englischer Tastatur `ae`, `oe` oder `ue` im Wort tippen
  und den vorgeschlagenen Chip antippen für ä/ö/ü — im Chat-Eingabefeld, im
  Prompt-Feld und im Memory-Textfeld. Ersetzt wird nie automatisch.
- **Bilder**: Der Bild-Knopf erscheint nur, wenn das geladene Modell in
  `chat.vision_models` in `config.json` steht. Akzeptiert werden `.jpg`,
  `.jpeg`, `.png`, `.gif`, `.webp` und `.bmp`. Dateien bis 2,5 MB werden
  unverändert gesendet. Größere JPEG-, PNG- und WebP-Bilder werden vor dem
  Upload verkleinert und als JPEG neu kodiert; größere GIF- und BMP-Dateien
  werden abgelehnt.
- **Eine Antwort gleichzeitig**: Läuft eine Antwort, wird ein zweiter Versand
  mit „Belegt"-Hinweis abgelehnt (keine Warteschlange). Ohne geladenes Modell
  zeigt der Tab den Weg zu „Engines".