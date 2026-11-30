# Phone Remote

Control a Windows PC from your phone's browser, over your own Wi-Fi. Nothing to install on the phone, no account, no cloud: the PC runs one small program, the phone opens a web page and pairs with it once.

- **Media** — play/pause, seek, volume, mute, fullscreen, next and previous track.
- **Touchpad** — move the mouse, click, right click, drag and scroll.
- **Keyboard** — type text in any language, plus Enter, Backspace, Esc, Space, Tab, Alt+Tab and Alt+F4.
- **Screen** — see the PC's screen live on the phone and control it by touching the picture.

## Download

**[Download PhoneRemote.exe](https://github.com/Ali-Khamis45/remotecontroltoyourpc/releases/latest/download/PhoneRemote.exe)** (about 30 MB)

One file. There is nothing to install and nothing else is needed. All versions are on the [Releases page](https://github.com/Ali-Khamis45/remotecontroltoyourpc/releases).

You need:

- a PC with Windows 10 or 11
- a phone with a current browser (developed and tested with Chrome; see [Known limits](#known-limits) for iPhone)
- both on the same Wi-Fi

## First run

1. **Double-click `PhoneRemote.exe`.** Windows may show a blue box, "Windows protected your PC". This appears for any program that is not signed with a paid certificate. Click **More info**, then **Run anyway**.
2. **Say yes to the firewall question.** Phone Remote explains what it needs and asks "Allow your phone to reach this PC?". Click **Yes**. Windows then asks "Do you want to allow this app to make changes to your device?" for "Network Command Shell". Click **Yes** there too. This adds one firewall rule: other devices on your network may reach Phone Remote, and only Phone Remote, on port 8765.
3. **Scan the QR code.** A window opens with a QR code. With the phone on the same Wi-Fi as the PC, point the phone's camera at it and open the link.
4. **Accept the certificate on the phone.** The first time, the phone says "Your connection is not private". Tap **Advanced**, then **Proceed to … (unsafe)**. [Why this is expected](#the-certificate-warning).
5. **Done.** The page opens and the phone is paired. It appears under "Paired phones" in the window.

From then on that phone just opens the page: no code and no PIN, even after the PC restarts.

Closing the window turns the remote off.

If you cannot scan the code, type the address shown in the window into the phone's browser and enter the 6-digit PIN.

### Check the download (optional)

Each release comes with `PhoneRemote.exe.sha256`. In PowerShell, in the folder you downloaded to:

```powershell
(Get-FileHash PhoneRemote.exe -Algorithm SHA256).Hash.ToLower()
```

The result must match the value in that file and on the release page. The .exe is built from this source by GitHub, in the open; see [`.github/workflows/release.yml`](.github/workflows/release.yml).

## The certificate warning

Everything between the phone and the PC is encrypted (HTTPS). Encryption needs a certificate, and nobody can issue a trusted one for a home address like `192.168.1.20`, so the PC makes its own the first time it runs. The phone cannot verify a self-made certificate, so it warns you once:

1. The phone shows "Your connection is not private".
2. Tap **Advanced**, then **Proceed to … (unsafe)**.
3. The page loads. The browser remembers your choice for that address.

While a phone is sitting on the warning, the PC window says "A phone is at the security warning".

The warning comes back, and you do the same again, when the browser forgets after some time, in Incognito or private tabs, and when your router gives the PC a different address.

Only tap through this warning for the address shown in your own Phone Remote window. On any other site it is a real warning.

## Pairing

A phone must be paired before the PC acts on anything it sends.

- **QR code.** It carries a one-time pairing code of 256 random bits. Scanning it pairs the phone. Each code pairs one phone, then the window shows a new one, so a photo of an old code is useless.
- **PIN.** Typing the address by hand asks for the 6-digit PIN from the window. Each PIN also pairs one phone and then changes.
- **After pairing** the PC gives the phone its own long random token. The phone keeps it and uses it every time, so pairing happens once per phone and browser. Clearing the browser's data, or a private tab, means pairing again.
- **Wrong PINs.** After 5 wrong PINs, from any phone, PIN entry is switched off for 5 minutes and the PIN changes. The QR code and already-paired phones keep working during that time.
- A new code and PIN are made every time the program starts.

**Paired phones.** The window lists every paired phone with when it was last seen. **Revoke** forgets that phone: it is disconnected immediately and has to be paired again to come back. Phones are named after what their browser reports, for example "Android · Chrome".

**Allow new phones.** Untick it once your phones are paired. The QR code and PIN then stop pairing anyone, and only the phones in the list can connect.

## Media

| Button | Key sent | Notes |
| --- | --- | --- |
| Play/pause | media play/pause | Works even when the player is not focused |
| Next / Previous | media next/previous track | Works even when the player is not focused |
| Vol up / Vol down / Mute | media volume keys | Changes the Windows system volume |
| Back / Forward | left / right arrow | The video player window must have focus |
| Fullscreen | `F` | The video player window must have focus |

The seek buttons send arrow keys, so the jump is whatever the player uses for arrows: 10 seconds in VLC and Netflix, 5 seconds on YouTube.

## Touchpad

| Gesture | Result |
| --- | --- |
| One-finger drag | Moves the pointer |
| Tap | Left click |
| Press and hold, then drag | Drags: holds the left button down until you lift |
| Two-finger tap | Right click |
| Two-finger drag | Scrolls. The content follows your fingers, as on a phone |

- **Sensitivity** runs from 0.5× to 5× and is saved on the phone.
- To drag, keep one finger still for half a second. The pad outline turns yellow to show the left button is held. Drag, then lift to let go.
- If the phone disconnects in the middle of a drag, the PC releases the button by itself.

## Keyboard

Type in the box and tap **Send**. The text is typed into whatever has focus on the PC, so click into the right place first. Nothing is sent while you type, only when you send.

- **English** is typed as real key presses.
- **Everything else** (Arabic, accents, emoji, Japanese) is put on the PC's clipboard and pasted with Ctrl+V, because key presses can only produce the letters of one keyboard layout. English is pasted the same way while the PC's keyboard is switched to another language.
- After pasting, the text that was on the clipboard before is put back. A copied image or file is not put back, so it is lost when you send non-English text.
- Text is capped at 2000 characters per send, and the text itself is never logged.
- **Alt+F4** always asks for confirmation on the phone before it is sent.

## Screen

The Screen tab shows the PC's screen as a live picture and lets you work it by touch.

| Gesture on the picture | Result |
| --- | --- |
| Tap | Left click on that exact spot |
| Press and hold (half a second) | Right click on that spot |
| Two-finger drag | Scrolls whatever was under your fingers |
| Pinch | Zooms the picture on the phone only, up to 6× |
| One-finger drag | Moves a zoomed-in picture around |

Tapping twice quickly is a double click. Turn the phone sideways for a bigger picture.

**It is off until you say yes.** The first time a phone opens the Screen tab, the PC window comes to the front with a yellow bar: "*phone* wants to see this laptop's screen", with **Allow** and **Don't allow**. Nothing is sent until you click Allow. No answer within a minute counts as no. Once allowed, that phone does not have to ask again; other phones still do.

**While it is on**, a red bar across the top of the window says "Screen is being shared with *phone*", and the window's title on the taskbar reads "Sharing screen". **Stop** ends it at once and takes the permission back. Sharing also ends when the phone leaves the Screen tab or disconnects.

**Settings**, at the top of the tab, remembered on the phone:

- **Screen** — which monitor to show. Only appears if the PC has more than one.
- **Frame rate** — 5 to 30 frames a second. Default 15.
- **Quality** — Low, Medium or High (JPEG quality 40, 60, 80). Default Medium.
- **Size** — Full, Half or Quarter of the screen's resolution. Default Half. The picture is drawn just as large on the phone at every size; smaller sizes are less sharp but need far less Wi-Fi.

The corner of the picture shows the frame rate and data rate you are actually getting, for example "15 fps · 4.6 Mbit/s".

**The mouse pointer is drawn into the picture** at its real position, a little larger than life so it can be found on a small screen. It is left out while Windows is hiding it, for example over a full-screen video.

**Clicks land on the right spot** whatever picture size you choose, whatever Windows display scaling you use (125%, 150%), however far you have zoomed, and on any monitor.

**Speed.** Measured on a laptop with a 1920×1080 screen, sending to a browser on the same machine, at Medium quality:

| Size | Asked for 15 fps | Asked for 30 fps | Delay |
| --- | --- | --- | --- |
| Half (default) | 15 fps, about 5 Mbit/s | 28 fps, about 9 Mbit/s | about 30 ms |
| Full | 15 fps, about 12 Mbit/s | 26 fps, about 37 Mbit/s | 33 to 39 ms |
| Quarter | 15 fps, about 1.5 Mbit/s | 28 fps, about 4 Mbit/s | about 29 ms |

The delay is from capturing the screen until the picture is drawn. The data rate depends on what is on the screen: a busy screen at Full size can need twice as much. Over Wi-Fi to a phone it will be slower and depends on your Wi-Fi. The PC only sends a frame after the phone has shown the previous one, so a slow connection lowers the frame rate instead of making the picture fall behind. If it stutters, choose Quarter size or a lower frame rate.

Not included: there is no sound, and there is no dragging on this tab (use the Touchpad tab).

## Networks

- The program listens only on the PC's own address on the local network (starting with `192.168.`, `10.` or `172.16`–`172.31`). It never listens on every adapter at once, and it does not start on any other kind of address. It cannot be reached from the internet unless you deliberately forward the port in your router, which you should not do.
- While it runs, the program announces the PC on the local network once a second (one tiny packet asking where the router is). This lets phones find the PC even when its Wi-Fi card does not hear them asking.
- When the PC changes network, the program follows. If there is no suitable network, the window says "Waiting for Wi-Fi…" and nothing is served.
- If Windows marks the current network as **Public**, the window shows a red warning. The remote still works, because many home networks are marked Public by default. For your home Wi-Fi, change it in Windows Settings > Network & internet > Wi-Fi > your network > Private network.
- A phone's pairing belongs to the address it paired at. If your router gives the PC a different address, the phone has to accept the certificate and pair again. To avoid this, give the PC a fixed address in your router's settings (often called "DHCP reservation").

## Run on Windows startup

Tick **Run on Windows startup** in the window. The program then starts when you sign in to Windows, minimised on the taskbar, and paired phones reconnect by themselves. If you move `PhoneRemote.exe` to another folder, tick the box again.

## Troubleshooting

Look at the PC window first. Under the checkboxes it says what the last phone did:

| Window says | Meaning | What to do |
| --- | --- | --- |
| A phone is at the security warning | The phone has not accepted the certificate yet | On the phone: Advanced, then Proceed |
| A phone offered a wrong PIN or a code that was already used | The PIN was mistyped, or an old QR code was scanned | Use the PIN and code showing now |
| A phone tried the PIN while PIN entry is locked | Five wrong PINs were entered | Scan the QR code, or wait 5 minutes |
| A phone tried to pair, but "Allow new phones" is off | Pairing is switched off | Tick Allow new phones |
| *phone* wants to see this laptop's screen (yellow bar) | A phone opened the Screen tab | Click Allow or Don't allow |
| Nothing | The phone's request never reached the PC | See below |

- **The phone says "This site can't be reached" with `ERR_ADDRESS_UNREACHABLE`.** The phone cannot find the PC on the network at all. Check that the phone is on the same Wi-Fi as the PC and not on mobile data, a guest network or a VPN. If it is, the PC's Wi-Fi card may be missing the phone's "who has this address?" question, which some cards do while saving power. Phone Remote works around this by announcing the PC on the network once a second while it runs, so make sure you have version 1.1.1 or newer, wait a few seconds, and reload the page on the phone. Updating the PC's Wi-Fi driver fixes the cause.
- **Nothing reaches the PC.** Check that both devices are on the same Wi-Fi (not a guest network, and the phone is not on mobile data), and that the address was typed correctly. Then check the firewall: Windows Security > Firewall & network protection > Allow an app through firewall, find Phone Remote and tick both Private and Public. Some routers have "client isolation" or "AP isolation", which stops devices on the Wi-Fi from seeing each other; turn it off. On Android, check that Chrome may reach devices on your network (Settings > Apps > Chrome > Permissions).
- **The firewall question never appeared, or you said no.** It is asked again the next time the program starts. Or add it by hand as described above.
- **"Phone Remote is already running".** A copy is already open, possibly minimised on the taskbar.
- **"Port 8765 is in use".** Another program has taken the port. Close it and reopen Phone Remote.
- **"Waiting for Wi-Fi…".** The PC has no address on a private network. Connect to Wi-Fi. A VPN can also cause this.
- **A phone that worked now says "no longer paired".** It was revoked, its browser data was cleared, or the PC's address changed. Pair it again.
- **Dot is green but back/forward/fullscreen do nothing.** Those are ordinary key presses and go to whichever window is focused. Click on the video on the PC once.
- **Clicks and keys do nothing in some windows.** Programs running as administrator, and Windows' own permission prompts, ignore input from ordinary programs.
- **The Screen tab stays on "Waiting".** The question is in the PC window. Click Allow.
- **The picture stutters.** Choose Quarter size or a lower frame rate at the top of the Screen tab, and move closer to the router.
- **Small text in the picture is hard to read.** Choose Full size and pinch to zoom in.
- **Antivirus complains about the .exe.** Programs packaged this way are sometimes flagged by mistake, more so because this one presses keys and moves the mouse. You can check the download against its checksum, or run from source instead.

## Security

A paired phone has full control of the PC: mouse, clicks, typing and closing windows, and the screen once you allow it. Pairing a phone is like handing it your keyboard and mouse. Only pair phones you trust, and only run this on a network you trust.

What protects it:

- **Encryption.** Everything goes over HTTPS and secure WebSockets. A request over plain `http://` gets a redirect to `https://` and nothing else.
- **Pairing.** Nothing a phone sends is acted on until it has shown a valid token.
- **Guessing.** A phone token or QR code is 256 random bits and cannot be guessed. The 6-digit PIN can be: after 5 wrong tries PIN entry stops for 5 minutes and the PIN changes, which holds a guesser to about 1,400 tries a day against a million possibilities. Switching **Allow new phones** off removes even that.
- **One network address.** The program listens only on the PC's private network address.
- **Other websites.** A web page on another site cannot use a phone's pairing.
- **Screen sharing.** A paired phone still cannot see the screen until someone at the PC clicks Allow for that phone. A red bar shows for as long as the screen is being sent. Frames are never saved.
- **No internet.** The program contacts nothing outside your network. There is no account, no telemetry and no update check.

What it does not protect against:

- **A self-made certificate.** The phone cannot verify it, so someone who already controls your Wi-Fi could impersonate the PC the first time you tap Proceed, and would then see what that phone sends. On your own home network this is unlikely; on a shared network it is a real risk.
- **Someone at the PC.** Anyone who can see the window can pair a phone, and anyone signed in to your Windows account can read the data folder.
- **A paired phone in the wrong hands.** Revoke it.

Found a security problem? Please open an issue on GitHub.

### What is stored, and where

| What | Where | Notes |
| --- | --- | --- |
| Certificate and its private key | `%LOCALAPPDATA%\PhoneRemote\cert.pem` and `key.pem` | Made on first run, unique to your PC |
| Paired phones and settings | `%LOCALAPPDATA%\PhoneRemote\phones.json` | Each phone's name and a hash of its token, never the token itself |
| QR pairing code and PIN | Memory only | Never written to disk |
| Pictures of the screen | Memory only | Captured, sent and discarded |
| Each phone's token | On that phone, in the browser's storage | Sent as the first message of each connection, never in an address |

Nothing secret is printed or logged: the logs record which buttons were pressed and how many characters were typed, not codes, PINs, tokens or the typed text.

### Removing it

Delete `PhoneRemote.exe`. To remove every trace: untick "Run on Windows startup" first, delete the folder `%LOCALAPPDATA%\PhoneRemote`, and remove the "Phone Remote" entry under Windows Security > Firewall & network protection > Advanced settings > Inbound Rules.

## Known limits

- **iPhone is untested.** Safari is stricter about self-made certificates and may load the page but refuse the live connection, leaving the dot red.
- Windows only.
- One PC address at a time; phones pair again if the PC's address changes.
- The window is in English.

## Run from source

Download or clone this repository, then double-click **`start.bat`**. It:

1. looks for Python 3.10 or newer, and if there is none, installs Python 3.12 with `winget` (or opens the Python download page if `winget` is missing)
2. creates a private environment in `.venv` (first run only)
3. installs what `requirements.txt` lists, only if something is missing
4. starts the app

By hand, in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py       # the window
.\.venv\Scripts\python.exe server.py    # terminal only, for development
```

The terminal version has no Paired phones list and cannot ask the screen-sharing question.

## Build the .exe yourself

Double-click `build.bat`. It writes `dist\PhoneRemote.exe`, the same single file that the releases contain.

Releases are built by GitHub Actions: pushing a tag such as `v1.0.1` builds the .exe on a clean Windows machine, checks that it starts, and attaches it and its SHA256 checksum to a new release.

```powershell
git tag v1.0.1
git push origin v1.0.1
```

## Files

- `app.py` — the window: QR code, PIN, paired phones, settings, screen-sharing bar. This is what the .exe runs.
- `server.py` — web server, HTTPS, pairing, key presses, mouse, typing, screen capture
- `index.html` — the phone page
- `requirements.txt` — exact versions of everything the app uses
- `start.bat` — sets up and runs from source
- `build.bat` — builds the .exe
- `tools/deps_ok.py` — used by `start.bat` to see whether anything needs installing
- `.github/workflows/release.yml` — builds and publishes releases

## License

[MIT](LICENSE)
