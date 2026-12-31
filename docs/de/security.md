# Sicherheit

Verwandte Seiten: [Phone und Zugang](access.md) · [Einrichtung](setup.md) ·
[Konfiguration](configuration.md)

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
   `127.0.0.1` und (b) ein optionaler Ersatz für **Admin**-Geräte, die bereits
   gekoppelt sind und noch ihr Schlüssel-Cookie haben. Passwort-Anmeldungen werden
   für Familiengeräte und für Geräte ohne Kopplungsschlüssel abgelehnt und können
   nie die Rolle eines Geräts erhöhen. 5 falsche Passwort-Versuche von einer IP
   sperren diese IP für 15 Minuten; 30 falsche Versuche insgesamt sperren alle
   nicht-lokalen Passwort-Anmeldungen für 15 Minuten. Sitzungen nutzen HttpOnly-,
   SameSite=Strict- und Secure-Cookies und gelten standardmäßig 12 Stunden;
   danach meldet sich das Gerät mit seinem Schlüssel neu an. *Abmelden* beendet
   die Sitzung und schaltet die automatische Anmeldung aus, bis du dich wieder
   anmeldest. Abwägung: Wer das Schlüssel-Cookie eines Geräts kopiert (zum
   Beispiel von einem entsperrten, unverschlüsselten Phone), ist dieses Gerät,
   bis du es sperrst. Halte Geräte gesperrt und sperre verlorene Geräte sofort.
4. **CSRF** — jeder POST braucht ein CSRF-Token der Sitzung; Anmeldung und
   Kopplung nutzen ein Double-Submit-Token; POSTs von anderen Origins werden
   abgelehnt. Dazu kommt eine strenge Content-Security-Policy mit Script-Nonces.
5. **Nur feste Aktionen** — der Server führt eine feste Liste von Aktionen aus,
   niemals beliebige Befehle.
   Eine gewollte Ausnahme: Der Tab *OpenCode* (nur Admin-Geräte) gibt deine
   Nachrichten und Freigaben an OpenCode auf dem PC weiter, und OpenCode kann dort
   Dateien ändern und Befehle ausführen. Dabei gelten die eigenen Erlaubnis-Regeln
   von OpenCode, und Freigaben aus dem Tab gelten nur einmal. Brauchst du das nicht,
   schalte die Quelle OpenCode auf der Seite *Quellen* ab: Der Server lehnt diese
   Anfragen dann ab. Das Ausblenden des Tabs (`ui.hide`) entfernt nur die Anzeige.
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

Auf der Kopplungsseite, auf `/devices` und im ⚙-Menü auf dem Dashboard
gibt es den Knopf *Zertifikat herunterladen*. Er liefert nur
das öffentliche CA-Zertifikat unter `/ca.crt` (`data/tls/locaidash-ca.crt`, oder
`tls.ca`, falls gesetzt). Der private Schlüssel bleibt auf dem PC und wird nie
ausgeliefert. Auf dem Dashboard sehen den Knopf alle angemeldeten Rollen,
einschließlich Familie (schon gekoppelte Geräte überspringen die
Kopplungsseite). Beim ersten Aufruf musst du die Browser-Warnung einmal
bestätigen, danach kannst du die Datei herunterladen und installieren.

`make-cert.ps1` legt dasselbe öffentliche CA-Zertifikat zusätzlich als
`locaidash-cert.crt` auf den Desktop. Für das Phone nutze oben den Knopf
*Zertifikat herunterladen* im Dashboard. Lade Zertifikatsdateien nicht in
Online-Speicher hoch und sende sie nicht per E-Mail.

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

## Firewall

`firewall-locaidash.ps1` muss als Administrator ausgeführt werden. Es startet
nicht von allein. Es legt eine eingehende TCP-Regel für den Port aus
`config.json` an, nur im Profil **Privat**, begrenzt auf die Nicht-Loopback-
Einträge in `allowed_networks`.

Diesen Port nicht am Router freigeben und die Regel nicht auf „Beliebig“ oder
das Profil Öffentlich umstellen.

## Passwort und Sperre

Gekoppelte Geräte melden sich mit ihrem eigenen Schlüssel an (siehe
[Sicherheitsmodell](#sicherheitsmodell)); das gemeinsame Passwort nutzt der PC selbst (`127.0.0.1`) und
es dient als optionaler Ersatz für Admin-Geräte. Ein langes Passwort verwenden
(mindestens 24 Zeichen), gespeichert in der Datei, auf die `password_file` zeigt.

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