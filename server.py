"""Phone-to-laptop remote control: the server.

Run:  python app.py         (the window; this is what the .exe runs)
      python server.py      (terminal only, for development)

Security model, in short:
  * Everything is served over HTTPS/WSS with a certificate this laptop makes for
    itself on first run. Plain http:// is only ever answered with a redirect.
  * A phone must be paired before anything it sends is acted on. Pairing gives
    that phone its own long random token, which it then uses every time.
  * A phone pairs with the one-time code inside the QR, or with the 6-digit PIN.
  * The server listens only on this laptop's private network address.
  * The screen is only sent to a phone after someone at the laptop has said
    yes to that phone, and the window shows a banner the whole time.
  * Secrets live in memory or under %LOCALAPPDATA%\\PhoneRemote. Nothing secret
    is written to the project folder, printed to a log, or put in a URL that
    reaches the server.
"""

import asyncio
import collections
import ctypes
import datetime
import hashlib
import io
import ipaddress
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
from asyncio import sslproto
from pathlib import Path
from time import perf_counter

# Windows may be showing everything at 125% or 150%. Ask to be told about real
# pixels on every monitor, so a captured picture and a click position always
# mean the same spot. This has to happen before anything measures the screen.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass  # already set, or a very old Windows

import mss  # noqa: E402
import pyautogui  # noqa: E402
import pyperclip  # noqa: E402
import qrcode  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from uvicorn.protocols.http.h11_impl import H11Protocol  # noqa: E402

__version__ = "1.1.1"

PORT = 8765
PAGE = Path(__file__).parent / "index.html"

# Where the certificate, its key and the list of paired phones are kept. This is
# deliberately outside the project folder. (The override is for tests.)
DATA_DIR = Path(os.environ.get("PHONE_REMOTE_DATA_DIR")
                or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PhoneRemote")
STATE_FILE = DATA_DIR / "phones.json"

# For tests only: serve on this laptop alone (127.0.0.1) instead of the network.
LOCAL_ONLY = os.environ.get("PHONE_REMOTE_LOCAL_ONLY") == "1"

AUTH_SECONDS = 10         # a new connection must identify itself within this time
MAX_WRONG_PINS = 5        # wrong PINs allowed, from anyone...
LOCKOUT_SECONDS = 300     # ...before PIN entry is switched off for this long

# WebSocket close codes the phone page understands.
NOT_ACCEPTED = 4401       # unknown token, used-up QR code or wrong PIN
NEW_PHONES_OFF = 4403     # "Allow new phones" is switched off
PIN_LOCKED = 4429         # too many wrong PINs


# ---------------------------------------------------------------- pairing ---

def new_token() -> str:
    """256 random bits, as text that is safe to put in a URL."""
    return secrets.token_urlsafe(32)


def new_pin() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_token(token: str) -> str:
    # Phone tokens are long and random, so a plain hash is enough to make the
    # copy on disk useless to anyone who reads it.
    return hashlib.sha256(token.encode()).hexdigest()


def same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode(), b.encode())


def load_state() -> dict:
    try:
        saved = json.loads(STATE_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    phones = saved.get("phones")
    return {
        # The program this PC's firewall has already been asked about (see app.py).
        "firewall": saved.get("firewall") if isinstance(saved.get("firewall"), str) else None,
        "allow_new": bool(saved.get("allow_new", True)),
        # phone id -> {"name", "token_hash", "paired", "last_seen"}. Only the
        # hash of each phone's token is stored, never the token.
        "phones": phones if isinstance(phones, dict) else {},
    }


def save_state() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    draft = STATE_FILE.with_suffix(".tmp")
    draft.write_text(json.dumps(state, indent=2), "utf-8")
    draft.replace(STATE_FILE)


lock = threading.RLock()  # the window and the server run in different threads
state = load_state()

# These three exist only in memory and are new every time the program starts.
pairing_token = new_token()   # inside the QR code; replaced as soon as it is used
pin = new_pin()               # shown in the window; replaced as soon as it is used
pin_wrong = 0
pin_locked_until = 0.0

live = {}                 # phone id -> its open WebSockets
loop = None               # the server's event loop, so the window can close a revoked phone
on_secrets_changed = None  # called when the QR code or PIN is replaced

# The most recent thing any phone did: (when, phone's address, what). "What" is:
#   "cert"       it stopped at the certificate warning
#   "page"       it loaded the page
#   "wrong"      it offered a wrong PIN, a used QR code, or a token that was revoked
#   "locked"     it tried the PIN while PIN entry is locked
#   "refused"    it tried to pair while "Allow new phones" is off
#   "paired"     it has just been paired
#   "connected"  an already-paired phone connected
# The window shows this, so when a phone cannot connect you can see how far it got.
last_visit = None


def note_visit(ip: str, what: str) -> None:
    global last_visit
    last_visit = (time.monotonic(), ip, what)


def pin_locked_seconds() -> int:
    return max(0, round(pin_locked_until - time.monotonic()))


def describe_phone(user_agent: str) -> str:
    """A name for the Paired phones list, from what the browser says it is."""
    device = next((name for mark, name in [
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
        ("Windows", "Windows PC"), ("Macintosh", "Mac"), ("Linux", "Linux"),
    ] if mark in user_agent), "Unknown device")
    browser = next((name for mark, name in [
        ("Edg", "Edge"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"),
        ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari"),
    ] if mark in user_agent), "browser")
    name = f"{device} · {browser}"
    taken = {phone["name"] for phone in state["phones"].values()}
    number = 2
    unique = name
    while unique in taken:
        unique = f"{name} ({number})"
        number += 1
    return unique


def sign_in(hello: dict, user_agent: str):
    """Check what a new connection offers.

    Returns (phone id, reply to send) if it may connect, or (None, close code).
    """
    global pairing_token, pin, pin_wrong, pin_locked_until
    with lock:
        # 1. A phone that is already paired shows its own token.
        token = hello.get("token")
        if isinstance(token, str):
            wanted = hash_token(token)
            for phone_id, phone in state["phones"].items():
                if same(phone["token_hash"], wanted):
                    return phone_id, {"ok": True}
            return None, NOT_ACCEPTED

        # 2. A new phone offers the code from the QR, or the PIN.
        qr_code_offered, pin_offered = hello.get("pair"), hello.get("pin")
        if not isinstance(qr_code_offered, str) and not isinstance(pin_offered, str):
            return None, NOT_ACCEPTED
        if not state["allow_new"]:
            return None, NEW_PHONES_OFF

        if isinstance(qr_code_offered, str):
            if not same(qr_code_offered, pairing_token):
                return None, NOT_ACCEPTED
            pairing_token = new_token()  # each QR code pairs one phone
        else:
            if time.monotonic() < pin_locked_until:
                return None, PIN_LOCKED
            if not same(pin_offered, pin):
                pin_wrong += 1
                if pin_wrong >= MAX_WRONG_PINS:
                    pin_wrong = 0
                    pin_locked_until = time.monotonic() + LOCKOUT_SECONDS
                    pin = new_pin()
                    print(f"  Too many wrong PINs. PIN entry is off for {LOCKOUT_SECONDS // 60} minutes "
                          f"and the PIN has been changed.")
                    if on_secrets_changed:
                        on_secrets_changed()
                return None, NOT_ACCEPTED
            pin_wrong = 0
            pin = new_pin()  # each PIN pairs one phone

        # 3. Paired: this phone gets a token of its own, shown to it exactly once.
        phone_token = new_token()
        phone_id = secrets.token_hex(4)
        state["phones"][phone_id] = {
            "name": describe_phone(user_agent),
            "token_hash": hash_token(phone_token),
            "paired": datetime.datetime.now().isoformat(timespec="seconds"),
            "last_seen": None,
        }
        save_state()
    if on_secrets_changed:
        on_secrets_changed()
    return phone_id, {"ok": True, "token": phone_token}


def set_firewall_done(program: str) -> None:
    with lock:
        state["firewall"] = program
        save_state()


def set_allow_new(allowed: bool) -> None:
    with lock:
        state["allow_new"] = bool(allowed)
        save_state()


def revoke(phone_id: str) -> None:
    """Forget a phone and cut it off at once if it is connected."""
    with lock:
        state["phones"].pop(phone_id, None)
        save_state()
        sockets = list(live.get(phone_id, ()))
    for ws in sockets:
        if loop:
            asyncio.run_coroutine_threadsafe(ws.close(code=NOT_ACCEPTED), loop)


def paired_phones() -> list:
    """For the window: every paired phone, and whether it is connected now."""
    with lock:
        return [
            {"id": phone_id, "name": phone["name"], "paired": phone["paired"],
             "last_seen": phone.get("last_seen"), "connected": bool(live.get(phone_id)),
             "screen": bool(phone.get("screen"))}
            for phone_id, phone in state["phones"].items()
        ]


# ------------------------------------------------------------------ HTTPS ---

def make_tls_context() -> ssl.SSLContext | None:
    """The laptop's own certificate, made on first run and reused after that.

    Nobody can issue a trusted certificate for an address like 192.168.1.20, so
    this one is self-made. A phone shows a warning the first time and works
    after "Proceed". Returns None if the certificate cannot be made, in which
    case the program refuses to serve at all rather than fall back to http.
    """
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        cert_file, key_file = DATA_DIR / "cert.pem", DATA_DIR / "key.pem"
        if not (cert_file.exists() and key_file.exists()):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            key = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Phone Remote")])
            now = datetime.datetime.now(datetime.timezone.utc)
            cert = (
                x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .sign(key, hashes.SHA256())
            )
            key_file.write_bytes(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ))
            cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        context.set_alpn_protocols(["http/1.1"])
        return context
    except Exception as error:
        print(f"  Could not set up the HTTPS certificate: {type(error).__name__}")
        return None


TLS = make_tls_context()


class HttpOrHttps(asyncio.Protocol):
    """First stop for every new connection: is the browser speaking http or https?

    Both arrive on the same port. A TLS handshake (https) always starts with the
    byte 0x16 and an http request never does, so one look at the first byte is
    enough. https connections are wrapped in TLS and handed to uvicorn. http
    connections are handed over as they are, and the app answers them with
    nothing but a redirect to https.
    """

    def __init__(self, **uvicorn_args) -> None:
        self.uvicorn_args = uvicorn_args
        self.transport = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def data_received(self, data: bytes) -> None:
        transport = self.transport
        http = H11Protocol(**self.uvicorn_args)

        if data[:1] != b"\x16":
            transport.set_protocol(http)
            http.connection_made(transport)
            http.data_received(data)
            return

        # The same steps as asyncio's own start_tls(), plus handing over the
        # handshake bytes that have already been read.
        running = asyncio.get_running_loop()
        handshake = running.create_future()
        peer = transport.get_extra_info("peername")
        handshake.add_done_callback(lambda done: self.handshake_done(done, peer[0] if peer else "?"))
        tls = sslproto.SSLProtocol(running, http, TLS, handshake, server_side=True)
        transport.set_protocol(tls)
        tls.connection_made(transport)
        buffer = tls.get_buffer(len(data))
        buffer[: len(data)] = data
        tls.buffer_updated(len(data))

    @staticmethod
    def handshake_done(done: asyncio.Future, ip: str) -> None:
        # A browser that does not trust the certificate yet breaks off here and
        # shows its warning page. Noting it lets the window say what to tap.
        if not done.cancelled() and done.exception() is not None:
            note_visit(ip, "cert")


# ---------------------------------------------------------------- network ---

# The only addresses the server will ever listen on: home and office networks.
PRIVATE_NETWORKS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]

def lan_address() -> str | None:
    """This laptop's address on the local network, or None if it has none.

    Only a private address (192.168.x.x, 10.x.x.x, 172.16-31.x.x) is ever
    returned, so the server is never opened on a public address.
    """
    if LOCAL_ONLY:
        return "127.0.0.1"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # No packet is sent; this just asks Windows which adapter it would use.
        s.connect(("8.8.8.8", 80))
        ip = ipaddress.ip_address(s.getsockname()[0])
    except (OSError, ValueError):
        return None
    finally:
        s.close()
    # Checked against the three private ranges by name. (ipaddress's own
    # "is_private" is too generous: it also accepts 0.0.0.0 and test ranges.)
    if any(ip in network for network in PRIVATE_NETWORKS):
        return str(ip)
    return None


class _Route(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulong) for name in (
        "dest", "mask", "policy", "next_hop", "interface", "type", "proto", "age",
        "next_hop_as", "metric1", "metric2", "metric3", "metric4", "metric5")]


def _as_number(ip: str) -> int:
    """An address the way the Windows network functions want it."""
    return int.from_bytes(ipaddress.ip_address(ip).packed, "little")


def keep_findable(ip: str, stop: threading.Event) -> None:
    """Announce this PC on the network once a second, until told to stop.

    A phone that has not talked to this PC yet finds it by asking the whole
    network "who has this address?". Some Wi-Fi cards and routers do not pass
    that question on to the PC (power saving is a common reason). The PC then
    never answers, and the phone reports "address unreachable" even though
    everything is set up correctly.

    So the PC speaks first. Once a second it asks the network where the router
    is. That question is heard by every device and carries this PC's own
    address, which is all a waiting phone needs. It is one tiny packet a second.
    """
    if LOCAL_ONLY:
        return
    iphlpapi = ctypes.windll.iphlpapi
    me = _as_number(ip)
    # If the router cannot be worked out, ask about a neighbouring address instead.
    spare = str(ipaddress.ip_address(ip) + (-1 if ip.endswith(".254") else 1))
    found = ctypes.create_string_buffer(6)
    while not stop.wait(1.0):
        route = _Route()
        known = iphlpapi.GetBestRoute(_as_number("8.8.8.8"), me, ctypes.byref(route)) == 0
        target = route.next_hop if known and route.next_hop else _as_number(spare)
        size = ctypes.c_ulong(6)
        iphlpapi.SendARP(target, me, found, ctypes.byref(size))


def network_info(ip: str) -> dict | None:
    """What Windows calls the network this address is on: its name and whether
    it is marked Public or Private. None if Windows cannot say."""
    if LOCAL_ONLY:
        return {"name": "this laptop only", "category": os.environ.get("PHONE_REMOTE_TEST_CATEGORY", "Private")}
    ipaddress.ip_address(ip)  # only ever a plain address; never free text
    command = (
        f"Get-NetConnectionProfile -InterfaceIndex (Get-NetIPAddress -IPAddress '{ip}').InterfaceIndex"
        " | Select-Object Name, @{n='Category';e={[string]$_.NetworkCategory}} | ConvertTo-Json"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        found = json.loads(out)
        if isinstance(found, list):
            found = found[0]
        return {"name": str(found["Name"]), "category": str(found["Category"])}
    except Exception:
        return None


# --------------------------------------------------------- screen sharing ---

SCREEN_FPS = 15           # defaults; a phone may ask for 1 to 30 frames a second...
SCREEN_QUALITY = 60       # ...and JPEG quality 20 to 90
SCREEN_SHRINK = 2         # picture size: 1 = full, 2 = half (default), 4 = quarter
SCREEN_MAX_SIDE = 1920    # anything still larger than this is shrunk before sending
ASK_SECONDS = 60          # how long "may this phone see the screen?" waits for an answer

Grabber = getattr(mss, "MSS", None) or mss.mss

can_ask = False           # True once there is a window that can show the question
shares = {}               # WebSocket -> Share: phones being sent the screen right now
screen_asks = {}          # phone id -> {"since", "sockets": {ws: settings}} waiting for a yes or no


def screen_settings(words: list) -> tuple:
    """(fps, quality, monitor, shrink) as the phone asked, kept within sensible limits."""
    def number(position, default, low, high):
        try:
            return min(max(int(words[position]), low), high)
        except (IndexError, ValueError):
            return default
    shrink = number(3, SCREEN_SHRINK, 1, 4)
    if shrink not in (1, 2, 4):
        shrink = SCREEN_SHRINK
    return number(0, SCREEN_FPS, 1, 30), number(1, SCREEN_QUALITY, 20, 90), number(2, 1, 1, 16), shrink


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("flags", ctypes.c_uint), ("handle", ctypes.c_void_p),
                ("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor_position() -> tuple | None:
    """Where the mouse pointer is, in real screen pixels. None while Windows is
    hiding it, for example over a full-screen video."""
    info = _CursorInfo()
    info.size = ctypes.sizeof(info)
    if not user32.GetCursorInfo(ctypes.byref(info)) or not info.flags & 1:  # 1 = CURSOR_SHOWING
        return None
    return info.x, info.y


# The outline of a mouse arrow 19 units tall, with its tip at (0, 0).
ARROW = [(0, 0), (0, 16), (4, 12.5), (7, 19), (9.5, 18), (6.5, 11.5), (11.5, 11.5)]


def draw_pointer(image: Image.Image, x: float, y: float) -> None:
    """Draw a mouse arrow with its tip at (x, y). Screen captures do not include
    the pointer, so it is added to each frame. It is drawn larger than the real
    one, relative to the picture, so that it can be found on a phone."""
    size = max(14, image.height * 45 // 1000)
    unit = size / 19
    outline = [(x + ax * unit, y + ay * unit) for ax, ay in ARROW]
    ImageDraw.Draw(image).polygon(outline, fill="white", outline="black", width=max(1, size // 12))


class Share:
    """One phone being sent the screen. Captures and sends in its own thread."""

    def __init__(self, ws: WebSocket, phone_id: str, settings: tuple) -> None:
        self.ws = ws
        self.phone_id = phone_id
        self.fps, self.quality, self.monitor, self.shrink = settings
        self.active = True
        self.area = None                    # (left, top, width, height) being sent, in real screen pixels
        self.stopping = threading.Event()
        self.shown = threading.Event()      # the phone has displayed the last frame
        self.shown.set()
        self.sent_at = 0.0
        self.in_flight = None
        # One entry per frame the phone displayed:
        # (when, grab ms, encode ms, bytes, ms from sending until it was on the phone's screen)
        self.frames = collections.deque(maxlen=120)
        threading.Thread(target=self.run, daemon=True).start()

    def tell(self, message: dict) -> None:
        asyncio.run_coroutine_threadsafe(self.ws.send_text(json.dumps(message)), loop)

    def run(self) -> None:
        told = None
        try:
            with Grabber() as grabber:
                monitors = grabber.monitors[1:]  # [0] is all screens joined together
                due = perf_counter()
                while self.active:
                    began = perf_counter()
                    index = min(self.monitor, len(monitors))
                    area = monitors[index - 1]
                    self.area = (area["left"], area["top"], area["width"], area["height"])
                    describing = (index, self.fps, self.quality, self.shrink)
                    if describing != told:  # tell the phone what it is about to look at
                        told = describing
                        self.tell({
                            "screen": "on", "monitor": index, "fps": self.fps, "quality": self.quality,
                            "shrink": self.shrink,
                            "monitors": [{"id": i + 1, "width": m["width"], "height": m["height"]}
                                         for i, m in enumerate(monitors)],
                        })

                    shot = grabber.grab(area)
                    grabbed = perf_counter()
                    pointer = cursor_position()
                    image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    if self.shrink > 1:  # half or quarter size: far less to encode and send
                        image = image.reduce(self.shrink)
                    if max(image.size) > SCREEN_MAX_SIDE:
                        image.thumbnail((SCREEN_MAX_SIDE, SCREEN_MAX_SIDE), Image.BILINEAR)
                    if pointer:
                        # Where the pointer is on this monitor, as a share of its width
                        # and height, so it lands right whatever size the picture is.
                        across = (pointer[0] - area["left"]) / area["width"]
                        down = (pointer[1] - area["top"]) / area["height"]
                        if 0 <= across < 1 and 0 <= down < 1:
                            draw_pointer(image, across * image.width, down * image.height)
                    jpeg = io.BytesIO()
                    image.save(jpeg, "JPEG", quality=self.quality)
                    encoded = perf_counter()

                    # Only one frame is ever on its way. The next is sent once the
                    # phone has shown the last, so slow Wi-Fi lowers the frame
                    # rate instead of building up a delay.
                    waited = 0
                    while self.active and not self.shown.wait(0.25):
                        waited += 1
                        if waited >= 20:  # 5 seconds of silence: a reply may have been lost
                            break
                    if not self.active:
                        break
                    self.shown.clear()
                    self.in_flight = ((grabbed - began) * 1000, (encoded - grabbed) * 1000, jpeg.tell())
                    self.sent_at = perf_counter()
                    asyncio.run_coroutine_threadsafe(self.ws.send_bytes(jpeg.getvalue()), loop).result(timeout=5)

                    # Keep to a steady timetable rather than "wait a bit after each
                    # frame": Windows rounds short waits up, which would otherwise
                    # make every frame late and the rate lower than asked for.
                    due += 1 / self.fps
                    wait = due - perf_counter()
                    if wait > 0:
                        self.stopping.wait(wait)
                    else:
                        due = perf_counter()  # running behind: carry on from now, no catching up
        except Exception as error:
            if self.active:
                print(f"  screen sharing ended: {type(error).__name__}")
        finally:
            self.active = False
            with lock:
                if shares.get(self.ws) is self:
                    del shares[self.ws]

    def frame_shown(self) -> None:
        """The phone says the frame it was sent is now on its screen."""
        if self.in_flight:
            now = perf_counter()
            self.frames.append((now, *self.in_flight, (now - self.sent_at) * 1000))
            self.in_flight = None
        self.shown.set()

    def stats(self) -> dict:
        """Frame rate over the last 2 seconds and typical timings."""
        frames = list(self.frames)
        recent = [f for f in frames if perf_counter() - f[0] < 2]

        def middle(column):
            values = sorted(f[column] for f in frames[-60:])
            return values[len(values) // 2] if values else 0

        return {"fps": len(recent) / 2, "grab_ms": middle(1), "encode_ms": middle(2),
                "bytes": middle(3), "shown_ms": middle(4)}

    def stop(self, tell_phone: str | None = None) -> None:
        self.active = False
        self.stopping.set()
        self.shown.set()
        with lock:
            if shares.get(self.ws) is self:
                del shares[self.ws]
        if tell_phone:
            self.tell({"screen": tell_phone})


async def screen_command(ws: WebSocket, phone_id: str, words: list) -> None:
    """ "screen on <fps> <quality> <monitor> <shrink>" or "screen off", from a paired phone."""
    if words[:1] == ["off"]:
        forget_screen(ws, phone_id)
        return
    if words[:1] != ["on"]:
        return
    settings = screen_settings(words[1:])

    share = shares.get(ws)
    if share:  # already watching: just a change of settings
        share.fps, share.quality, share.monitor, share.shrink = settings
        return

    with lock:
        phone = state["phones"].get(phone_id)
        allowed = bool(phone and phone.get("screen"))
        asking = not allowed and can_ask
        if asking:  # someone at the laptop has to say yes first
            ask = screen_asks.setdefault(phone_id, {"since": time.monotonic(), "sockets": {}})
            ask["sockets"][ws] = settings
        elif allowed:
            shares[ws] = Share(ws, phone_id, settings)
    if not allowed:
        await ws.send_text(json.dumps({"screen": "waiting" if asking else "denied"}))


def answer_screen_ask(phone_id: str, allowed: bool) -> None:
    """Called from the window: the person at the laptop clicked Allow or Don't allow."""
    with lock:
        ask = screen_asks.pop(phone_id, None)
        if ask is None:
            return
        phone = state["phones"].get(phone_id)
        allowed = allowed and phone is not None
        if allowed:
            phone["screen"] = True  # remembered: this phone does not have to ask again
            save_state()

    def carry_out() -> None:
        for ws, settings in ask["sockets"].items():
            if allowed:
                with lock:
                    shares[ws] = Share(ws, phone_id, settings)
            else:
                asyncio.ensure_future(ws.send_text(json.dumps({"screen": "denied"})))

    if loop:
        loop.call_soon_threadsafe(carry_out)


def stop_screen_sharing() -> None:
    """Called from the window's Stop button. Stops every share, and takes back
    the permission, so those phones have to ask again."""
    with lock:
        current = list(shares.values())
        for share in current:
            phone = state["phones"].get(share.phone_id)
            if phone:
                phone["screen"] = False
        save_state()
    for share in current:
        share.stop(tell_phone="stopped")


def forget_screen(ws: WebSocket, phone_id: str) -> None:
    """This connection no longer wants the screen (tab closed, or it disconnected)."""
    share = shares.get(ws)
    if share:
        share.stop()
    with lock:
        ask = screen_asks.get(phone_id)
        if ask:
            ask["sockets"].pop(ws, None)
            if not ask["sockets"]:
                del screen_asks[phone_id]


def screen_status() -> dict:
    """For the window: who is asking to see the screen, and who is seeing it."""
    now = time.monotonic()
    with lock:
        expired = [phone_id for phone_id, ask in screen_asks.items() if now - ask["since"] > ASK_SECONDS]
    for phone_id in expired:
        answer_screen_ask(phone_id, False)  # nobody answered: that is a no
    with lock:
        def name(phone_id):
            return state["phones"].get(phone_id, {}).get("name", "A phone")
        return {
            "asks": [{"id": phone_id, "name": name(phone_id)} for phone_id in screen_asks],
            "sharing": [{"name": name(share.phone_id), **share.stats()} for share in shares.values()],
        }


def screen_touch(share: Share | None, parts: list) -> None:
    """A touch on the picture of the screen: "sc x y" left click, "sr x y" right
    click, "ss x y amount" scroll. x and y run 0-10000 across and down the
    monitor being shown, so they mean the same spot whatever size or zoom the
    phone displays the picture at."""
    if share is None or share.area is None:
        return  # only a phone that is being shown the screen can click on it
    try:
        nums = [int(n) for n in parts[1:]]
    except ValueError:
        return
    if len(nums) < 2:
        return
    left, top, width, height = share.area
    x = left + min(max(nums[0], 0), 10000) * (width - 1) // 10000
    y = top + min(max(nums[1], 0), 10000) * (height - 1) // 10000

    if parts[0] == "sc" and len(nums) == 2:
        pyautogui.moveTo(x, y)
        pyautogui.click()
        print("  screen: left click")
    elif parts[0] == "sr" and len(nums) == 2:
        pyautogui.moveTo(x, y)
        pyautogui.click(button="right")
        print("  screen: right click")
    elif parts[0] == "ss" and len(nums) == 3:
        pyautogui.moveTo(x, y)
        pyautogui.scroll(max(-MAX_STEP, min(MAX_STEP, nums[2])))


# -------------------------------------------------------------- web server ---

# Action name sent by the phone -> key pressed on the laptop (KEYS, below).
# The touchpad adds four mouse messages, handled in handle() below:
#   "m <dx> <dy>"  move the pointer by that many pixels
#   "s <amount>"   scroll (positive = up; 120 is one mouse-wheel notch)
#   "click"        left click
#   "rclick"       right click
#   "down" / "up"  hold / release the left button, for dragging
# The keyboard tab adds:
#   "t <text>"     type that text (everything after "t " is taken as-is)
MAX_STEP = 2000  # largest move/scroll accepted in one message
MAX_TEXT = 2000  # longest text typed from one message

mouse_held = False  # True while the phone is holding the left button down

# pyautogui.write() presses keys, and it worked out which keys make which
# letters from the keyboard language active when this program started.
user32 = ctypes.windll.user32
STARTUP_LANGUAGE = user32.GetKeyboardLayout(0) & 0xFFFF

# Key combinations, pressed together.
COMBOS = {
    "alttab": ("alt", "tab"),
    "altf4": ("alt", "f4"),
}

KEYS = {
    "playpause": "playpause",
    "back": "left",
    "forward": "right",
    "voldown": "volumedown",
    "volup": "volumeup",
    "mute": "volumemute",
    "fullscreen": "f",
    "next": "nexttrack",
    "prev": "prevtrack",
    "enter": "enter",
    "backspace": "backspace",
    "esc": "esc",
    "space": "space",
    "tab": "tab",
}

# We only press keys, so the "mouse in a screen corner aborts everything"
# failsafe would just make buttons randomly stop working.
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def https_only(request: Request, call_next):
    # Plain http:// gets a redirect and nothing else.
    if request.url.scheme != "https":
        return RedirectResponse(str(request.url.replace(scheme="https")), status_code=307)
    return await call_next(request)


@app.get("/")
def page(request: Request):
    # The page itself holds no secrets: it is what asks the phone to pair.
    note_visit(request.client.host, "page")
    return FileResponse(PAGE, headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    })


def came_from_our_page(ws: WebSocket) -> bool:
    """Browsers say which page opened a WebSocket. Refuse other websites' pages."""
    origin = ws.headers.get("origin")
    return origin is None or origin == f"https://{ws.headers.get('host')}"


@app.websocket("/ws")
async def remote(ws: WebSocket):
    global loop
    loop = asyncio.get_running_loop()
    if ws.url.scheme != "wss" or not came_from_our_page(ws):
        await ws.close(code=1008)  # never over plain ws://
        return

    # Accept first so the phone can be told *why* it is being turned away.
    await ws.accept()
    ip = ws.client.host
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_SECONDS))
        if not isinstance(hello, dict):
            raise ValueError
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
        await ws.close(code=NOT_ACCEPTED)
        return

    phone_id, answer = sign_in(hello, ws.headers.get("user-agent", ""))
    if phone_id is None:
        note_visit(ip, {PIN_LOCKED: "locked", NEW_PHONES_OFF: "refused"}.get(answer, "wrong"))
        await ws.close(code=answer)
        return
    note_visit(ip, "paired" if "token" in answer else "connected")

    live.setdefault(phone_id, set()).add(ws)
    try:
        await ws.send_text(json.dumps(answer))
        while True:
            message = await ws.receive_text()
            try:
                word = message.split(" ", 1)[0]
                if message == "f":  # "the frame you sent is on my screen"
                    share = shares.get(ws)
                    if share:
                        share.frame_shown()
                elif word == "screen":
                    await screen_command(ws, phone_id, message.split()[1:])
                elif word in ("sc", "sr", "ss"):
                    screen_touch(shares.get(ws), message.split())
                else:
                    handle(message)
            except Exception as error:  # one failed action must not drop the phone
                # Only the kind of error: its text could contain what was typed.
                print(f"  failed: {type(error).__name__}")
    except WebSocketDisconnect:
        pass
    finally:
        forget_screen(ws, phone_id)
        with lock:
            live[phone_id].discard(ws)
            if phone_id in state["phones"]:
                state["phones"][phone_id]["last_seen"] = datetime.datetime.now().isoformat(timespec="seconds")
                save_state()
        # If the phone drops mid-drag, never leave the button stuck down.
        hold_mouse(False)


def hold_mouse(held: bool) -> None:
    """Press or release the left button, ignoring repeats."""
    global mouse_held
    if held == mouse_held:
        return
    mouse_held = held
    if held:
        pyautogui.mouseDown()
    else:
        pyautogui.mouseUp()
    print("  hold" if held else "  release")


def focused_window_uses_startup_language() -> bool:
    """True if the window in focus has the keyboard language write() expects."""
    thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    return user32.GetKeyboardLayout(thread) & 0xFFFF == STARTUP_LANGUAGE


def paste_text(text: str) -> None:
    """Type text by putting it on the clipboard and pressing Ctrl+V."""
    try:
        previous = pyperclip.paste()
    except pyperclip.PyperclipException:
        previous = ""
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    if previous:
        time.sleep(0.3)  # let the app read the clipboard before the old text goes back
        pyperclip.copy(previous)


def type_text(text: str) -> None:
    """Type text into whatever has focus on the laptop."""
    if not text:
        return
    # Key presses only work for plain English, and only while the laptop's
    # keyboard is in the language they were mapped for. Arabic and anything
    # else goes through the clipboard, which works in every language.
    if text.isascii() and text.isprintable() and focused_window_uses_startup_language():
        pyautogui.write(text)
    else:
        paste_text(text)
    print(f"  typed {len(text)} characters")  # never log the text itself


def handle(message: str) -> None:
    """Act on one message from a paired phone. Anything unrecognised is ignored."""
    if message.startswith("t "):
        type_text(message[2 : 2 + MAX_TEXT])
        return

    key = KEYS.get(message)
    if key:
        pyautogui.press(key)
        print(f"  {message} -> {key}")
        return

    combo = COMBOS.get(message)
    if combo:
        pyautogui.hotkey(*combo)
        print(f"  {message} -> {'+'.join(combo)}")
        return

    parts = message.split()
    if not parts:
        return
    try:
        nums = [max(-MAX_STEP, min(MAX_STEP, int(n))) for n in parts[1:]]
    except ValueError:
        return

    command = parts[0]
    if command == "m" and len(nums) == 2:
        pyautogui.moveRel(nums[0], nums[1])
    elif command == "s" and len(nums) == 1:
        pyautogui.scroll(nums[0])
    elif command == "click" and not nums:
        pyautogui.click()
        print("  left click")
    elif command == "rclick" and not nums:
        pyautogui.click(button="right")
        print("  right click")
    elif command in ("down", "up") and not nums:
        hold_mouse(command == "down")


def phone_url(ip: str) -> str:
    """The address to type on the phone. The page then asks for the PIN."""
    return f"https://{ip}:{PORT}"


def qr_code(ip: str) -> qrcode.QRCode:
    """QR code for the phone.

    While new phones are allowed it carries the one-time pairing code, after a
    "#" so that the phone's browser keeps it to itself: that part of an address
    is never sent to the server, so it cannot end up in any request or log.
    """
    qr = qrcode.QRCode(border=2)
    with lock:
        qr.add_data(f"{phone_url(ip)}/#pair={pairing_token}" if state["allow_new"] else phone_url(ip))
    qr.make()
    return qr


def uvicorn_config(ip: str, **extra) -> uvicorn.Config:
    """Serve on that one address only, never on every adapter (0.0.0.0)."""
    return uvicorn.Config(app, host=ip, port=PORT, http=HttpOrHttps, access_log=False,
                          timeout_graceful_shutdown=2, **extra)


def print_banner(ip: str) -> None:
    print(f"\nRemote control is running. On your phone, open:\n\n    {phone_url(ip)}\n")
    if not sys.stdout.isatty():
        # Output that is not a real terminal may be a file. Keep secrets out of it.
        print("The PIN and QR code are only shown in a terminal or in the window (python app.py).\n")
        return
    if not state["allow_new"]:
        print("New phones are switched off (see the window: python app.py).\n")
        return
    print(f"    PIN: {pin[:3]} {pin[3:]}\n")
    print("Or scan this code, which pairs the phone without the PIN:\n")
    try:
        qr_code(ip).print_ascii(invert=True)
    except UnicodeEncodeError:
        print("(QR code needs a Unicode terminal - type the address instead.)")
    print("The first time, the phone warns that the connection is not private.\n"
          "Tap Advanced, then Proceed. Press Ctrl+C to stop.\n")


if __name__ == "__main__":
    if TLS is None:
        sys.exit("Stopping: without a certificate the remote would not be encrypted.")
    address = lan_address()
    if address is None:
        sys.exit("No private network found. Connect the laptop to Wi-Fi and start again.")
    network = network_info(address)
    if network and network["category"] == "Public":
        print(f"\nWARNING: Windows marks '{network['name']}' as a Public network. "
              "Only use the remote on a network you trust.")
    on_secrets_changed = lambda: print_banner(address)  # noqa: E731 - show the new PIN / QR code
    threading.Thread(target=keep_findable, args=(address, threading.Event()), daemon=True).start()
    print_banner(address)
    uvicorn.Server(uvicorn_config(address, log_level="warning")).run()
