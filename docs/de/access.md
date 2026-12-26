# Phone und Zugang

Verwandte Seiten: [Sicherheit](security.md) · [Chat](chat.md) ·
[Einrichtung](setup.md)

## Phone und Zugang

- **Als App installieren (PWA)** auf dem Startbildschirm des Phones. Der Service
  Worker speichert nur die Icons, das Manifest und eine statische Offline-Seite;
  Seiten und API-Antworten hinter der Anmeldung werden nie zwischengespeichert.
  (Die Phone-Screenshots stehen im [README](../../README.de.md).)
- **Rollen**: jedes gekoppelte Gerät ist *Admin* oder *Familie* (siehe
  [Rollen](#rollen)).
- **QR-Kopplung**: die Seite `/devices` am PC zeigt einen QR-Code mit
  Einmal-Link (Screenshot unten).
- **Deutsch und Englisch**, je nach Browsersprache, mit Umschalter; auch für die
  Rückmeldungen von Aktionen.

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

<p align="center">
  <img src="../../docs/screenshots/devices.png" alt="Geräte-Seite am PC: QR-Kopplung, eine wartende Anfrage und die gekoppelten Geräte mit ihren Rollen" width="700">
</p>
<p align="center">
  <sub><b>Geräte koppeln</b> — der Einmal-QR-Link (hier ein Beispiel), eine wartende Anfrage und die gekoppelten Geräte (Bild auf Englisch)</sub>
</p>

Die Freigabe funktioniert nur von einer Loopback-Verbindung am PC, ein Gerät im
LAN kann sich also nicht selbst freigeben. Sperrst du ein Gerät auf `/devices`,
ist sein Schlüssel sofort wertlos. Werden die Browserdaten des Phones gelöscht,
ist der Schlüssel weg und das Gerät muss neu gekoppelt werden. Der Passwort-Ersatz
ist nur für ein bereits gekoppeltes Admin-Gerät mit vorhandenem Schlüssel-Cookie
verfügbar.
Öffnest du die Kopplungsseite über
eine der eigenen LAN-Adressen des PCs statt über `127.0.0.1`, erscheint ein
Hinweis auf `https://127.0.0.1:<Port>/` (konfigurierter Port), wo du keinen Code
brauchst.

**Mit QR-Code:** Die Seite `/devices` zeigt einen QR-Code. Mit der Phone-Kamera
scannen; das Phone öffnet einen Einmal-Link (10 Minuten gültig, nur einmal nutzbar)
und die Anfrage erscheint am PC mit dem Hinweis *via QR*. Freigeben musst du sie
weiterhin dort. Der Link nutzt `pair_host` aus `config.json` oder den ersten
nicht-lokalen Eintrag in `allowed_hosts`. Die Kopplungsseite, `/devices` und
das ⚙-Menü auf dem Dashboard bieten außerdem *Zertifikat herunterladen*
an, damit du die öffentliche CA auf dem Phone installieren kannst (siehe
[HTTPS](security.md#https)).

## Rollen

Jedes gekoppelte Gerät hat eine Rolle, die du bei der Freigabe ausdrücklich
wählst; du kannst sie später auf `/devices` ändern:

- **Admin**: alles.
- **Familie**: sieht Status, Grafiken und das geladene Modell. Kann nicht
  herunterfahren, keine Dienste neu starten, keine Sicherung starten, keine
  Protokolle sehen und nichts einstellen. Optional darf sie Modelle starten
  (`roles.family_can_start_models`) und den Speed-Test nutzen
  (`roles.family_can_speedtest`); beides ist standardmäßig aus.

Der Server prüft die Rolle bei jeder Anfrage; ausgeblendete Knöpfe sind nur
Komfort. Geräte ohne gespeicherte Rolle (einschließlich Geräte, die vor
v0.2.0 gekoppelt wurden) erhalten die Rolle *Familie* mit den geringsten
Rechten. Ein Admin kann sie auf `/devices` ändern. Der PC selbst (`localhost`)
ist immer Admin.

## Als App installieren

locAIdash am Phone öffnen und *Zum Startbildschirm hinzufügen* wählen (Android:
Browsermenü → *App installieren*; iPhone: Teilen → *Zum Home-Bildschirm*). Das
Phone muss dem locAIdash-Zertifikat vertrauen (siehe
[HTTPS](security.md#https)), sonst erlaubt der Browser den Service Worker nicht.