# Security

Related pages: [Phone and access](access.md) · [Setup](setup.md) ·
[Configuration](configuration.md)

## Security model

locAIdash is meant for a trusted home LAN or your own VPN, not for the public internet.

1. **Network filter** — only clients from `allowed_networks` (loopback plus your
   LAN or VPN subnet) are accepted. `allowed_hosts` rejects unknown `Host` headers
   (DNS-rebinding protection).
2. **Device pairing** — a new device (phone, laptop) must be approved **once,
   directly at the PC**: the device shows a 6-digit code, you open
   `https://127.0.0.1:<port>/devices` on the PC itself, sign in, and approve the
   matching code. Only then does the server create a **random key for that device
   alone** (`secrets.token_urlsafe(32)`) and hand it to the device exactly once,
   bound to the device's own pairing request. The key is stored as an HttpOnly,
   Secure, SameSite=Strict cookie (one year); only its SHA-256 hash is stored in
   `data/devices.json` and it is compared in constant time. The key is never
   logged and never shown. Devices can be revoked there at any time (the key and
   all sessions of that device end immediately; other devices are not affected).
   Approval is only possible from a loopback connection.
3. **Sign-in** — a paired device signs in automatically with its own key, **no
   shared password is typed or known**; family devices never need the password.
   The role always comes from the device record, never from how you signed in.
   The shared password is only (a) how the PC itself signs in at `127.0.0.1` and
   (b) an optional fallback for **admin** devices that are already paired and
   still have their key cookie. Password sign-in is refused for family devices
   and for devices without a pairing key, and it can never raise a device's role.
   Five failed password attempts from one IP lock that IP for 15 minutes; 30
   failed attempts overall lock all non-local password sign-ins for 15 minutes.
   Sessions use HttpOnly,
   SameSite=Strict, Secure cookies and last 12 hours by default; after that the
   device signs in again with its key. *Sign out* ends the session and turns the
   automatic sign-in off until you sign in again. Trade-off: whoever copies a
   device's key cookie (for example from an unlocked, unencrypted phone) is that
   device until you revoke it, so keep devices locked and revoke lost ones.
4. **CSRF** — every POST needs a per-session CSRF token; sign-in and pairing use a
   double-submit token; cross-origin POSTs are rejected. A strict
   Content-Security-Policy with script nonces is set.
5. **Fixed actions only** — the server runs a fixed list of actions, never
   arbitrary commands.
   One exception by design: the *OpenCode* tab (admin devices only) passes your
   messages and approvals to OpenCode on the PC, and OpenCode can change files and
   run commands there. It only acts through OpenCode's own permission rules, and
   approvals from the tab count once. If you do not need it, switch the OpenCode
   source off on the *Sources* page: the server then refuses these requests. Hiding
   the tab (`ui.hide`) only removes it from view.
6. **HTTPS only** — there is no silent fallback to plain HTTP. If the certificate
   or key is missing, locAIdash refuses to start.

## HTTPS

locAIdash serves **HTTPS** (`tls.enabled` in `config.json`). `make-cert.ps1` creates
a small private CA (10 years) and a server certificate (825 days) with the SANs
from `allowed_hosts`, `tls.extra_san`, the PC name, and `localhost`. Keys live in
`data\tls\` (git-ignored, readable only by your Windows user). Cookies are marked
`Secure`. Plain `http://` requests to the port are not answered.

Renew the server certificate about every two years (phones keep working):

```powershell
.\make-cert.ps1 -Renew
```

Then restart locAIdash.

### Install the certificate on your phone (removes the browser warning)

The pairing page, `/devices` and the ⚙ menu on the dashboard
have a *Download certificate* button. It serves only the
public CA certificate from `/ca.crt` (`data/tls/locaidash-ca.crt`, or `tls.ca`
if you set that path). The private key stays on the PC and is never offered.
The button on the dashboard is visible to every signed-in role, including
family (already-paired devices skip the pairing page). After a first visit you
may have to accept the browser warning once, then you can download the file and
install it.

`make-cert.ps1` also copies the same public CA certificate to your Desktop as
`locaidash-cert.crt`. For the phone, use the dashboard's *Download certificate*
button above. Do not upload certificate files to online services or send them
by e-mail.

Compare the SHA-256 fingerprint printed by `make-cert.ps1` with the fingerprint
shown on the phone if you want to be sure you installed the right file.

- **Android (Chrome, Edge, Samsung Internet):** Settings → Security (and privacy) →
  More security settings → Encryption & credentials → *Install a certificate* →
  *CA certificate* → *Install anyway* → pick `locaidash-cert.crt`.
  Then open `https://<pc-ip>:<port>`. Firefox for Android ignores user certificates
  by default.
- **iPhone / iPad (Safari):** open the file → *Profile Downloaded* → Settings →
  *Profile Downloaded* → Install. Then Settings → General → About →
  *Certificate Trust Settings* → enable full trust for *locAIdash Local CA*.
- **Windows PC (optional):** `certutil -user -addstore Root locaidash-cert.crt`
  (confirm the dialog).

Without installing the certificate everything still works; the browser just shows
a warning once per session.

## Firewall

`firewall-locaidash.ps1` must be run as Administrator. It is not run automatically.
It creates an inbound TCP rule for the port in `config.json`, on the **Private**
profile only, limited to the non-loopback entries in `allowed_networks`.

Do not forward this port on your router, and do not change the rule to "Any" or
to the Public profile.

## Password and lockout

Paired devices sign in with their own key (see [Security model](#security-model));
the shared password is used by the PC itself (`127.0.0.1`) and as an optional
fallback for admin devices. Use a long password (at least 24 characters) stored in
the file pointed to by `password_file`.

- 5 failed password attempts from one IP lock that IP for 15 minutes.
- 30 failed password attempts overall lock all password sign-ins that are not from
  the PC itself for 15 minutes.
- Sessions last 12 hours (`session_hours` in `config.json`). They are kept in
  memory only: when locAIdash restarts, all sign-ins are forgotten. Paired
  devices then sign in again automatically with their key; the PC needs its
  password again.
- Cookies are HttpOnly, SameSite=Strict, and Secure.

The password file is plain text on disk. Keep it outside the repository folder
and let only your own Windows account read it (for example with
`icacls <datei> /inheritance:r /grant:r "%USERNAME%":F`).

## CSRF and browser protections

- Every state-changing POST needs a per-session CSRF token.
- Sign-in and pairing use a double-submit token (`lcsrf`).
- Cross-origin POSTs are rejected.
- A strict Content-Security-Policy with per-page script nonces is set.
- `allowed_hosts` protects against DNS rebinding. Keep it set to the
  addresses and names you use: if it is empty and locAIdash binds to anything
  other than localhost, it logs a warning at startup.