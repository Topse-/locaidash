# Bibliothek (lokales RAG)

> [!WARNING]
> Die lokale Bibliothek (RAG) ist noch **nicht vollständig getestet**.
> Behandle sie als experimentell.

Die Bibliothek ist ein **von Admins verwalteter**, optionaler Dokumentenspeicher
mit lokaler Suche (RAG). Sie ist **eine gemeinsame Ablage für alle Chats**:
Admins durchsuchen die vollständige Bibliothek; Familien-Geräte durchsuchen
nur Dokumente, die für alle freigegeben sind. Unterordner sind Themen. Die
Dateien liegen unter `data\rag\bibliothek`. Sie ergänzt die Anhänge des Chats
(Limit 2,5 MB): Größere Dateien und ganze Ordner liegen hier. Die Chat-Seite
ist unter [Chat](chat.md).

Verwandte Seiten: [Chat](chat.md) · [Einrichtung](setup.md) ·
[Konfiguration](configuration.md)

## Große Dokumente: Upload und PC-Pfad

Dokumente über dem Anhang-Limit von 2,5 MB (`.txt`, `.md`, `.docx`, `.pdf`,
`.htm`, `.html`) werden nicht mehr abgelehnt, wenn die Bibliothek aktiv ist —
sie landen stattdessen dort, mit Fortschritt und Status-Chip (wartet → wird
indexiert → bereit; bis zu 500 MB pro Dokument). Upload und PC-Import
können ein Thema wählen: einen Unterordner der Bibliothek, bei Bedarf neu
angelegt. Ein Knopf „Vom PC-Pfad" (nur Admin) importiert einen ganzen Ordner
statt hochzuladen: Pfad eintippen, der Server durchläuft ihn und kopiert die
erlaubten Dokumente selbst — Unterordner bleiben erhalten (tiefstens 8
Ebenen), symlinks und versteckte Dateien werden ignoriert, höchstens 200
Dateien pro Import. In der Bibliothek lassen sich Dokumente umbenennen und
löschen; Umbenennen ändert nur den Anzeige-Namen in der Datenbank — die Datei
auf der Platte behält ihren Namen.

## Fotos und Scans: Texterkennung (OCR)

Die Bibliothek nimmt auch Fotos an — `.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`
und `.gif` — und macht sie durchsuchbar: eine optionale Texterkennung (OCR)
liest sie auf der **CPU** ein (RapidOCR + PP-OCRv6-Modelle, eigene venv;
einmalig einrichten: `templates/ocr/README.de.md`, dann `chat.ocr` in
`config.json`). Dasselbe gilt für gescannte PDFs: Hat ein PDF keine Textebene,
fällt die Indexierung auf OCR zurück. Ohne OCR bleibt der Eintrag mit einer
klaren Meldung („OCR ist nicht bereit") stehen — die Datei ist dann nicht
durchsuchbar. Nie Cloud: die Bilder verlassen den PC nicht, die GPU bleibt
frei.

Findet die OCR in einem Bild keinen Text (oder ist OCR nicht eingerichtet) und
ist auf dem PC ein **bildfähiges Modell** geladen (Basalt meldet `images` in
`/health`), schreibt dieses Modell als letzte Ausweichmöglichkeit eine kurze, sachliche
Bildbeschreibung — so bleibt auch ein Bild ohne Text durchsuchbar. Die
Beschreibung wird wie normaler Text indexiert (so handhaben es auch andere RAG-
Systeme). Ohne bildfähiges Modell bleibt es bei der klaren Meldung. Nie Cloud:
das Bild verlässt den PC nicht.

## Link laden (nur Admin) — eine Seite aus dem Internet

Ein Feld „Link laden" im Bibliotheks-Panel lädt **eine Web-Seite aus dem
öffentlichen Internet** in die Bibliothek und indexiert sie wie einen Upload.
Das ist ein separater, vom Nutzer ausgelöster Internet-Download, wie der
Volltext der Websuche im [Chat](chat.md). Nur
öffentliche http/https-Adressen: Der Host muss sich auflösen, und jedes Ziel
einer Weiterleitung wird neu geprüft (`rag_url_check` lehnt private,
Loopback- und Link-Local-Adressen ab — ein SSRF-Schutz); der Download selbst
läuft über `rag_url_fetch` mit Größen-Limit. Neuer Endpunkt `POST
/api/rag/link`.

## RAG aktualisieren: ein Ordner-Scan (nur Admin)

Der RAG-Block im Zahnrad-Menü hat den Knopf „RAG aktualisieren". Er
vergleicht einen Ordner vom PC mit der Bibliothek — in zwei Schritten. Zuerst
zählt der Scan nur (neu, geändert, unverändert), ohne etwas zu kopieren. Gibt
es geänderte Dateien, fragt die UI einmal für den ganzen Stapel: „N geänderte
Dateien — alle neu einlesen?" Mit Ja werden sie neu eingelesen, mit Nein
bleibt, was in der Bibliothek liegt. Danach kopiert der zweite Schritt jede
neue Datei (immer ohne Rückfrage) und bei Ja auch jede geänderte Datei in die
Bibliothek; unveränderte Dateien werden still übersprungen. Eine geänderte
Datei überschreibt ihre Bibliothekskopie an ihrer Stelle — gleicher Eintrag,
gleicher Pfad. Neue Dateien landen unter der Bibliothekswurzel oder im
gewählten Thema, ihre Scan-Unterordner-Struktur bleibt erhalten. Dieselbe
Datei am selben PC-Pfad ist dieselbe Datei; derselbe Name in einem anderen
Ordner ist eine neue Datei. Limits wie beim Import: erlaubte Endungen,
Pro-Datei-Limit, höchstens 200 Dateien, Tiefe 8, keine symlinks. Der
Index-Fortschritt läuft wie beim Stapel-Upload („Dokument X von Y").

## Suche: Vektorsuche plus Stichwort-Netz

Indexiert wird alles lokal — eigene venv, Einbettungs-Modell auf der CPU (die
GPU bleibt frei), abgelegt in `data/rag.sqlite3` — und Fragen im Chat
durchsuchen die Bibliothek automatisch; jeder Treffer zieht eine ehrliche
Quellen-Zeile (Thema, Dokument, Seite) in den Kontext mit.
Eine Frage trifft jetzt auch die Textbausteine **wortgleich** (18.12.): ein
Sicherheitsnetz für Fachbegriffe und Fehler-Codes, die das Einbettungs-Modell
schlecht einordnet („Antastzyklus"). Deutsche und englische Füllwörter zählen
nie; seltene Wörter bestimmen das Ranking. Stichwort-Treffer, die die
Vektorsuche verpasst hat, werden danachgehängt (höchstens vier), jeder mit
derselben ehrlichen Quellen-Zeile. Keine neue Abhängigkeit: Sie läuft über die
Textbaustein-Zeilen, die die Vektorsuche schon geladen hat. Die Chat-Modi
„Nur aus der Bibliothek antworten" und „Antworten mit Quellenangabe" (siehe
[Chat](chat.md)) steuern, wie streng jede Frage aus der Bibliothek beantwortet
wird.

## Familien-Geräte

Familien-Geräte können nur Dokumente durchsuchen, die ausdrücklich für alle
freigegeben sind. Die Verwaltung der Bibliothek bleibt nur Admins vorbehalten;
der Freischalt-Schalter pro Dokument liegt im Bibliotheks-Dialog (Zahnrad-Menü
→ RAG).

## Einrichtung (einmalig)

`templates/rag/README.de.md` (eigene Python-Umgebung + einmaliger
Modell-Download ~1,1 GB; indexierte Dateien bleiben lokal. Der gesondert
gezeichnete Knopf „Link laden" kann weiterhin eine öffentliche Seite laden, und
die optionale Update-Prüfung (beim Start, danach etwa täglich) lädt nur Release-Metadaten), dann `chat.rag` in
`config.json`; standardmäßig aus. Wer Fotos und
Scans durchsuchbar will, richtet zusätzlich `templates/ocr/README.de.md` ein
(eigene venv; die Modelle sind im RapidOCR-Paket enthalten) und setzt `chat.ocr` — auch das standardmäßig
aus. Alle Bausteine werden getrennt vom Nutzer installiert und stehen unter
laxen Lizenzen (MIT / Apache / BSD); nichts wird mitgeliefert — siehe
[THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).