"""Fixer Desktop tray icon: the owner's on/off switch.

Green = on, amber = working, grey = off. Hover for the state. Right-click:
  Turn on / Turn off          off stops the server entirely (asks it to quit itself, forces it only if it will not;
                              ComfyUI and the chat model go with it, all graphics memory and RAM returned)
  Free graphics memory        unloads the models but keeps the server on (they reload on the next request)
  Start with Windows          puts this tray icon in the Startup folder
  Turn on automatically       whether the server starts when the tray starts
  Pair a phone…               opens a window with the QR code
  Add Key…                    12-26: opens a window for the key of a connection he added (fixer_links.py)
  Fixer may update itself     12-23: whether the chat may install changes to its own code (off: it only hands them over)
  Undo Fixer's last update    12-23: shown when the running version is one Fixer installed itself: puts the one before back
  Open folder
  Quit                        stops the server the same way, then removes the icon (11-18: if not everything stopped
                              it tries once more first; Turn off then shows "Couldn't stop everything", not "Off";
                              a Quit still short after that shows a notification and keeps the icon ~5 s first)

Only one tray can run (a second one exits at once). The tray owns the server: it puts it in a job object, so if the
tray is ended in any way (Task Manager, a closing session) the server and its children end too. To control the install
from a terminal use fixerctl.py (status / stop / start / restart / deploy), never hand kills.

Settings for the tray itself live in tray.json beside it (no request data).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

import fixer_secure as sec      # the sealed log, the key for the server's own pages
import fixerctl as fx           # beside this file, in the install and in the repo's desktop folder

ROOT = Path(__file__).resolve().parent
PY = ROOT / "venv" / "Scripts" / "python.exe"
SERVER = ROOT / "fixer_desktop.py"
CONF = ROOT / "tray.json"
PORT = int(os.environ.get("FIXER_PORT", "8765"))
LOG = ROOT / "tray.log"
SELF = ROOT / "self"                                    # 12-23: Fixer's own updates (fixer_update.py)
STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Fixer Desktop.lnk"
NO_WINDOW = 0x08000000
STOP_FAILED = "Couldn't stop everything (see tray.log)"   # 11-18: shown instead of "Off" when a stop fell short
QUIT_NOTICE = ("Fixer Desktop couldn't stop everything before quitting. Some of it may still be running: "
               "restart the PC if so. In its folder, fixer_update.py log tray shows what stayed.")
QUIT_NOTICE_S = 5.0                                     # 11-18: a short Quit keeps the icon this long so it is seen
_sleep = time.sleep                                     # the checks swap this out


# tray.json stays plain: one switch of the tray, which fixerctl.py and fixer_knobs.py read and write too. No words of his are in it.
def load_conf() -> dict:
    try:
        return json.loads(CONF.read_text(encoding="utf-8"))
    except Exception:
        return {"on_at_login": True}


def save_conf(c: dict):
    CONF.write_text(json.dumps(c, indent=2), encoding="utf-8")


def log(msg: str):
    """One short line per stop (no request data), sealed (12-26): `fixer_update.py log tray` shows them. Never raises; the file is
    cut when it grows past 600 KB (a sealed line is about four times as long). What can't be sealed is not written."""
    try:
        if LOG.exists() and LOG.stat().st_size > 600_000:
            LOG.write_text("", encoding="utf-8")
        sec.append_log(LOG, (time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n").encode("utf-8"))
    except Exception:
        pass


def icon_image(state: str) -> Image.Image:
    color = {"off": (130, 130, 140), "idle": (60, 190, 110), "loaded": (60, 190, 110), "busy": (250, 190, 60),
             "starting": (90, 150, 230), "stopping": (225, 120, 90)}[state]
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(45, 35, 95, 255))
    d.line((14, 50, 40, 24), fill=(240, 240, 255, 255), width=7)
    d.ellipse((38, 8, 58, 28), fill=color + (255,))
    return img


CREATE_SUSPENDED = 0x00000004
SERVER_LOG = ROOT / "server.log"


def server_log():
    """Before a start. 11-20: the server's stderr (its warnings and any crash traceback; never request data) goes to server.log,
    started fresh once it passes 1 MB. Before this it went nowhere, so a server that stopped serving left no cause."""
    try:
        if SERVER_LOG.exists() and SERVER_LOG.stat().st_size > 1_500_000:      # sealed lines are a third longer
            SERVER_LOG.write_text("", encoding="utf-8")
        sec.seal_log(SERVER_LOG)
        sec.seal_log(LOG)
    except Exception as e:                              # noqa: BLE001
        log(f"server.log could not be sealed ({type(e).__name__})")
    _log_batch(time.strftime("--- %Y-%m-%d %H:%M:%S server start\n").encode())


def _log_batch(data: bytes):
    try:
        sec.append_log(SERVER_LOG, data)
    except Exception:                                   # noqa: BLE001
        pass                                            # dropped, never written readable


def keep_log(pipe):
    """12-24: what the server writes to stderr, sealed as it comes (an ordinary search finds nothing in server.log; read it
    with `fixerctl.py log`). It always goes on reading, so the server never waits on a full pipe."""
    def read():
        while True:
            try:
                data = pipe.read1(65536)
            except Exception:                           # noqa: BLE001
                return
            if not data:
                return
            _log_batch(data)
    threading.Thread(target=read, daemon=True, name="server-log").start()


def start_in_job(cmd: list[str], cwd, job) -> subprocess.Popen:
    """11-18: starts cmd suspended, puts it in `job`, then lets it run, so nothing it starts (the venv launcher's real
    Python, the server's children) can be born outside the job. If it cannot be resumed it is killed and started the
    old way (start, then add), and that is logged."""
    server_log()
    io = dict(stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    p = subprocess.Popen(cmd, cwd=str(cwd), creationflags=NO_WINDOW | CREATE_SUSPENDED, **io)
    added = job.add(p)
    if fx.resume_process(p):
        keep_log(p.stderr)
        if not added:
            log("server not placed in the tray's job (carrying on without it)")
        return p
    log("could not resume the suspended server; starting it the old way")
    try:
        p.kill()
        p.wait(10)
    except Exception:                                   # noqa: BLE001
        pass
    p = subprocess.Popen(cmd, cwd=str(cwd), creationflags=NO_WINDOW, **io)
    keep_log(p.stderr)
    if not job.add(p):
        log("server not placed in the tray's job (carrying on without it)")
    return p


class Tray:
    def __init__(self):
        self.conf = load_conf()
        self.proc: subprocess.Popen | None = None
        self.state = "off"
        self.detail = "Off"
        self.job = fx.Job()                             # the server lives in this: it ends when this tray ends
        self.stopping = False
        self.stop_failed = False                        # 11-18: the last stop fell short (shown instead of "Off")
        self.want_quit = False                          # 11-18: set and read only under quit_lock
        self.stop_running = False                       # a stop worker owns the stop (under quit_lock)
        self.quitting = False                           # the icon is about to go (after a Quit's stop)
        self.quit_lock = threading.Lock()
        self.stop_thread: threading.Thread | None = None
        self.icon = pystray.Icon("fixer", icon_image("off"), "Fixer Desktop — Off", menu=self.menu())

    # ---- server process

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def turn_on(self, *_):
        with self.quit_lock:                            # 11-18: read together with the stop worker's last step
            if self.stopping or self.quitting:
                return
        if self.running():
            return
        if self.reachable():                            # already serving (started by hand or by an older tray): adopt it
            return
        self.job.close()                                # a fresh job each time; closing the old one clears strays
        self.job = fx.Job()
        self.stop_failed = False
        self.proc = start_in_job([str(PY), "-u", str(SERVER)], ROOT, self.job)
        self.set("starting", "Starting…")

    def stop_all(self, quit_after: bool = False):
        """Stops the server, ComfyUI and the chat model, off the menu thread; then (Quit) removes the icon."""
        # 11-18: want_quit and stop_running change together under quit_lock, and the worker reads want_quit under it
        # in the same step that ends its run: a Quit clicked while a stop is finishing is either seen by that worker
        # or finds no worker and starts its own. It can no longer fall between the two.
        with self.quit_lock:
            if self.quitting:
                return                                  # 11-18: the icon is already going (e.g. the 5 s notice)
            if quit_after:
                self.want_quit = True
            if self.stop_running:
                return                                  # already stopping; it sees the Quit before it finishes
            self.stop_running = True
            self.stopping = True
        try:
            self.stop_thread = threading.Thread(target=self._stop_worker, daemon=False, name="tray-stop")
            self.stop_thread.start()
        except BaseException:
            with self.quit_lock:
                self.stop_running = self.stopping = False
            raise

    def _stop_worker(self):
        ok, retried, quit_now, ended = False, False, False, False
        try:
            self.set("stopping", "Stopping…")
            ok = self._stop_once()
            while True:
                with self.quit_lock:
                    quit_now = self.want_quit
                    if ok or not quit_now or retried:
                        self.stop_failed = not ok
                        self.proc = None
                        # 11-18: set in the same step that clears "stopping", so Turn on can never start a
                        # server in between
                        self.quitting = self.quitting or quit_now
                        self.stopping = False
                        self.stop_running = False
                        ended = True
                        break
                log("not everything stopped; trying once more before quitting")   # Quit tries once more first
                retried = True
                ok = self._stop_once()
        finally:
            if not ended:                               # an unexpected error: never leave the tray stuck 'Stopping'
                with self.quit_lock:
                    self.stop_failed = not ok
                    quit_now = self.want_quit
                    self.quitting = self.quitting or quit_now
                    self.stopping = False
                    self.stop_running = False
        self.set("off", "Off" if ok else STOP_FAILED)
        if quit_now:                                    # quitting is already set: Turn on and Quit are ignored now
            if not ok:
                self._show_quit_failure()
            self.icon.stop()

    def _show_quit_failure(self):
        """11-18: a Quit that fell short: a Windows notification (when this pystray has one), and the icon stays with
        its "Couldn't stop everything" title for QUIT_NOTICE_S seconds. Nothing here can stop the quit."""
        log("quit fell short; showing it before the icon goes")
        try:
            notify = getattr(self.icon, "notify", None)
            if callable(notify) and getattr(self.icon, "HAS_NOTIFICATION", True):
                notify(QUIT_NOTICE, "Fixer Desktop")
        except Exception as ex:                         # noqa: BLE001
            log(f"notification failed: {type(ex).__name__}")
        try:
            _sleep(QUIT_NOTICE_S)
        except Exception:                               # noqa: BLE001
            pass

    def _stop_once(self) -> bool:
        """One run of the shared stop routine. True only when it reports everything stopped."""
        try:
            rep = fx.stop_everything(ROOT, PORT, proc=self.proc, job=self.job,
                                     protect={os.getpid(), os.getppid()}, say=log)
            log(f"stopped: polite={rep['polite']} forced={rep['forced']} swept={rep['swept']} "
                f"port_closed={rep['port_closed']} remaining={rep['remaining']} unkilled={rep.get('unkilled', [])} "
                f"ok={rep['ok']}")
        except Exception as ex:                         # noqa: BLE001
            log(f"stop failed: {type(ex).__name__}: {ex}")
            return False
        if rep.get("ok"):                               # nothing runs now; a server that was forced or had crashed wiped nothing
            self.wipe_work()
        return bool(rep.get("ok"))

    def wipe_work(self):
        """What jobs had while they ran goes (run/ and tmp/: photos, recordings, outputs, command scripts)."""
        try:
            if not sec.wipe_work(ROOT):
                log("some temporary files could not be deleted; the next start tries again")
        except Exception as ex:                         # noqa: BLE001
            log(f"temporary files not deleted: {type(ex).__name__}")

    def turn_off(self, *_):
        self.stop_all(False)

    def free_gpu(self, *_):
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/local/unload", method="POST",
                                                          headers=sec.local_headers(ROOT)),
                                   timeout=60).read()
        except Exception:
            pass

    def reachable(self) -> dict | None:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{PORT}/local/state", headers=sec.local_headers(ROOT))
            with urllib.request.urlopen(req, timeout=2) as r:
                return json.loads(r.read())
        except Exception:
            return None

    # ---- display

    def set(self, state: str, detail: str):
        if (state, detail) == (self.state, self.detail):
            return
        self.state, self.detail = state, detail
        self.icon.icon = icon_image(state)
        self.icon.title = f"Fixer Desktop — {detail}"[:127]
        self.icon.update_menu()

    def watch(self):
        while True:
            if self.stopping:
                time.sleep(0.5)
                continue
            s = self.reachable()
            if s is None:
                if self.state == "starting" and self.running():
                    pass
                else:
                    self.set("off", STOP_FAILED if self.stop_failed else "Off")
            elif s.get("busy"):
                self.set("busy", "Working…")
            elif s.get("loaded") or s.get("comfy") or s.get("llama"):   # ComfyUI and the chat model hold memory too
                self.set("loaded", "On, ready")
            else:
                self.set("idle", "On, ready")
            time.sleep(2)

    # ---- startup / pairing

    def startup_enabled(self) -> bool:
        return STARTUP.exists()

    def toggle_startup(self, *_):
        if STARTUP.exists():
            STARTUP.unlink()
        else:
            pyw = ROOT / "venv" / "Scripts" / "pythonw.exe"
            # 12-23: through self/start.pyw when it is there: an update of Fixer's own that a power cut interrupted is
            # undone before the tray starts
            stub = SELF / "start.pyw"
            ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');$s.TargetPath='{t}';"
                  "$s.Arguments='\"{a}\"';$s.WorkingDirectory='{w}';$s.Description='Fixer Desktop tray';$s.Save()"
                  ).format(lnk=STARTUP, t=pyw, a=stub if stub.is_file() else Path(__file__).resolve(), w=ROOT)
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW, capture_output=True)
        self.icon.update_menu()

    def toggle_on_at_login(self, *_):
        self.conf["on_at_login"] = not self.conf.get("on_at_login", True)
        save_conf(self.conf)
        self.icon.update_menu()

    # ---- Fixer's own updates (12-23; fixer_update.py does the work, from its frozen copy)

    def may_self_update(self) -> bool:
        try:
            return json.loads(sec.read_text(SELF / "settings.json")).get("install") is True
        except Exception:
            return False

    def toggle_self_update(self, *_):
        try:
            SELF.mkdir(exist_ok=True)
            sec.save_record(SELF / "settings.json", json.dumps({"install": not self.may_self_update()}), ROOT)
        except Exception as e:                       # noqa: BLE001
            log(f"self-update switch: {type(e).__name__}")
        self.icon.update_menu()

    def own_update(self) -> bool:
        """Is the running version one that Fixer installed itself?"""
        try:
            gen = json.loads((SELF / "current.json").read_text(encoding="utf-8")).get("gen")
            return json.loads((SELF / "gens" / str(gen) / "manifest.json").read_text(encoding="utf-8")).get("by") == "fixer"
        except Exception:
            return False

    def undo_update(self, *_):
        """Puts the version before Fixer's last update back. It runs in a process of its own, because it stops this
        tray and starts a new one; started any other way it would be ended together with this tray."""
        pyw = PY.with_name("pythonw.exe")
        try:
            method, pid = fx.launch_detached(pyw if pyw.exists() else PY, [SELF / "start.pyw", "back"], ROOT, say=log)
            if method != "cim" and pid:
                fx.kill_tree(pid)
                log("undo not started: it could not be started apart from the tray")
                return
            log(f"undo of Fixer's last update started (pid {pid})")
        except Exception as e:                       # noqa: BLE001
            log(f"undo: {type(e).__name__}: {e}")

    def pair(self, *_):
        # 11-19: straight to a QR window (pythonw, no console). The old `cmd /c start ... cmd /k "<quoted>"` reached
        # cmd as \"...\" (Python's argument quoting), which cmd reported as "not recognized", and gave pair.py no name.
        self._window("pair.py")

    def add_key(self, *_):
        self._window("fixer_links.py")

    def _window(self, script: str):
        pyw = PY.with_name("pythonw.exe")
        try:
            subprocess.Popen([str(pyw if pyw.exists() else PY), str(ROOT / script), "--window"],
                             cwd=str(ROOT), creationflags=NO_WINDOW)
        except Exception as e:                       # noqa: BLE001
            log(f"couldn't start {script}: {e}")

    def open_folder(self, *_):
        os.startfile(str(ROOT))

    def open_skills(self, *_):
        # never made here: the server makes it, hidden and with the examples in it (brain_skills.make_first)
        folder = sec.skills_folder(ROOT)
        if folder.is_dir():
            os.startfile(str(folder))
            return
        log("skills: no folder yet")
        notify = getattr(self.icon, "notify", None)
        if callable(notify):
            try:
                notify("Turn Fixer on once first.", "Fixer Desktop")
            except Exception:                            # noqa: BLE001
                pass

    def open_workflows(self, *_):
        folder = sec.at(ROOT, "skills/My workflows")   # the server makes it when Saved Workflows is switched on
        if folder.is_dir():
            os.startfile(str(folder))

    def quit(self, *_):
        self.stop_all(True)                             # the server first, then the icon

    def menu(self):
        on = lambda item: self.state not in ("off", "stopping")  # noqa: E731
        return pystray.Menu(
            pystray.MenuItem(lambda item: f"Fixer Desktop — {self.detail}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Turn on", self.turn_on, visible=lambda i: self.state == "off", default=True),
            pystray.MenuItem("Turn off", self.turn_off, visible=on),
            pystray.MenuItem("Free graphics memory", self.free_gpu, visible=lambda i: self.state == "loaded"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Start with Windows", self.toggle_startup, checked=lambda i: self.startup_enabled()),
            pystray.MenuItem("Turn on automatically", self.toggle_on_at_login,
                             checked=lambda i: self.conf.get("on_at_login", True)),
            pystray.MenuItem("Pair a phone…", self.pair),
            pystray.MenuItem("Add Key…", self.add_key),
            pystray.MenuItem("Fixer may update itself", self.toggle_self_update, checked=lambda i: self.may_self_update()),
            pystray.MenuItem("Undo Fixer's last update", self.undo_update, visible=lambda i: self.own_update()),
            pystray.MenuItem("My skills", self.open_skills),
            pystray.MenuItem("My workflows", self.open_workflows, visible=lambda i: sec.at(ROOT, "skills/My workflows").is_dir()),
            pystray.MenuItem("Open folder", self.open_folder),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit),
        )

    def run(self):
        # first of all: what a run that was stopped, crashed or killed left behind goes, when no server is there to own it
        if not fx.port_open(PORT):                      # (one that listens but does not answer may still hold them)
            self.wipe_work()
        # 12-23: --on (the updater, restarting what was running) turns the server on whatever the saved choice
        if "--on" in sys.argv or (self.conf.get("on_at_login", True) and "--no-autostart" not in sys.argv):
            self.turn_on()
        threading.Thread(target=self.watch, daemon=True).start()
        self.icon.run()


def unfinished_update() -> bool:
    """12-23: did an update of Fixer's own stop part way (a power cut), with no updater still at work? Then the files
    here may be a mix, and the recovery code has to put the last good set back before anything starts."""
    try:
        state = json.loads((SELF / "journal.json").read_text(encoding="utf-8")).get("state")
    except FileNotFoundError:
        return False
    except Exception:                                   # noqa: BLE001 - a journal that cannot be read counts
        state = "probing"
    if state not in ("swapping", "probing", "reverting") or not (SELF / "start.pyw").is_file():
        return False
    try:
        import msvcrt
        with open(SELF / "update.lock", "a+b") as f:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)     # free: nobody is working on it (closing lets go again)
        return True
    except Exception:                                   # noqa: BLE001 - held: the updater started this tray itself
        return False


if __name__ == "__main__":
    _held = fx.acquire_single()                         # first thing: one tray only
    if _held is None:
        sys.exit(0)
    # hand over to the recovery code; it starts a tray when it is done. --no-handover: the start stub could run no
    # recovery code and fell back to this tray, so handing over again would only go round in circles.
    if "--no-handover" not in sys.argv and unfinished_update():
        fx.release_single(_held)
        fx.launch_detached(sys.executable, [SELF / "start.pyw", "launch", *sys.argv[1:]], ROOT, say=log)
        sys.exit(0)
    Tray().run()
