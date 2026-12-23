"""Tests for the tray icon and the notifications on Linux (app/tray_linux.py), on a private dbus-daemon with
stand-ins for the desktop: a StatusNotifierWatcher (the tray), a notification server, and a connection that sends
what a tray host sends for the user's clicks. No display is needed, and nothing reaches the real session bus.

They skip without dbus-daemon or jeepney, unless SEDJEM_DBUS_REQUIRED=1 is set (as CI does on Linux).
Run: .venv/bin/python -m unittest tests.test_tray_linux -v
Needs: dbus-daemon (the dbus package) and jeepney (requirements-desktop.txt, Linux only)
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import tray_linux  # noqa: E402
from app.jobs import Store  # noqa: E402

try:
    import jeepney
    from jeepney import DBusAddress, HeaderFields, MatchRule, MessageType, message_bus
    from jeepney.io.blocking import open_dbus_connection
except ImportError:
    jeepney = None

REQUIRED = os.environ.get("SEDJEM_DBUS_REQUIRED") == "1"
DAEMON = shutil.which("dbus-daemon")
MISSING = ("no jeepney" if jeepney is None else "no dbus-daemon" if not DAEMON or os.name == "nt" else None)
ICON = str(ROOT / "app" / "static" / "icon-512.png")
# A session bus of its own: no service files, so nothing on this computer is started on it
CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir={dir}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>
</policy></busconfig>
"""
# The desktop app with a decoder that never ends, so that a recording is being read for as long as a test needs. The
# first argument is a file it writes once it reads; the others are the app's. A browser's end counts as the close of
# its window at once
READING = """
import sys, time
from pathlib import Path
from app import desktop, jobs
from app.server import App
jobs.convert = lambda *a: (Path(sys.argv[1]).touch(), time.sleep(300))
App.probe_gpu = lambda self: None
desktop.HANDED_OVER = 0
desktop.main(sys.argv[2:])
"""


def wait_for(test, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return test()


class Service(threading.Thread):
    """A stand-in desktop service: owns a name on the bus and answers calls on its own thread. close() releases the
    name, as when the service ends."""
    NAME = None

    def __init__(self, address):
        super().__init__(daemon=True)
        self.address = address
        self.conn = open_dbus_connection(bus=address)
        self.conn.send_and_get_reply(message_bus.RequestName(self.NAME), timeout=3)
        self.todo, self.lock, self.done = [], threading.Lock(), threading.Event()
        self.start()

    def later(self, fn):
        """Run fn on the service's thread (its connection is used by one thread only)."""
        with self.lock:
            self.todo.append(fn)

    def run(self):
        while not self.done.is_set():
            with self.lock:
                todo, self.todo = self.todo, []
            for fn in todo:
                fn()
            try:
                msg = self.conn.receive(timeout=0.05)
            except TimeoutError:
                continue
            except OSError:  # the bus has ended
                break
            if msg.header.message_type == MessageType.method_call:
                self.call(msg, msg.header.fields.get(HeaderFields.member), msg.header.fields.get(HeaderFields.sender))
        self.conn.close()

    def reply(self, msg, signature=None, body=()):
        self.conn.send(jeepney.new_method_return(msg, signature, body))

    def call(self, msg, member, sender):
        self.conn.send(jeepney.new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod"))

    def close(self):
        self.done.set()
        self.join(3)


class Watcher(Service):
    """The tray: a StatusNotifierWatcher. Like GNOME's extension, it reads the item's properties before it answers
    the item's registration. host: whether a host that draws icons is registered."""
    NAME = tray_linux.WATCHER

    def __init__(self, address, host=True):
        self.host, self.items, self.probes = host, [], []
        self.probe = open_dbus_connection(bus=address)  # for the calls this watcher makes to the item
        super().__init__(address)

    def call(self, msg, member, sender):
        if member == "RegisterStatusNotifierItem":
            item = DBusAddress(msg.body[0], bus_name=sender, interface="org.freedesktop.DBus.Properties")
            try:
                got = self.probe.send_and_get_reply(
                    jeepney.new_method_call(item, "GetAll", "s", (tray_linux.ITEM_IF,)), timeout=2)
                self.probes.append(got.body[0])
            except TimeoutError:
                self.probes.append(None)
            self.items.append(f"{sender}{msg.body[0]}")
            return self.reply(msg)
        if member == "Get" and msg.body[1] == "IsStatusNotifierHostRegistered":
            return self.reply(msg, "v", (("b", self.host),))
        super().call(msg, member, sender)

    def register_host(self):
        def send():
            self.host = True
            self.conn.send(jeepney.new_signal(DBusAddress(tray_linux.WATCHER_PATH, interface=tray_linux.WATCHER),
                                              "StatusNotifierHostRegistered"))
        self.later(send)

    def close(self):
        super().close()
        self.probe.close()


class Notifications(Service):
    """A notification server, which reads markup when markup is true. With markup None, GetCapabilities fails.
    click(note) is the user's click on a notification."""
    NAME = tray_linux.NOTIFY_NAME

    def __init__(self, address, markup=True):
        self.notes, self.markup = {}, markup
        super().__init__(address)

    def call(self, msg, member, sender):
        if member == "GetCapabilities" and self.markup is not None:
            return self.reply(msg, "as", (["actions", "body"] + ["body-markup"] * self.markup,))
        if member == "Notify":
            note = len(self.notes) + 1
            self.notes[note] = {"app": msg.body[0], "summary": msg.body[3], "body": msg.body[4],
                                "actions": msg.body[5], "hints": msg.body[6]}
            return self.reply(msg, "u", (note,))
        super().call(msg, member, sender)

    def signal(self, member, signature, body):
        where = DBusAddress(tray_linux.NOTIFY_PATH, interface=tray_linux.NOTIFY_IF)
        self.later(lambda: self.conn.send(jeepney.new_signal(where, member, signature, body)))

    def click(self, note):
        self.signal("ActionInvoked", "us", (note, "default"))


class ScreenSaver(Service):
    """GNOME's screen lock: GetActive says whether the screen is locked."""
    NAME = "org.gnome.ScreenSaver"

    def __init__(self, address, active=False):
        self.active = active
        super().__init__(address)

    def call(self, msg, member, sender):
        if member == "GetActive":
            return self.reply(msg, "b", (self.active,))
        super().call(msg, member, sender)


@unittest.skipIf(MISSING and not REQUIRED, MISSING or "")
class BusCase(unittest.TestCase):
    """A private session bus for each test, with the stand-ins a test asks for."""

    def setUp(self):
        if MISSING:
            self.fail(f"{MISSING}, and SEDJEM_DBUS_REQUIRED=1 is set")
        self.dir = tempfile.TemporaryDirectory()
        config = Path(self.dir.name) / "bus.conf"
        config.write_text(CONFIG.format(dir=self.dir.name), encoding="utf-8")
        self.daemon = subprocess.Popen([DAEMON, f"--config-file={config}", "--nofork", "--print-address"],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.address = self.daemon.stdout.readline().strip()
        self.assertTrue(self.address, "dbus-daemon gave no address")
        self.services, self.trays = [], []
        self.user = open_dbus_connection(bus=self.address)  # what a tray host sends for the user's clicks
        self.events = []
        self.quiet = mock.patch.object(tray_linux, "warn", lambda text: self.events.append(("warn", text)))
        self.quiet.start()

    def tearDown(self):
        for tray in self.trays:
            tray.stop()
        for service in self.services:
            service.close()
        self.user.close()
        self.quiet.stop()
        self.daemon.terminate()
        self.daemon.wait(5)
        self.daemon.stdout.close()
        self.dir.cleanup()

    def watcher(self, host=True):
        w = Watcher(self.address, host)
        self.services.append(w)
        return w

    def notifications(self, markup=True):
        n = Notifications(self.address, markup)
        self.services.append(n)
        return n


class TrayTests(BusCase):
    def tray(self, **callbacks):
        tray = tray_linux.Tray(ICON, bus=self.address)
        self.trays.append(tray)
        on = {name: (lambda *a, name=name: self.events.append((name, *a)))
              for name in ("open", "quit", "click", "change")}
        on.update(callbacks)
        return tray.start(on["open"], on["quit"], on["click"], on["change"])

    def got(self, name):
        return [e[1:] for e in self.events if e[0] == name]

    def call(self, tray, path, iface, member, signature=None, body=()):
        where = DBusAddress(path, bus_name=tray._conn.unique_name, interface=iface)
        reply = self.user.send_and_get_reply(jeepney.new_method_call(where, member, signature, body), timeout=3)
        return reply

    def layout(self, tray):
        body = self.call(tray, tray_linux.MENU_PATH, tray_linux.MENU_IF, "GetLayout", "iias", (0, -1, [])).body
        return [(i, {k: v[1] for k, v in props.items()}) for _sig, (i, props, _) in body[1][2]]

    def labels(self, tray):
        return [p.get("label", p.get("type")) for _i, p in self.layout(tray)]

    def prop(self, tray, name):
        return self.call(tray, tray_linux.ITEM_PATH, "org.freedesktop.DBus.Properties", "Get", "ss",
                         (tray_linux.ITEM_IF, name)).body[0][1]

    def click_menu(self, tray, item):
        self.call(tray, tray_linux.MENU_PATH, tray_linux.MENU_IF, "Event", "isvu", (item, "clicked", ("s", ""), 0))

    def on_bus(self, name):
        return self.user.send_and_get_reply(message_bus.NameHasOwner(name), timeout=3).body[0]

    # ---- whether a tray exists ----------------------------------------------------------------------------------
    def test_no_watcher_is_no_tray_and_a_late_tray_is_picked_up(self):
        tray = self.tray()
        self.assertFalse(tray.present)
        self.assertEqual(self.got("change"), [])
        w = self.watcher()
        self.assertTrue(wait_for(lambda: tray.present))
        self.assertEqual(self.got("change"), [(True,)])
        self.assertEqual(w.items, [f"{tray._conn.unique_name}{tray_linux.ITEM_PATH}"])
        # the watcher read the item while the item waited for the watcher's answer: those calls were not dropped
        self.assertEqual(w.probes[0]["IconName"][1], ICON)

    def test_a_tray_that_answers_with_another_type_is_no_tray(self):
        """And the icon's thread goes on, so a right one is found later."""
        class Odd(Watcher):
            def call(self, msg, member, sender):
                if member == "Get":
                    return self.reply(msg, "i", (7,))
                super().call(msg, member, sender)
        odd = Odd(self.address)
        self.services.append(odd)
        tray = self.tray()
        self.assertTrue(wait_for(lambda: odd.items))
        self.assertFalse(wait_for(lambda: tray.present, 0.5))
        self.assertTrue(tray._thread.is_alive())
        odd.close()
        self.watcher()
        self.assertTrue(wait_for(lambda: tray.present))

    def test_an_activation_token_is_a_text(self):
        self.watcher()
        tray = self.tray()
        give = (tray, tray_linux.ITEM_PATH, tray_linux.ITEM_IF, "ProvideXdgActivationToken")
        self.call(*give, "i", (7,))
        self.assertIsNone(tray.activation_token)
        self.call(*give, "s", ("token-1",))
        self.assertEqual(tray.activation_token, "token-1")

    def test_a_tray_at_start_is_known_when_start_returns(self):
        w = self.watcher()
        tray = self.tray()
        self.assertTrue(tray.present)
        self.assertEqual(self.got("change"), [(True,)])
        self.assertEqual(len(w.items), 1)
        self.assertEqual(w.probes[0]["Menu"][1], tray_linux.MENU_PATH)

    def test_a_watcher_with_no_host_is_no_tray_until_a_host_registers(self):
        w = self.watcher(host=False)
        tray = self.tray()
        self.assertFalse(tray.present)
        self.assertEqual(len(w.items), 1)  # registered already, so a host that comes later shows the icon
        w.register_host()
        self.assertTrue(wait_for(lambda: tray.present))
        self.assertEqual(self.got("change"), [(True,)])
        self.assertEqual(len(w.items), 1)  # not registered twice with the same watcher

    def test_the_tray_goes_away_and_comes_back(self):
        first = self.watcher()
        tray = self.tray()
        self.assertTrue(tray.present)
        first.close()
        self.assertTrue(wait_for(lambda: not tray.present))
        self.assertEqual(self.got("change"), [(True,), (False,)])
        second = self.watcher()
        self.assertTrue(wait_for(lambda: tray.present))
        self.assertEqual(self.got("change"), [(True,), (False,), (True,)])
        self.assertEqual(second.items, [f"{tray._conn.unique_name}{tray_linux.ITEM_PATH}"])

    def test_no_session_bus_is_no_tray(self):
        tray = tray_linux.Tray(ICON, bus=f"unix:path={self.dir.name}/nothing-here")
        tray.start(on_change=lambda value: self.events.append(("change", value)))
        self.assertFalse(tray.present)
        self.assertEqual(self.got("change"), [])
        tray.set_status("Sedjem — 1 transcribing")  # nothing to send to, and no error
        tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
        tray.stop()
        self.assertFalse(tray._thread.is_alive())

    # ---- the icon and its menu ----------------------------------------------------------------------------------
    def test_the_icon_and_the_menu_as_a_host_reads_them(self):
        self.watcher()
        tray = self.tray()
        self.assertEqual(self.labels(tray), ["Open Sedjem", "separator", "Quit"])
        self.assertEqual(self.prop(tray, "IconName"), ICON)
        self.assertEqual(self.prop(tray, "Menu"), tray_linux.MENU_PATH)
        self.assertEqual(self.prop(tray, "ToolTip"), ("", [], "Sedjem", ""))
        xml = self.call(tray, tray_linux.ITEM_PATH, "org.freedesktop.DBus.Introspectable", "Introspect").body[0]
        self.assertIn('<method name="Activate">', xml)  # GNOME calls Activate on a double click only then
        unknown = self.call(tray, tray_linux.ITEM_PATH, "org.example.Nothing", "Nothing")
        self.assertEqual(unknown.header.message_type, MessageType.error)

    def test_open_quit_and_a_click_on_the_icon(self):
        self.watcher()
        tray = self.tray()
        self.call(tray, tray_linux.ITEM_PATH, tray_linux.ITEM_IF, "Activate", "ii", (0, 0))
        self.click_menu(tray, tray_linux.OPEN)
        self.call(tray, tray_linux.MENU_PATH, tray_linux.MENU_IF, "EventGroup", "a(isvu)",
                  ([(tray_linux.OPEN, "clicked", ("s", ""), 0)],))
        self.call(tray, tray_linux.MENU_PATH, tray_linux.MENU_IF, "Event", "isvu",
                  (tray_linux.QUIT, "hovered", ("s", ""), 0))  # not a click
        self.assertTrue(wait_for(lambda: len(self.got("open")) == 3))
        self.assertEqual(self.got("quit"), [])
        self.click_menu(tray, tray_linux.QUIT)
        self.assertTrue(wait_for(lambda: self.got("quit") == [()]))
        self.assertEqual(len(self.got("open")), 3)

    def test_quit_can_stop_the_tray_from_its_own_callback(self):
        self.watcher()
        holder = {}
        tray = self.tray(quit=lambda: holder["tray"].stop())
        holder["tray"] = tray
        name = tray._conn.unique_name
        self.click_menu(tray, tray_linux.QUIT)
        tray._thread.join(3)
        self.assertFalse(tray._thread.is_alive())
        self.assertFalse(self.on_bus(name))

    def test_a_failing_callback_does_not_stop_the_tray(self):
        self.watcher()

        def broken():
            raise RuntimeError("the window is not ready")
        tray = self.tray(open=broken)
        self.click_menu(tray, tray_linux.OPEN)
        self.click_menu(tray, tray_linux.QUIT)
        self.assertTrue(wait_for(lambda: self.got("quit") == [()]))
        self.assertIn(("warn", "a callback failed (RuntimeError: the window is not ready)"), self.events)

    def test_the_status_line_shows_only_while_there_is_text(self):
        self.watcher()
        tray = self.tray()
        signals = open_dbus_connection(bus=self.address)
        self.addCleanup(signals.close)
        rule = MatchRule(type="signal", sender=tray._conn.unique_name)
        signals.send_and_get_reply(message_bus.AddMatch(rule), timeout=3)

        with signals.filter(rule, bufsize=20) as heard:
            tray.set_status("Sedjem — 1 transcribing")
            sent = [signals.recv_until_filtered(heard, timeout=3) for _ in range(2)]
            self.assertEqual([m.header.fields[HeaderFields.member] for m in sent], ["NewToolTip", "LayoutUpdated"])
            self.assertEqual(sent[1].body[1], 0)  # the root's lines changed
        items = self.layout(tray)
        self.assertEqual([p.get("label", p.get("type")) for _i, p in items],
                         ["Sedjem — 1 transcribing", "separator", "Open Sedjem", "separator", "Quit"])
        self.assertIs(items[0][1]["enabled"], False)  # grey: a line to read, not to click
        self.assertEqual(self.prop(tray, "ToolTip")[2:], ("Sedjem — 1 transcribing", ""))

        tray.set_status("Sedjem\n1 transcribing, 29 waiting")
        self.assertEqual(self.labels(tray)[0], "Sedjem · 1 transcribing, 29 waiting")
        self.assertEqual(self.prop(tray, "ToolTip")[2:], ("Sedjem", "1 transcribing, 29 waiting"))

        self.click_menu(tray, tray_linux.STATUS)  # the line does nothing
        tray.set_status("Sedjem")  # the controller's text while nothing runs
        self.assertEqual(self.labels(tray), ["Open Sedjem", "separator", "Quit"])
        self.assertEqual(self.prop(tray, "ToolTip")[2:], ("Sedjem", ""))
        tray.set_status("Sedjem — 3 waiting")
        self.assertEqual(self.labels(tray)[0], "Sedjem — 3 waiting")
        tray.set_status("")
        self.assertEqual(self.labels(tray), ["Open Sedjem", "separator", "Quit"])
        self.assertEqual(self.prop(tray, "ToolTip")[2:], ("Sedjem", ""))
        self.assertEqual(self.got("open") + self.got("quit"), [])

    # ---- notifications ------------------------------------------------------------------------------------------
    def test_a_click_on_a_notification_gives_its_key(self):
        server = self.notifications()
        tray = self.tray()
        tray.notify("Lecture 3", "12 min · 2 speakers", "20261208-101500-ab12")
        tray.notify("Lecture <4>", "Failed: the file could not be read & decoded", "20261208-111500-cd34")
        self.assertTrue(wait_for(lambda: len(server.notes) == 2 and len(tray._notes) == 2))
        first, second = server.notes[1], server.notes[2]
        self.assertEqual((first["app"], first["summary"], first["body"]), ("Sedjem", "Lecture 3", "12 min · 2 speakers"))
        self.assertEqual(first["actions"][0], "default")  # a click on the notification itself
        self.assertEqual(first["hints"]["desktop-entry"][1], "sedjem")
        self.assertEqual(second["summary"], "Lecture <4>")  # the summary is plain text
        self.assertEqual(second["body"], "Failed: the file could not be read &amp; decoded")  # the body is markup

        server.click(2)
        self.assertTrue(wait_for(lambda: self.got("click") == [("20261208-111500-cd34",)]))
        server.click(1)
        self.assertTrue(wait_for(lambda: len(self.got("click")) == 2))
        self.assertEqual(self.got("click")[1], ("20261208-101500-ab12",))
        tray.notify("Sedjem", "No key", None)  # a key of None comes back as None
        self.assertTrue(wait_for(lambda: 3 in server.notes and len(tray._notes) == 3))
        server.click(3)
        self.assertTrue(wait_for(lambda: len(self.got("click")) == 3))
        self.assertEqual(self.got("click")[2], (None,))

    def body_sent(self, server, tray):
        tray.notify("Lecture <4>", "Failed: <b>bad</b> & decoded", "job-4")
        self.assertTrue(wait_for(lambda: 1 in server.notes))
        return server.notes[1]["body"]

    def test_a_server_that_says_it_reads_no_markup_gets_the_text_as_it_is(self):
        server = self.notifications(markup=False)
        self.assertEqual(self.body_sent(server, self.tray()), "Failed: <b>bad</b> & decoded")

    def test_the_body_is_escaped_when_the_capabilities_fail(self):
        server = self.notifications(markup=None)  # GetCapabilities gives an error
        self.assertEqual(self.body_sent(server, self.tray()), "Failed: &lt;b&gt;bad&lt;/b&gt; &amp; decoded")

    def test_the_body_is_escaped_when_the_capabilities_are_unknown(self):
        tray = self.tray()  # no notification server yet: no answer on the capabilities
        server = self.notifications(markup=False)
        self.assertEqual(self.body_sent(server, tray), "Failed: &lt;b&gt;bad&lt;/b&gt; &amp; decoded")

    def test_a_closed_or_forged_notification_gives_nothing(self):
        server = self.notifications()
        tray = self.tray()
        tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
        self.assertTrue(wait_for(lambda: len(tray._notes) == 1))
        forged = jeepney.new_signal(DBusAddress(tray_linux.NOTIFY_PATH, interface=tray_linux.NOTIFY_IF),
                                    "ActionInvoked", "us", (1, "default"))
        self.user.send(forged)  # from a program that is not the notification server
        server.signal("NotificationClosed", "uu", (1, 2))
        self.assertTrue(wait_for(lambda: not tray._notes))
        server.click(1)
        time.sleep(0.3)
        self.assertEqual(self.got("click"), [])

    def test_no_notification_server(self):
        tray = self.tray()
        tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
        self.assertTrue(wait_for(lambda: not tray._pending))
        self.assertTrue(any(e[0] == "warn" and "refused a notification" in e[1] for e in self.events))

    # ---- the end ------------------------------------------------------------------------------------------------
    def test_stop_removes_the_icon_and_ends_the_thread(self):
        self.watcher()
        tray = self.tray()
        name = tray._conn.unique_name
        self.assertTrue(self.on_bus(name))
        tray.stop()
        self.assertFalse(tray._thread.is_alive())
        self.assertFalse(tray.present)
        self.assertFalse(self.on_bus(name))  # the watcher sees the item's owner go, so the icon goes
        tray.stop()
        tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
        tray.set_status("Sedjem — 1 transcribing")
        self.assertEqual(self.got("change"), [(True,)])  # a stop is not a tray that went away

    def test_the_session_bus_going_away(self):
        self.watcher()
        tray = self.tray()
        self.daemon.terminate()
        self.daemon.wait(5)
        self.assertTrue(wait_for(lambda: not tray._thread.is_alive()))
        self.assertEqual(self.got("change"), [(True,), (False,)])


    # ---- questions asked without an icon ------------------------------------------------------------------------
    def test_the_self_test_learns_of_a_tray_without_making_an_icon(self):
        self.assertIs(tray_linux.tray_exists(self.address), False, "no watcher")
        w = self.watcher(host=False)
        self.assertIs(tray_linux.tray_exists(self.address), False, "a watcher, but nothing that draws icons")
        w.host = True
        self.assertIs(tray_linux.tray_exists(self.address), True)
        self.assertEqual(w.items, [], "nothing was registered")

    def test_the_screen_is_locked_only_when_gnome_says_so(self):
        self.assertIs(tray_linux.screen_locked(self.address), False, "no screen saver on the bus: not locked")
        saver = ScreenSaver(self.address)
        self.services.append(saver)
        self.assertIs(tray_linux.screen_locked(self.address), False)
        saver.active = True
        self.assertIs(tray_linux.screen_locked(self.address), True)


class DesktopAppTests(BusCase):
    """The desktop app itself (python -m app.desktop) with its tray on the private bus: started hidden as at
    sign-in, opened from the tray's menu, and asked to quit by a second start, as the Windows installer does. Its
    window is a tab of a browser that only notes the address, and its data folder, application menu and autostart
    folder are temporary ones."""

    def setUp(self):
        super().setUp()
        root = Path(self.dir.name)
        self.home, self.opened = root / "home", root / "opened.txt"
        tools = root / "bin"  # the only folder on PATH: no browser is found there
        tools.mkdir()
        browser = tools / "browser"
        browser.write_text(f'#!/bin/sh\necho "$1" >> "{self.opened}"\n', encoding="utf-8")
        browser.chmod(0o755)
        self.env = {**os.environ, "DBUS_SESSION_BUS_ADDRESS": self.address, "SEDJEM_HOME": str(self.home),
                    "XDG_DATA_HOME": str(root / "data"), "XDG_CONFIG_HOME": str(root / "config"),
                    "SEDJEM_NO_USAGE": "1", "BROWSER": str(browser), "PATH": str(tools),
                    "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
        self.autostart = root / "config" / "autostart" / "sedjem.desktop"
        self.started = []

    def tearDown(self):
        for proc in self.started:
            if proc.poll() is None:
                proc.kill()
            proc.wait(10)
        super().tearDown()

    def app(self, *flags, run=("-m", "app.desktop")):
        proc = subprocess.Popen([sys.executable, *run, *flags], cwd=ROOT, env=self.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.started.append(proc)
        return proc

    def add(self, **fields):
        """A recording that waits to be read, as a Sedjem that was closed leaves it; the store and its id."""
        recording = Path(self.dir.name) / "lecture.wav"
        recording.touch()
        jid = "20260101-000001-abcd"
        store = Store(self.home / "app_data")
        store.create({"id": jid, "title": "Lecture 3", "created": "2026-01-01T00:00:01+00:00", "model": "elevenlabs",
                      "kind": "hosted", "options": {}, "status": "preparing", "stage": "waiting",
                      "source_path": str(recording), **fields})
        return store, jid

    def click_menu(self, watcher, line):
        """The user's click on a line of the icon's menu."""
        item = watcher.items[-1][:-len(tray_linux.ITEM_PATH)]
        where = DBusAddress(tray_linux.MENU_PATH, bus_name=item, interface=tray_linux.MENU_IF)
        self.user.send_and_get_reply(jeepney.new_method_call(where, "Event", "isvu", (
            line, "clicked", ("s", ""), 0)), timeout=30)
        return item

    def api(self, path, body=None):
        storage = self.home / "app_data"
        port = int((storage / "port").read_text(encoding="utf-8"))
        headers = {"X-Sedjem-Token": (storage / "session.key").read_text(encoding="utf-8").strip(), "X-Sedjem": "1"}
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as r:
            return json.load(r)

    def background(self):
        try:
            return self.api("/api/status")["background"]
        except (OSError, ValueError):
            return None

    def test_hidden_at_sign_in_opened_from_the_tray_and_asked_to_quit(self):
        watcher = self.watcher()
        self.notifications()
        primary = self.app("--hidden", "--browser")
        self.assertTrue(wait_for(lambda: (self.background() or {}).get("tray") is True, 60), "the app with its tray")
        self.assertEqual(self.background(), {"tray": True, "start_at_sign_in": False, "quit_question": False})
        self.assertEqual(len(watcher.items), 1, "one icon")
        self.assertFalse(self.opened.exists(), "started hidden: no window")

        # Settings → Desktop: the start-up entry is written, with the flag that started this copy
        self.assertIs(self.api("/api/settings", {"start_at_sign_in": True})["settings"]["start_at_sign_in"], True)
        self.assertIn("--hidden", self.autostart.read_text(encoding="utf-8"))
        self.assertIs(self.background()["start_at_sign_in"], True)

        # a second start at sign-in finds Sedjem running, and opens nothing
        self.assertEqual(self.app("--hidden").wait(60), 0)
        self.assertFalse(self.opened.exists())

        # Open Sedjem in the tray's menu: the window opens, here a tab, on the login page
        item = self.click_menu(watcher, tray_linux.OPEN)
        self.assertTrue(wait_for(self.opened.exists, 30))
        login = self.home / "app_data" / "open-sedjem.html"
        self.assertEqual(self.opened.read_text(encoding="utf-8").split(), [login.as_uri()])

        # --quit: the copy that runs quits, and the icon goes with it
        self.assertEqual(self.app("--quit").wait(90), 0)
        self.assertEqual(primary.wait(30), 0)
        self.assertFalse((self.home / "app_data" / "port").exists())
        self.assertFalse(self.user.send_and_get_reply(message_bus.NameHasOwner(item), timeout=3).body[0])
        self.assertEqual(self.app("--quit").wait(60), 0, "with none running, --quit has nothing to do")

    def test_every_way_out_is_a_proper_exit_while_a_recording_is_read(self):
        """Else the next start takes it for a crash, and after two gives the recording up (app/jobs.py, reading)."""
        watcher, reads = self.watcher(), Path(self.dir.name) / "reads"
        store, jid = self.add()

        def from_the_tray():
            self.click_menu(watcher, tray_linux.QUIT)
            self.assertTrue(wait_for(self.opened.exists, 30), "the window opens, and its page asks first")
            self.assertIs(self.api("/api/jobs")["quit_question"], True)
            self.assertIs(self.api("/api/quit/question", {})["ask"], True)
            self.api("/api/quit", {})  # the answer, as Settings → Quit

        ways = {"the tray's Quit": (from_the_tray, 0),
                "--quit": (lambda: self.assertEqual(self.app("--quit").wait(90), 0), 0),
                "a shutdown": (lambda: primary.send_signal(signal.SIGTERM), -signal.SIGTERM),
                "a logout": (lambda: primary.send_signal(signal.SIGHUP), -signal.SIGHUP)}
        for way, (leave, code) in ways.items():
            with self.subTest(way):
                watcher.items.clear()
                primary = self.app(str(reads), "--hidden", "--browser", run=("-c", READING))
                self.assertTrue(wait_for(lambda: reads.exists() and (self.background() or {}).get("tray"), 60))
                self.assertEqual(store.get(jid)["prepare_tries"], 1)
                leave()
                self.assertEqual(primary.wait(30), code)
                job = store.get(jid)
                self.assertEqual((job["status"], job["prepare_tries"]), ("preparing", None))
                reads.unlink()

    def test_closing_the_window_without_a_tray_is_a_proper_exit(self):
        """And with a tray, the recording goes on. The window is a browser in app mode, as in the packaged build."""
        reads, close = (Path(self.dir.name) / n for n in ("reads", "close"))
        browser = Path(self.env["PATH"]) / "google-chrome"  # ends when its window closes
        browser.write_text(f'#!/bin/sh\nwhile [ ! -e "{close}" ]; do /bin/sleep 0.1; done\n', encoding="utf-8")
        browser.chmod(0o755)
        store, jid = self.add()
        app = self.app(str(reads), "--browser", run=("-c", READING))
        self.assertTrue(wait_for(lambda: reads.exists() and self.background(), 60))
        self.assertIs(self.background()["tray"], False)
        close.touch()
        self.assertEqual(app.wait(30), 0)
        self.assertIsNone(store.get(jid)["prepare_tries"])

        self.watcher()
        self.notifications()
        for f in (reads, close):
            f.unlink()
        app = self.app(str(reads), "--browser", run=("-c", READING))
        self.assertTrue(wait_for(lambda: reads.exists() and (self.background() or {}).get("tray"), 60))
        close.touch()
        settings = lambda: self.api("/api/status")["settings"]  # noqa: E731
        self.assertTrue(wait_for(lambda: settings()["tray_notice_shown"], 30), "the window was hidden")
        self.assertEqual((app.poll(), store.get(jid)["prepare_tries"]), (None, 1), "it is still read")
        self.assertEqual(self.app("--quit").wait(90), 0)
        self.assertEqual((app.wait(30), store.get(jid)["prepare_tries"]), (0, None))

    def test_a_hidden_start_tells_of_a_recording_that_was_given_up(self):
        """Sedjem closed twice on it: this start doesn't read it again, and with no window only a notification says so."""
        self.watcher()
        server = self.notifications()
        store, jid = self.add(prepare_tries=2)
        app = self.app("--hidden", "--browser")
        self.assertTrue(wait_for(lambda: server.notes, 60))
        self.assertEqual((server.notes[1]["summary"], server.notes[1]["body"]),
                         ("Lecture 3", "Failed: Sedjem closed twice while it read this file, so it stopped trying. "
                                       "You can try again, or delete it."))
        self.assertEqual(store.get(jid)["status"], "failed")
        self.assertFalse(self.opened.exists(), "no window")
        time.sleep(0.3)  # (the app hears the notification's number a moment after the server gave it)
        server.click(1)
        self.assertTrue(wait_for(self.opened.exists, 30))
        login = (self.home / "app_data" / "open-sedjem.html").read_text(encoding="utf-8")
        self.assertIn(f'name="job" value="{jid}"', login, "its click opens that recording's page")
        self.assertEqual(self.app("--quit").wait(90), 0)
        self.assertEqual(app.wait(30), 0)

        self.opened.unlink()  # told once: the next start has nothing to tell
        app = self.app("--hidden", "--browser")
        self.assertTrue(wait_for(lambda: (self.background() or {}).get("tray") is True, 60))
        self.assertEqual(len(server.notes), 1)
        self.assertEqual(self.app("--quit").wait(90), 0)
        self.assertEqual(app.wait(30), 0)


class WithoutJeepneyTests(unittest.TestCase):
    def test_no_bus_or_no_jeepney_is_no_answer(self):
        gone = "unix:path=/nonexistent/sedjem-test-bus"
        self.assertIs(tray_linux.tray_exists(gone), False)
        self.assertIs(tray_linux.screen_locked(gone), False)
        with mock.patch.dict(sys.modules, {"jeepney": None, "jeepney.io": None, "jeepney.io.blocking": None}):
            self.assertIsNone(tray_linux.answer(lambda j: None))
            self.assertIs(tray_linux.tray_exists(), False)
            self.assertIs(tray_linux.screen_locked(), False)

    def test_no_jeepney_is_no_tray(self):
        hidden = {"jeepney": None, "jeepney.io": None, "jeepney.io.blocking": None}
        with mock.patch.dict(sys.modules, hidden), mock.patch.object(tray_linux, "warn") as warned:
            changes = []
            tray = tray_linux.Tray(ICON).start(on_change=changes.append)
            tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
            tray.set_status("Sedjem — 1 transcribing")
            tray.stop()
        self.assertFalse(tray.present)
        self.assertEqual(changes, [])
        self.assertIn("jeepney", warned.call_args[0][0])


class TextTests(unittest.TestCase):
    def test_tooltip_status_line_and_labels(self):
        self.assertEqual(tray_linux.tooltip(""), ("Sedjem", ""))
        self.assertEqual(tray_linux.tooltip("Sedjem — 1 transcribing"), ("Sedjem — 1 transcribing", ""))
        self.assertEqual(tray_linux.tooltip("Sedjem\n1 transcribing, 29 waiting"), ("Sedjem", "1 transcribing, 29 waiting"))
        self.assertEqual(tray_linux.status_line(""), "")
        self.assertEqual(tray_linux.status_line("Sedjem"), "")
        self.assertEqual(tray_linux.status_line("Sedjem\n1 transcribing, 29 waiting\n"),
                         "Sedjem · 1 transcribing, 29 waiting")
        self.assertEqual(tray_linux.menu_label("a_b"), "a__b")


if __name__ == "__main__":
    unittest.main()
