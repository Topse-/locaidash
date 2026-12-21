# Phone and access

Related pages: [Security](security.md) · [Chat](chat.md) ·
[Setup](setup.md)

## Phone and access

- **Install as an app (PWA)** on the phone's home screen. The service worker
  caches only the icons, the manifest and a static offline page; pages and API
  answers behind the login are never cached. (See the phone screenshots in the
  [README](../../README.md).)
- **Roles**: each paired device is *admin* or *family* (see
  [Roles](#roles)).
- **QR pairing**: the `/devices` page on the PC shows a QR code with a
  one-time link (screenshot below; the README has the English view).
- **German and English**, chosen from the browser language, with a manual
  toggle; also for the messages that actions return.

## Device pairing

1. On the phone (same Wi-Fi, or your own VPN such as a Fritzbox VPN), open
   `https://<pc-ip>:<port>/`. The default port is `8098`.
2. Tap *Request access*. The phone shows a 6-digit code.
3. On the PC, open `https://127.0.0.1:<port>/devices`, sign in, and approve the
   same code. You can give the device a label; you can revoke it later.
4. After approval the phone picks up its own random key (once) and is signed in
   automatically. You never type the shared password on the phone.

<p align="center">
  <img src="../../docs/screenshots/devices.png" alt="Device page on the PC: QR pairing on the left, the paired device with its role underneath" width="700">
</p>
<p align="center">
  <sub><b>Device pairing</b> — the one-time QR link (hidden here) and the paired device with its role</sub>
</p>

Approval works only from a loopback connection on the PC, so a device on the LAN
cannot approve itself. Revoking a device on `/devices` makes its key worthless at
once. If the phone's browser data is cleared, its key is gone and the device has
to be paired again. The password fallback is available only to an already
paired admin device that still has its key cookie. If you open the pairing page
via one of the PC's own LAN addresses instead of `127.0.0.1`, a hint points you to
`https://127.0.0.1:<port>/` (configured port), where you do not need a code.

**With a QR code:** the `/devices` page shows a QR code. Scan it with the phone
camera; the phone opens a one-time link (valid 10 minutes, usable once) and the
request appears on the PC, marked *via QR*. It still has to be approved there.
The link uses `pair_host` from `config.json`, or the first non-local entry in
`allowed_hosts`. The pairing page, `/devices` and the ⚙ menu on the
dashboard also offer *Download certificate* so you can install the public CA on
the phone (see [HTTPS](security.md#https)).

## Roles

Each paired device has an explicitly chosen role when you approve it; you can
change it later on `/devices`:

- **admin**: everything.
- **family**: sees the status, graphs and the loaded model. It cannot shut down,
  restart services, run the backup, see logs or change anything. Optionally it may
  start models (`roles.family_can_start_models`) and run the speed test
  (`roles.family_can_speedtest`); both are off by default.

The server checks the role on every request; hidden buttons are only a convenience.
Devices without a stored role (including devices paired before v0.2.0) get the
least-privilege *family* role. An admin can change it on `/devices`. The PC itself
(localhost) is always admin.

## Install as an app

Open locAIdash on the phone and choose *Add to Home screen* (Android: browser menu
→ *Install app*; iPhone: Share → *Add to Home Screen*). The phone must trust the
locAIdash certificate (see [HTTPS](security.md#https)), otherwise the browser does not allow
the service worker.