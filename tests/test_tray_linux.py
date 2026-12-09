"""Tests for the tray icon and the notifications on Linux (app/tray_linux.py), on a private dbus-daemon with
stand-ins for the desktop: a StatusNotifierWatcher (the tray), a notification server, and a connection that sends
what a tray host sends for the user's clicks. No display is needed, and nothing reaches the real session bus.

They skip without dbus-daemon or jeepney, unless SEDJEM_DBUS_REQUIRED=1 is set (as CI does on Linux).
Run: .venv/bin/python -m unittest tests.test_tray_linux -v
Needs: dbus-daemon (the dbus package) and jeepney (requirements-desktop.txt, Linux only)
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import tray_linux  # noqa: E402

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


@unittest.skipIf(MISSING and not REQUIRED, MISSING or "")
class TrayTests(unittest.TestCase):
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


class WithoutJeepneyTests(unittest.TestCase):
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
