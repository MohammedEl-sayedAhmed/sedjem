"""The tray icon and the notifications on Linux, over the session bus (D-Bus) with jeepney.

The icon is a StatusNotifierItem with a com.canonical.dbusmenu menu: KDE Plasma draws it, and so does GNOME with
the AppIndicator extension. The notifications use org.freedesktop.Notifications, with a "default" action, so that a
click on one comes back here. Everything runs on one daemon thread with one connection; no GTK, Qt or X11 is needed.

A tray exists when a StatusNotifierWatcher owns its name and says that a host (the part that draws the icons) is
registered. GNOME without the extension has no watcher. The backend follows the watcher's name and the host's
signals, so it reports a tray that comes or goes, and registers the icon again with a tray that appears later.

jeepney is imported only when the backend starts, so this module imports anywhere, Windows included.

The interface, the same as app/tray_windows.py:
  start(on_open, on_quit, on_click, on_change)  on_open(): a click on the icon or "Open Sedjem"; on_quit(): "Quit";
                                                on_click(key): a click on a notification; on_change(present)
  present                                       whether a tray exists now
  set_status(text)                              the tooltip, and the grey status line at the top of the menu
  notify(summary, body, key)                    show a notification; a click on it gives key to on_click
  stop()                                        remove the icon and end the thread
The callbacks run on the backend's thread: they should return quickly.
"""
import html
import sys
import threading
import time

WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH, MENU_PATH = "/StatusNotifierItem", "/MenuBar"
ITEM_IF, MENU_IF = "org.kde.StatusNotifierItem", "com.canonical.dbusmenu"
PROPS_IF, INTROSPECT_IF = "org.freedesktop.DBus.Properties", "org.freedesktop.DBus.Introspectable"
NOTIFY_NAME = NOTIFY_IF = "org.freedesktop.Notifications"
NOTIFY_PATH = "/org/freedesktop/Notifications"

# The menu's lines, by id (0 is the root). The status line and its separator show only while the status has text.
OPEN, OPEN_SEP, QUIT, STATUS, STATUS_SEP = 1, 2, 3, 4, 5
OPEN_LABEL, QUIT_LABEL = "Open Sedjem", "Quit"
NOTES_KEPT = 50  # notifications whose click is still remembered; the oldest is forgotten first
UNKNOWN = object()  # not a key: a notification's key may be None

# GNOME's extension calls Activate on a double click only when the introspection data lists it
ITEM_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="WindowId" type="i" access="read"/><property name="IconName" type="s" access="read"/>
<property name="IconThemePath" type="s" access="read"/><property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<method name="ProvideXdgActivationToken"><arg type="s" direction="in"/></method>
<signal name="NewToolTip"/><signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""
MENU_XML = """<node><interface name="com.canonical.dbusmenu">
<property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
<property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
<arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
</method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
<arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
<arg type="ai" direction="out"/></method>
<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface></node>"""


def warn(text):
    print(f"tray: {text}", file=sys.stderr, flush=True)


def tooltip(text, title="Sedjem"):
    """The tooltip as (title, description): the first line of text and the rest. With no text, the app's name."""
    first, _, rest = (text or "").strip().partition("\n")
    return (first.strip() or title, rest.strip())


def status_line(text, title="Sedjem"):
    """The menu's grey status line: the tooltip's text on one line. Empty means no status line: no text, or only the
    app's name (the controller's text while nothing runs)."""
    line = " · ".join(part.strip() for part in (text or "").strip().splitlines() if part.strip())
    return "" if line == title else line


def menu_label(text):
    """A label for dbusmenu, where "_" marks the access key: a "_" in the text is doubled to show as itself."""
    return text.replace("_", "__")


def answer(call, bus="SESSION", timeout=2.0):
    """One question to the bus, on a connection of its own: the body of the reply to call(jeepney), or None when
    there is no answer (no jeepney, no session bus, nothing that owns the name, an error)."""
    try:
        import jeepney
        from jeepney.io.blocking import open_dbus_connection
        conn = open_dbus_connection(bus=bus)
        try:
            reply = conn.send_and_get_reply(call(jeepney), timeout=timeout)
        finally:
            conn.close()
        return reply.body if reply.header.message_type == jeepney.MessageType.method_return else None
    except Exception:  # noqa: BLE001 — whatever the reason, there is no answer
        return None


def tray_exists(bus="SESSION"):
    """Whether a tray exists now, asked without making an icon (the self-test, app/selftest.py): a
    StatusNotifierWatcher owns its name and says that a host is registered."""
    owned = answer(lambda j: j.message_bus.NameHasOwner(WATCHER), bus)
    if not owned or owned[0] is not True:
        return False
    host = answer(lambda j: j.new_method_call(j.DBusAddress(WATCHER_PATH, bus_name=WATCHER, interface=PROPS_IF),
                                              "Get", "ss", (WATCHER, "IsStatusNotifierHostRegistered")), bus)
    return bool(host and host[0][1] is True)


def screen_locked(bus="SESSION"):
    """Whether the screen is locked now, as GNOME says (org.gnome.ScreenSaver, GetActive). GNOME takes the tray away
    while the screen is locked, so a tray that is gone then is no reason to open the window (app/background.py).
    False when nothing answers, as on another desktop: the screen then counts as not locked."""
    saver = "org.gnome.ScreenSaver"
    active = answer(lambda j: j.new_method_call(j.DBusAddress("/org/gnome/ScreenSaver", bus_name=saver,
                                                              interface=saver), "GetActive"), bus)
    return bool(active and active[0] is True)


class Tray:
    """The tray icon, its menu and the notifications. icon: the absolute path of a PNG, which is given to the host
    in IconName. bus: "SESSION", or a bus address (the tests use a private bus)."""

    def __init__(self, icon, title="Sedjem", bus="SESSION", app_name="Sedjem", desktop_entry="sedjem"):
        self.icon, self.title, self.bus = str(icon), title, bus
        self.app_name, self.desktop_entry = app_name, desktop_entry
        self.present = False
        self.activation_token = None  # the last XDG activation token a host gave, for the window opened next
        self._status = ""
        self._revision = 1  # the menu layout's revision, raised at each change
        # Escape the body unless the notification server has said that it reads no markup: a title can come from
        # outside (a YouTube video's), and a server that reads markup would show markup from it
        self._markup = True
        self._conn = None
        self._registered = False
        self._recheck = False
        self._pending = {}  # serial of a Notify call -> its key
        self._notes = {}  # notification id -> (key, the server's unique name)
        self._lock = threading.Lock()  # the state above
        self._send_lock = threading.Lock()  # jeepney's connection has no lock of its own for sending
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self._jeepney = None
        self._on_open = self._on_quit = self._on_click = self._on_change = None

    # ---- the interface ------------------------------------------------------------------------------------------
    def start(self, on_open=None, on_quit=None, on_click=None, on_change=None, wait=5.0):
        """Start the thread, and wait up to `wait` seconds for the first answer on whether a tray exists. on_change
        is called each time `present` changes, the first time included."""
        nothing = lambda *args: None  # noqa: E731
        self._on_open, self._on_quit = on_open or nothing, on_quit or nothing
        self._on_click, self._on_change = on_click or nothing, on_change or nothing
        self._thread = threading.Thread(target=self._run, name="sedjem-tray", daemon=True)
        self._thread.start()
        self._ready.wait(wait)
        return self

    def set_status(self, text):
        """The tooltip's text (a second line is the description) and the menu's status line. "" removes the line."""
        text = text or ""
        with self._lock:
            if text == self._status:
                return
            menu_changed = status_line(text, self.title) != status_line(self._status, self.title)
            self._status = text
            if menu_changed:
                self._revision += 1
            revision = self._revision
        j = self._jeepney
        if j is None:
            return
        self._send(j.new_signal(j.DBusAddress(ITEM_PATH, interface=ITEM_IF), "NewToolTip"))
        if menu_changed:
            self._send(j.new_signal(j.DBusAddress(MENU_PATH, interface=MENU_IF), "LayoutUpdated", "ui",
                                    (revision, 0)))

    def notify(self, summary, body, key):
        """Show a notification. summary and body are plain text. A click on it calls on_click(key), with key as it
        was given (None too). It does not wait for the server."""
        j, conn = self._jeepney, self._conn
        if j is None or conn is None:
            return
        body = body or ""
        if self._markup:
            body = html.escape(body, quote=False)
        hints = {"desktop-entry": ("s", self.desktop_entry)}
        msg = j.new_method_call(j.DBusAddress(NOTIFY_PATH, bus_name=NOTIFY_NAME, interface=NOTIFY_IF), "Notify",
                                "susssasa{sv}i",
                                (self.app_name, 0, "", summary or "", body, ["default", "Open"], hints, -1))
        with self._send_lock:
            serial = next(conn.outgoing_serial)
            with self._lock:
                self._pending[serial] = key
            try:
                conn.send(msg, serial=serial)
            except OSError as e:
                with self._lock:
                    self._pending.pop(serial, None)
                warn(f"no notification ({type(e).__name__}: {e})")

    def stop(self, wait=3.0):
        """Remove the icon and end the thread. Safe to call more than once, and from a callback."""
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(wait)

    # ---- the thread ---------------------------------------------------------------------------------------------
    def _run(self):
        try:
            self._setup()
        except Exception as e:  # no jeepney, no session bus, or a bus that doesn't answer: no tray
            warn(f"no tray ({type(e).__name__}: {e})")
            self._close()
            self._ready.set()
            return
        self._ready.set()
        while not self._stop.is_set():
            if self._recheck:
                self._recheck = False
                self._check()
            try:
                msg = self._conn.receive(timeout=0.25)
            except TimeoutError:
                continue
            except (OSError, ValueError) as e:  # the bus closed the connection
                if not self._stop.is_set():
                    warn(f"the session bus went away ({type(e).__name__}: {e})")
                    self._set_present(False)
                break
            self._handle(msg)
        self._close()

    def _setup(self):
        import jeepney
        from jeepney.io.blocking import open_dbus_connection
        self._conn = open_dbus_connection(bus=self.bus)
        j = jeepney
        owner = j.MatchRule(type="signal", sender="org.freedesktop.DBus", interface="org.freedesktop.DBus",
                            member="NameOwnerChanged", path="/org/freedesktop/DBus")
        owner.add_arg_condition(0, WATCHER)
        for rule in (owner, j.MatchRule(type="signal", interface=WATCHER),
                     j.MatchRule(type="signal", interface=NOTIFY_IF, path=NOTIFY_PATH)):
            self._call(j.message_bus.AddMatch(rule))
        try:
            caps = self._call(j.new_method_call(
                j.DBusAddress(NOTIFY_PATH, bus_name=NOTIFY_NAME, interface=NOTIFY_IF), "GetCapabilities"), 1.0)
            if caps.header.message_type == j.MessageType.method_return:  # an error or no answer keeps escaping on
                self._markup = "body-markup" in caps.body[0]
        except TimeoutError:
            pass
        self._jeepney = j  # from here on, other threads may send
        self._check()

    def _close(self):
        with self._send_lock:
            conn, self._conn, self._jeepney = self._conn, None, None
            if conn is not None:
                try:
                    conn.close()  # the bus tells the watcher that the item is gone, and the icon goes away
                except OSError:
                    pass
        self.present = False

    def _send(self, msg, serial=None):
        with self._send_lock:
            if self._conn is None:
                return
            try:
                self._conn.send(msg, serial=serial)
            except OSError as e:
                warn(f"could not send ({type(e).__name__}: {e})")

    def _call(self, msg, timeout=3.0):
        """Send a method call and return its reply. Everything else that arrives meanwhile is handled, not dropped:
        GNOME reads the item's properties and menu before it answers RegisterStatusNotifierItem, and jeepney's own
        send_and_get_reply would throw those calls away, so the icon would never be drawn. Only this thread calls
        it, and _handle never calls it, so calls do not nest."""
        j = sys.modules["jeepney"]
        with self._send_lock:
            serial = next(self._conn.outgoing_serial)
            self._conn.send(msg, serial=serial)
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError
            got = self._conn.receive(timeout=left)
            if got.header.fields.get(j.HeaderFields.reply_serial) == serial:
                return got
            self._handle(got)

    def _set_present(self, value):
        if value == self.present:
            return
        self.present = value
        self._callback(self._on_change, value)

    def _check(self):
        """Whether a tray exists now, and register the icon with the watcher when it has not been yet."""
        j = self._jeepney
        bus_props = j.DBusAddress(WATCHER_PATH, bus_name=WATCHER, interface=PROPS_IF)
        try:
            if not self._call(j.message_bus.NameHasOwner(WATCHER)).body[0]:
                self._registered = False
                return self._set_present(False)
            if not self._registered:
                reply = self._call(j.new_method_call(j.DBusAddress(WATCHER_PATH, bus_name=WATCHER, interface=WATCHER),
                                                     "RegisterStatusNotifierItem", "s", (ITEM_PATH,)))
                self._registered = reply.header.message_type == j.MessageType.method_return
            host = self._call(j.new_method_call(bus_props, "Get", "ss", (WATCHER, "IsStatusNotifierHostRegistered")))
            hosted = host.header.message_type == j.MessageType.method_return and bool(host.body[0][1])
            self._set_present(self._registered and hosted)
        except Exception as e:  # no answer, or one of another shape: no tray, and this thread goes on
            warn(f"the tray did not answer ({type(e).__name__})")
            self._registered = False
            self._set_present(False)

    def _callback(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:  # a failing callback never stops the tray
            warn(f"a callback failed ({type(e).__name__}: {e})")

    # ---- what arrives ---------------------------------------------------------------------------------------------
    def _handle(self, msg):
        try:
            self._dispatch(msg)
        except Exception as e:  # a malformed message never stops the tray
            warn(f"a message was not handled ({type(e).__name__}: {e})")

    def _dispatch(self, msg):
        j = sys.modules["jeepney"]
        kind, fields = msg.header.message_type, msg.header.fields
        if kind in (j.MessageType.method_return, j.MessageType.error):
            return self._notify_reply(msg, kind == j.MessageType.method_return)
        member, sender = fields.get(j.HeaderFields.member), fields.get(j.HeaderFields.sender)
        if kind == j.MessageType.signal:
            return self._signal(fields.get(j.HeaderFields.interface), member, sender, msg.body)
        path, iface = fields.get(j.HeaderFields.path), fields.get(j.HeaderFields.interface)
        if iface == INTROSPECT_IF and member == "Introspect":
            xml = ITEM_XML if path == ITEM_PATH else MENU_XML if path == MENU_PATH else "<node/>"
            return self._reply(msg, "s", (xml,))
        if iface == PROPS_IF and path in (ITEM_PATH, MENU_PATH):
            props = self._item_props() if path == ITEM_PATH else self._menu_props()
            if member == "GetAll":
                return self._reply(msg, "a{sv}", (props,))
            if member == "Get" and msg.body[1] in props:
                return self._reply(msg, "v", (props[msg.body[1]],))
            return self._error(msg, "org.freedesktop.DBus.Error.UnknownProperty")
        if path == ITEM_PATH and iface in (ITEM_IF, None):
            if member == "ProvideXdgActivationToken":
                self._token(msg.body[0])
            self._reply(msg)
            if member == "Activate":  # KDE: a click; GNOME: a double click
                self._callback(self._on_open)
            return
        if path == MENU_PATH and iface in (MENU_IF, None):
            return self._menu_call(msg, member)
        self._error(msg, "org.freedesktop.DBus.Error.UnknownMethod")

    def _menu_call(self, msg, member):
        items = self._menu_items()
        if member == "GetLayout":
            with self._lock:
                revision = self._revision
            children = [("(ia{sv}av)", (i, props, [])) for i, props in items]
            return self._reply(msg, "u(ia{sv}av)", (revision, (0, {"children-display": ("s", "submenu")}, children)))
        if member == "GetGroupProperties":
            wanted = set(msg.body[0])
            return self._reply(msg, "a(ia{sv})", ([(i, p) for i, p in items if not wanted or i in wanted],))
        if member == "GetProperty":
            value = dict(items).get(msg.body[0], {}).get(msg.body[1])
            if value is None:
                return self._error(msg, "org.freedesktop.DBus.Error.InvalidArgs")
            return self._reply(msg, "v", (value,))
        if member == "AboutToShow":
            return self._reply(msg, "b", (False,))
        if member == "AboutToShowGroup":
            return self._reply(msg, "aiai", ([], []))
        if member == "Event":
            self._reply(msg)
            return self._menu_event(msg.body[0], msg.body[1])
        if member == "EventGroup":
            self._reply(msg, "ai", ([],))
            for item, event, _data, _time in msg.body[0]:
                self._menu_event(item, event)
            return
        self._error(msg, "org.freedesktop.DBus.Error.UnknownMethod")

    def _menu_event(self, item, event):
        if event != "clicked":
            return
        if item == OPEN:
            self._callback(self._on_open)
        elif item == QUIT:
            self._callback(self._on_quit)

    def _signal(self, iface, member, sender, body):
        if member == "NameOwnerChanged" and body and body[0] == WATCHER:
            self._registered = False  # gone, or a new watcher that has not heard of the icon
            self._recheck = True
        elif iface == WATCHER and member in ("StatusNotifierHostRegistered", "StatusNotifierHostUnregistered"):
            self._recheck = True
        elif iface == NOTIFY_IF and member == "ActionInvoked":
            note, action = body
            with self._lock:
                key, server = self._notes.get(note, (UNKNOWN, None))
            if action == "default" and key is not UNKNOWN and sender == server:  # only the server that showed it
                self._callback(self._on_click, key)
        elif iface == NOTIFY_IF and member == "NotificationClosed":
            with self._lock:
                note = self._notes.get(body[0])
                if note is not None and note[1] == sender:
                    del self._notes[body[0]]
        elif iface == NOTIFY_IF and member == "ActivationToken":
            self._token(body[1])

    def _token(self, token):
        if isinstance(token, str):  # any program on the bus can send one, of any type
            self.activation_token = token

    def _notify_reply(self, msg, ok):
        j = sys.modules["jeepney"]
        fields = msg.header.fields
        with self._lock:
            key = self._pending.pop(fields.get(j.HeaderFields.reply_serial), UNKNOWN)
            if key is UNKNOWN:
                return
            if ok:
                self._notes[msg.body[0]] = (key, fields.get(j.HeaderFields.sender))
                while len(self._notes) > NOTES_KEPT:
                    del self._notes[next(iter(self._notes))]
        if not ok:
            warn(f"the notification server refused a notification ({fields.get(j.HeaderFields.error_name)})")

    def _reply(self, msg, signature=None, body=()):
        self._send(sys.modules["jeepney"].new_method_return(msg, signature, body))

    def _error(self, msg, name):
        self._send(sys.modules["jeepney"].new_error(msg, name))

    # ---- what the host reads ----------------------------------------------------------------------------------------
    def _item_props(self):
        with self._lock:
            title, text = tooltip(self._status, self.title)
        return {"Category": ("s", "ApplicationStatus"), "Id": ("s", "sedjem"), "Title": ("s", self.title),
                "Status": ("s", "Active"), "WindowId": ("i", 0), "IconName": ("s", self.icon),
                "IconThemePath": ("s", ""), "ItemIsMenu": ("b", False), "Menu": ("o", MENU_PATH),
                "ToolTip": ("(sa(iiay)ss)", ("", [], title, text))}

    def _menu_props(self):
        return {"Version": ("u", 3), "TextDirection": ("s", "ltr"), "Status": ("s", "normal"),
                "IconThemePath": ("as", [])}

    def _menu_items(self):
        """The menu's lines in order, as (id, properties)."""
        with self._lock:
            status = status_line(self._status, self.title)
        items = []
        if status:
            items += [(STATUS, {"label": ("s", menu_label(status)), "enabled": ("b", False)}),
                      (STATUS_SEP, {"type": ("s", "separator")})]
        return items + [(OPEN, {"label": ("s", OPEN_LABEL)}), (OPEN_SEP, {"type": ("s", "separator")}),
                        (QUIT, {"label": ("s", QUIT_LABEL)})]
