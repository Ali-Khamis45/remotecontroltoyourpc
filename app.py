"""Phone Remote as a small Windows app.

Starts the server from server.py and shows a window with the QR code, the PIN,
the paired phones and the settings. This is the file PyInstaller turns into
PhoneRemote.exe (see build.bat).

Run from source:  python app.py
"""

import ctypes
import datetime
import math
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import winreg
from pathlib import Path
from tkinter import messagebox

# A windowed .exe has no console at all, so print() and the web server's
# logging need somewhere harmless to write.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import uvicorn  # noqa: E402

import server  # noqa: E402

APP_NAME = "Phone Remote"

# "Run on Windows startup" is one value in the current user's Run key.
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PhoneRemote"

# Same colours as the phone page.
BODY = "#1b1626"
KEY = "#2b2439"
KEY_TOP = "#3b3250"
INK = "#ece6f5"
INK_DIM = "#9a90ad"
YELLOW = "#f2c14e"
GREEN = "#5fd39a"
RED = "#ef6b6b"
SHARING = "#c0392b"   # the "screen is being shared" banner
ASKING = "#f2c14e"    # the "may this phone see the screen?" banner
DARK = "#2a1f05"

# What to say about the last thing a phone did (see server.last_visit), and for
# how long. If a phone cannot connect and none of these appear, its request
# never reached the laptop at all.
HINT_SECONDS = 90
HINTS = {
    "cert": ("A phone is at the security warning. On the phone, tap Advanced, then Proceed.", YELLOW),
    "wrong": ("A phone offered a wrong PIN or a code that was already used.", RED),
    "locked": ("A phone tried the PIN while PIN entry is locked.", RED),
    "refused": ("A phone tried to pair, but \"Allow new phones\" is off.", RED),
    "paired": ("A new phone has been paired.", GREEN),
}


def startup_command() -> str:
    """The command Windows should run at sign-in to start this app minimised."""
    if getattr(sys, "frozen", False):  # running as PhoneRemote.exe
        return f'"{sys.executable}" --minimized'
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    return f'"{pythonw}" "{Path(__file__).resolve()}" --minimized'


def startup_enabled() -> bool:
    """True if Windows is set to start *this copy* of the app at sign-in."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == startup_command()
    except FileNotFoundError:
        return False


def set_startup(enabled: bool) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


FIREWALL_RULE = "Phone Remote"


def firewall_knows(program: str) -> bool:
    """True if Windows Firewall already has an incoming rule for this program.

    Reading the rules needs no special rights. If they cannot be read, assume
    yes rather than pester.
    """
    try:
        listing = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=all", "dir=in", "verbose"],
            capture_output=True, text=True, errors="replace", timeout=40,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
    except Exception:
        return True
    return program.lower() in listing.lower()


def add_firewall_rule(program: str) -> bool:
    """Ask Windows (with its "allow this app to make changes?" prompt) to let
    phones on the network reach this one program on this one port."""
    rule = (f'advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in action=allow '
            f'program="{program}" protocol=TCP localport={server.PORT} profile=private,public')
    started = ctypes.windll.shell32.ShellExecuteW(None, "runas", "netsh", rule, None, 0)
    if started <= 32:  # the person said No to Windows, or it could not start
        return False
    for _ in range(40):  # the rule appears a moment after Yes is clicked
        time.sleep(0.25)
        found = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        ).returncode == 0
        if found:
            return True
    return False


def ask_firewall() -> None:
    """First run: get Windows Firewall's permission, with an explanation.

    Without it Windows shows its own, vaguer question the moment the program
    starts listening, and a wrong click there silently blocks every phone.
    """
    program = sys.executable
    if server.LOCAL_ONLY or server.state["firewall"] == program:
        return  # already dealt with for this copy of the program
    if not firewall_knows(program):
        wanted = messagebox.askyesno(
            APP_NAME,
            "Allow your phone to reach this PC?\n\n"
            "Phone Remote needs one Windows Firewall permission so that your phone can connect "
            "over your Wi-Fi.\n\n"
            f"It lets other devices on your network reach Phone Remote only, on port {server.PORT}. "
            "Nothing else on this PC is opened, and a phone still has to be paired before it can "
            "do anything.\n\n"
            "After you click Yes, Windows asks \"Do you want to allow this app to make changes "
            "to your device?\" for \"Network Command Shell\". Click Yes there too.",
        )
        if not wanted:
            return  # not now: ask again next time
        if not add_firewall_rule(program):
            messagebox.showwarning(
                APP_NAME,
                "The firewall permission was not added, so your phone may not be able to connect.\n\n"
                "To add it yourself: open Windows Security > Firewall & network protection > "
                "Allow an app through firewall > Change settings > Allow another app, choose "
                f"this program, and tick both Private and Public.\n\n{program}",
            )
            return
    server.set_firewall_done(program)


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_one_copy = None  # kept so the mark below lasts as long as the program runs


def already_running() -> bool:
    """True if another copy of the app is open (it would fight over the port)."""
    global _one_copy
    name = "PhoneRemote-one-copy" + ("-test" if server.LOCAL_ONLY else "")
    _one_copy = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def when(iso: str) -> str:
    return datetime.datetime.fromisoformat(iso).strftime("%d %b, %H:%M")


class WebServer:
    """The web server, listening on exactly one address at a time.

    It is tied to the laptop's own address on the local network rather than to
    every adapter, so it has to move when that address changes.
    """

    def __init__(self) -> None:
        self.ip = None
        self.uvicorn = None
        self.thread = None
        self.announcing = None

    def serve_on(self, ip: str | None) -> None:
        if ip == self.ip:
            return
        self.stop()
        self.ip = ip
        if ip is None:
            return
        # log_config=None: uvicorn's default logging setup assumes a console exists.
        self.uvicorn = uvicorn.Server(server.uvicorn_config(ip, log_config=None))
        self.thread = threading.Thread(target=self.uvicorn.run, daemon=True)
        self.thread.start()
        # Keep telling the network where this PC is, so phones can find it.
        self.announcing = threading.Event()
        threading.Thread(target=server.keep_findable, args=(ip, self.announcing), daemon=True).start()

    def stop(self) -> None:
        if self.announcing:
            self.announcing.set()
            self.announcing = None
        if self.uvicorn:
            self.uvicorn.should_exit = True
            self.thread.join(timeout=6)
        self.uvicorn = self.thread = None

    def failed(self) -> bool:
        """True if the server gave up, which means the port was not free."""
        return self.thread is not None and not self.thread.is_alive()


class Window:
    def __init__(self, root: tk.Tk, web: WebServer) -> None:
        self.root = root
        self.web = web
        # Windows may be set to 125% or 150% scaling; size things to match.
        self.scale = root.winfo_fpixels("1i") / 96
        self.pairing_shown = None   # what the left side currently shows
        self.phones_shown = None    # what the phone list currently shows
        self.network = None         # what Windows says about the network
        self.network_ip = None
        self.network_checked = 0.0
        self.network_checking = False
        self.banner_shown = None    # what the banner currently says

        root.title(APP_NAME)
        root.configure(bg=BODY, padx=24, pady=20)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)

        # Across the top, only while a phone is asking to see the screen or is seeing it.
        self.banner = tk.Frame(root, bg=SHARING, padx=14, pady=10)
        self.banner.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 16))
        self.banner.grid_remove()

        left = tk.Frame(root, bg=BODY)
        left.grid(row=1, column=0, sticky="n")
        right = tk.Frame(root, bg=BODY)
        right.grid(row=1, column=1, sticky="n", padx=(round(28 * self.scale), 0))
        self.wide = round(250 * self.scale)

        def label(parent, text="", size=10, color=INK, bold=False, wrap=False, **pack):
            widget = tk.Label(parent, text=text, bg=BODY, fg=color,
                              font=("Segoe UI", size, "bold" if bold else "normal"))
            if wrap:
                widget.configure(wraplength=self.wide, justify=pack.get("justify", "center"))
                pack.pop("justify", None)
            widget.pack(**pack)
            return widget

        # ---- left: pairing a phone ----
        self.title = label(left, size=12, bold=True)
        label(left, "Phone and laptop must be on the same Wi-Fi", 9, INK_DIM, pady=(0, 10))
        self.qr = tk.Canvas(left, bg="white", highlightthickness=0, width=self.wide, height=self.wide)
        self.qr.pack()
        label(left, "The first time, the phone says the connection is not private. "
                    "Tap Advanced, then Proceed.", 9, YELLOW, wrap=True, pady=(8, 0))
        label(left, "or type this address and enter the PIN", 9, INK_DIM, pady=(10, 0))
        self.url = label(left, size=12, bold=True)
        self.pin = label(left, size=26, color=YELLOW, bold=True)
        self.pin_note = label(left, size=9, color=INK_DIM, wrap=True)

        # ---- right: who is paired, and the settings ----
        label(right, "Paired phones", 12, bold=True, anchor="w")
        self.phones = tk.Frame(right, bg=BODY, width=self.wide)
        self.phones.pack(fill="x", pady=(4, 10))

        def checkbox(text, variable, command):
            tk.Checkbutton(
                right, text=text, variable=variable, command=command,
                bg=BODY, fg=INK, selectcolor=BODY, activebackground=BODY, activeforeground=INK,
                font=("Segoe UI", 10), cursor="hand2",
            ).pack(anchor="w")

        self.allow_new = tk.BooleanVar(value=server.state["allow_new"])
        checkbox("Allow new phones", self.allow_new, lambda: server.set_allow_new(self.allow_new.get()))
        self.startup = tk.BooleanVar(value=startup_enabled())
        checkbox("Run on Windows startup", self.startup, self.toggle_startup)

        self.warning = label(right, size=9, color=RED, wrap=True, justify="left", anchor="w", pady=(10, 0))
        self.hint = label(right, size=9, wrap=True, justify="left", anchor="w", pady=(6, 0))
        label(right, "Closing this window turns the remote off.", 9, INK_DIM, anchor="w", pady=(10, 0))
        label(right, f"Version {server.__version__}", 8, KEY_TOP, anchor="w", pady=(6, 0))

        self.refresh()

    def close(self) -> None:
        """Closing the window turns everything off, in order, and leaves nothing
        running: no screen sharing, no held mouse button, no open port."""
        self.root.withdraw()  # disappear at once; the rest takes a moment
        for share in list(server.shares.values()):
            share.stop()
        server.hold_mouse(False)  # in case a phone was in the middle of a drag
        self.web.stop()  # says goodbye to connected phones, then frees the port
        self.root.destroy()

    def toggle_startup(self) -> None:
        try:
            set_startup(self.startup.get())
        except OSError as error:
            self.startup.set(startup_enabled())
            messagebox.showerror(APP_NAME, f"Could not change the startup setting.\n\n{error}")

    # ---- left side ----

    def draw_qr(self, ip: str | None) -> None:
        self.qr.delete("all")
        if ip is None:
            return
        matrix = server.qr_code(ip).get_matrix()
        box = self.wide // len(matrix)
        edge = (self.wide - box * len(matrix)) // 2
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    self.qr.create_rectangle(edge + x * box, edge + y * box,
                                             edge + (x + 1) * box, edge + (y + 1) * box,
                                             fill="black", width=0)

    def show_pairing(self, ip: str | None) -> None:
        with server.lock:
            allow = server.state["allow_new"]
            pin = server.pin
            code = server.pairing_token
        locked_minutes = math.ceil(server.pin_locked_seconds() / 60)
        showing = (ip, allow, pin, code, locked_minutes, self.web.failed())
        if showing == self.pairing_shown:
            return
        self.pairing_shown = showing

        if ip is None:
            # No private network: nothing is being served at all.
            self.title.configure(text="Not connected")
            self.draw_qr(None)
            self.url.configure(text="Waiting for Wi-Fi…", fg=RED)
            self.pin.configure(text="")
            self.pin_note.configure(text="The remote only runs on a private home or office network address.")
            return
        if self.web.failed():
            self.title.configure(text="Cannot start")
            self.draw_qr(None)
            self.url.configure(text=f"Port {server.PORT} is in use", fg=RED)
            self.pin.configure(text="")
            self.pin_note.configure(text="Another program is using it. Close that program, then reopen this one.")
            return

        self.draw_qr(ip)
        self.url.configure(text=server.phone_url(ip), fg=INK)
        if not allow:
            self.title.configure(text="New phones are switched off")
            self.pin.configure(text="PIN off", fg=INK_DIM)
            self.pin_note.configure(text="Paired phones still work. Tick \"Allow new phones\" to pair another.")
        elif locked_minutes:
            self.title.configure(text="Scan with your phone's camera")
            self.pin.configure(text="PIN locked", fg=RED)
            self.pin_note.configure(text=f"Too many wrong PINs. PIN entry is back in {locked_minutes} min. "
                                         "The QR code still works.")
        else:
            self.title.configure(text="Scan with your phone's camera")
            self.pin.configure(text=f"{pin[:3]} {pin[3:]}", fg=YELLOW)
            self.pin_note.configure(text="The code and the PIN each pair one phone, then change.")

    # ---- right side ----

    def show_phones(self) -> None:
        phones = server.paired_phones()
        if phones == self.phones_shown:
            return
        self.phones_shown = phones
        for old in self.phones.winfo_children():
            old.destroy()
        if not phones:
            tk.Label(self.phones, text="No phones paired yet.", bg=BODY, fg=INK_DIM,
                     font=("Segoe UI", 10)).pack(anchor="w")
        for phone in phones:
            row = tk.Frame(self.phones, bg=BODY)
            row.pack(fill="x", pady=3)
            tk.Button(
                row, text="Revoke", command=lambda phone_id=phone["id"]: self.revoke(phone_id),
                bg=KEY, fg=INK, activebackground=KEY_TOP, activeforeground=INK,
                relief="flat", font=("Segoe UI", 9), padx=10, cursor="hand2",
            ).pack(side="right", padx=(12, 0))
            tk.Label(row, text=phone["name"], bg=BODY, fg=INK, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            if phone["connected"]:
                status, color = "connected now", GREEN
                if phone["screen"]:
                    status += " · may see the screen"
            elif phone["last_seen"]:
                status, color = f"last seen {when(phone['last_seen'])}", INK_DIM
            else:
                status, color = f"paired {when(phone['paired'])}", INK_DIM
            tk.Label(row, text=status, bg=BODY, fg=color, font=("Segoe UI", 9)).pack(anchor="w")

    def show_banner(self) -> None:
        """Screen sharing: the question, and then the reminder for as long as it lasts."""
        status = server.screen_status()
        if status["sharing"]:
            names = ", ".join(share["name"] for share in status["sharing"])
            rate = round(max(share["fps"] for share in status["sharing"]))
            showing = ("sharing", names, rate)
        elif status["asks"]:
            showing = ("ask", status["asks"][0]["id"], status["asks"][0]["name"])
        else:
            showing = None
        if showing == self.banner_shown:
            return
        was = self.banner_shown
        self.banner_shown = showing

        for old in self.banner.winfo_children():
            old.destroy()
        if showing is None:
            self.banner.grid_remove()
            self.root.title(APP_NAME)
            return

        def button(text, command, bg, fg):
            tk.Button(self.banner, text=text, command=command, bg=bg, fg=fg, activebackground=bg,
                      activeforeground=fg, relief="flat", font=("Segoe UI", 10, "bold"),
                      padx=14, pady=2, cursor="hand2").pack(side="right", padx=(8, 0))

        if showing[0] == "sharing":
            self.banner.configure(bg=SHARING)
            button("Stop", server.stop_screen_sharing, "white", SHARING)
            tk.Label(self.banner, text=f"Screen is being shared with {showing[1]}  ·  {showing[2]} fps",
                     bg=SHARING, fg="white", font=("Segoe UI", 11, "bold")).pack(side="left")
            self.root.title(f"Sharing screen - {APP_NAME}")
        else:
            phone_id = showing[1]
            self.banner.configure(bg=ASKING)
            button("Don't allow", lambda: server.answer_screen_ask(phone_id, False), DARK, "white")
            button("Allow", lambda: server.answer_screen_ask(phone_id, True), "white", DARK)
            tk.Label(self.banner, text=f"{showing[2]} wants to see this laptop's screen.",
                     bg=ASKING, fg=DARK, font=("Segoe UI", 11, "bold")).pack(side="left")
            self.root.title(f"Allow screen sharing? - {APP_NAME}")
            if was is None or was[0] != "ask":
                self.come_forward()  # the question must be seen to be answered
        self.banner.grid()

    def come_forward(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(1500, lambda: self.root.attributes("-topmost", False))
        self.root.bell()

    def revoke(self, phone_id: str) -> None:
        server.revoke(phone_id)  # also disconnects it if it is connected right now
        self.show_phones()

    def check_network(self, ip: str | None) -> None:
        """Ask Windows, in the background, whether this network is Public."""
        if ip is None:
            self.network = self.network_ip = None
            return
        public = self.network is None or self.network["category"] == "Public"
        due = ip != self.network_ip or time.monotonic() - self.network_checked > (20 if public else 120)
        if self.network_checking or not due:
            return
        self.network_checking = True

        def ask() -> None:
            self.network = server.network_info(ip)
            self.network_ip = ip
            self.network_checked = time.monotonic()
            self.network_checking = False

        threading.Thread(target=ask, daemon=True).start()

    def show_warning(self) -> None:
        if self.network and self.network["category"] == "Public":
            self.warning.configure(text=(
                f"Warning: Windows marks \"{self.network['name']}\" as a Public network. "
                "Only use the remote on a network you trust. If this is your home Wi-Fi, set it to "
                "Private in Windows Settings > Network & internet."))
        else:
            self.warning.configure(text="")

    def refresh(self) -> None:
        """Runs a few times a second."""
        ip = server.lan_address()
        self.web.serve_on(ip)  # follows the laptop from network to network
        self.check_network(ip)

        self.show_banner()
        self.show_pairing(ip)
        self.show_phones()
        self.show_warning()
        self.allow_new.set(server.state["allow_new"])

        visit = server.last_visit
        text, color = "", INK_DIM
        if visit and time.monotonic() - visit[0] < HINT_SECONDS and visit[2] in HINTS:
            text, color = HINTS[visit[2]]
        self.hint.configure(text=text, fg=color)

        self.root.after(500, self.refresh)


def main() -> None:
    root = tk.Tk()
    root.withdraw()

    if already_running():
        messagebox.showerror(APP_NAME, f"{APP_NAME} is already running.\n\nLook for its window on the taskbar.")
        return
    if server.TLS is None:
        messagebox.showerror(
            APP_NAME,
            "Could not create the security certificate, so the remote will not start.\n\n"
            f"Check that this folder can be written to:\n{server.DATA_DIR}",
        )
        return

    ask_firewall()
    server.can_ask = True  # there is a window, so "may this phone see the screen?" can be asked
    Window(root, WebServer())
    root.deiconify()
    if "--minimized" in sys.argv:
        root.iconify()  # started by Windows at sign-in: stay out of the way
    root.mainloop()  # returns when the window is closed, which ends the program


if __name__ == "__main__":
    main()
