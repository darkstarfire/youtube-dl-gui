"""yt-dlg module for the Linux sessions with Wayland.

It's only needed with old libraries, like the ones of the Linux executable:

    * wxPython 4.2 does not start without an X server, even if it's not used.
    * GTK 3.22 does not draw the title bar and the borders if the compositor can do
      it (KDE Plasma, labwc...), but it does not ask for them. The compositors only
      add them to the windows that ask for it. GTK 3.24 does it.

"""
from __future__ import annotations

import contextlib
import ctypes
import os
from typing import Any

import wx

GDK_LIBRARY = "libgdk-3.so.0"
GOBJECT_LIBRARY = "libgobject-2.0.so.0"
GTK_LIBRARY = "libgtk-3.so.0"
WAYLAND_LIBRARY = "libwayland-client.so.0"

GTK_WINDOW_TOPLEVEL = 0

# Requests and values of the protocols
WL_DISPLAY_GET_REGISTRY = 1
WL_REGISTRY_BIND = 0
MANAGER_CREATE = 0
DECORATION_REQUEST_MODE = 1
DECORATION_MODE_SERVER = 2

MANAGER_NAME = b"org_kde_kwin_server_decoration_manager"
DECORATION_NAME = b"org_kde_kwin_server_decoration"


class WlMessage(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("signature", ctypes.c_char_p),
        ("types", ctypes.POINTER(ctypes.c_void_p)),
    ]


class WlInterface(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("version", ctypes.c_int),
        ("method_count", ctypes.c_int),
        ("methods", ctypes.POINTER(WlMessage)),
        ("event_count", ctypes.c_int),
        ("events", ctypes.POINTER(WlMessage)),
    ]


GlobalCallback = ctypes.CFUNCTYPE(
    None,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_char_p,
    ctypes.c_uint32,
)
GlobalRemoveCallback = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32
)
EmissionHook = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p
)


class RegistryListener(ctypes.Structure):
    _fields_ = [("add", GlobalCallback), ("remove", GlobalRemoveCallback)]


# The libraries use these objects until yt-dlg is closed
_references: list[Any] = []


def _declare(library: ctypes.CDLL, name: str, result: Any, *arguments: Any) -> Any:
    """Return a function of the library with its types."""
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def is_available() -> bool:
    """Return True if GTK can use a Wayland compositor."""
    backends = os.environ.get("GDK_BACKEND", "*").split(",")

    if "wayland" not in backends and "*" not in backends:
        return False

    with contextlib.suppress(OSError, AttributeError):
        library = ctypes.CDLL(WAYLAND_LIBRARY)
        connect = _declare(
            library, "wl_display_connect", ctypes.c_void_p, ctypes.c_char_p
        )
        disconnect = _declare(library, "wl_display_disconnect", None, ctypes.c_void_p)
        display = connect(None)

        if display:
            disconnect(display)
            return True

    return False


def fix_decorations() -> None:
    """Ask for the title bar and the borders of the windows, if GTK does not do it.

    Call it after the start of GTK and before showing the windows.

    """
    if "gtk3" not in wx.PlatformInfo:
        return

    # The window can be used without them
    with contextlib.suppress(OSError, AttributeError, ValueError):
        gdk = ctypes.CDLL(GDK_LIBRARY)

        if hasattr(gdk, "gdk_wayland_window_announce_ssd"):
            return

        display = _get_wayland_display(gdk)

        if display:
            manager = DecorationManager(ctypes.CDLL(WAYLAND_LIBRARY), display)

            if manager.proxy:
                _watch_windows(gdk, manager)


def _get_wayland_display(gdk: ctypes.CDLL) -> int | None:
    """Return the wl_display if the compositor should decorate the windows."""
    gobject = ctypes.CDLL(GOBJECT_LIBRARY)
    is_a = _declare(
        gobject,
        "g_type_check_instance_is_a",
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_size_t,
    )
    get_type = _declare(gdk, "gdk_wayland_display_get_type", ctypes.c_size_t)
    prefers_ssd = _declare(
        gdk, "gdk_wayland_display_prefers_ssd", ctypes.c_int, ctypes.c_void_p
    )
    get_wl_display = _declare(
        gdk, "gdk_wayland_display_get_wl_display", ctypes.c_void_p, ctypes.c_void_p
    )
    display = _declare(gdk, "gdk_display_get_default", ctypes.c_void_p)()

    # Without it (e.g. GNOME) GTK draws the title bar and the borders
    if display and is_a(display, get_type()) and prefers_ssd(display):
        return get_wl_display(display)

    return None


class DecorationManager:
    """Client of the protocol that GTK 3 uses for the decorations.

    Args:
        library (ctypes.CDLL): The Wayland library.

        display (int): Address of the wl_display of GTK.

    """

    def __init__(self, library: ctypes.CDLL, display: int):
        self._set_interfaces(library)
        # Both functions have a variable number of arguments
        self._create = library.wl_proxy_marshal_constructor
        self._create.restype = ctypes.c_void_p
        self._bind = library.wl_proxy_marshal_constructor_versioned
        self._bind.restype = ctypes.c_void_p
        self._marshal = library.wl_proxy_marshal
        self._marshal.restype = None
        self.proxy = self._get_manager(library, display)

    def _set_interfaces(self, library: ctypes.CDLL) -> None:
        surface = WlInterface.in_dll(library, "wl_surface_interface")
        # Integers do not have an interface
        no_types = (ctypes.c_void_p * 1)(None)

        methods = (WlMessage * 2)(
            WlMessage(b"release", b"", no_types),
            WlMessage(b"request_mode", b"u", no_types),
        )
        events = (WlMessage * 1)(WlMessage(b"mode", b"u", no_types))
        self._decoration = WlInterface(DECORATION_NAME, 1, 2, methods, 1, events)

        types = (ctypes.c_void_p * 2)(
            ctypes.addressof(self._decoration), ctypes.addressof(surface)
        )
        methods = (WlMessage * 1)(WlMessage(b"create", b"no", types))
        events = (WlMessage * 1)(WlMessage(b"default_mode", b"u", no_types))
        self._manager = WlInterface(MANAGER_NAME, 1, 1, methods, 1, events)

    def _get_manager(self, library: ctypes.CDLL, display: int) -> int | None:
        pointer = ctypes.c_void_p
        create_queue = _declare(library, "wl_display_create_queue", pointer, pointer)
        destroy_queue = _declare(library, "wl_event_queue_destroy", None, pointer)
        set_queue = _declare(library, "wl_proxy_set_queue", None, pointer, pointer)
        add_listener = _declare(
            library, "wl_proxy_add_listener", ctypes.c_int, pointer, pointer, pointer
        )
        roundtrip = _declare(
            library, "wl_display_roundtrip_queue", ctypes.c_int, pointer, pointer
        )
        destroy = _declare(library, "wl_proxy_destroy", None, pointer)
        names: list[int] = []

        def add(_data, _registry, name, interface, _version):
            if interface == MANAGER_NAME:
                names.append(name)

        listener = RegistryListener(
            GlobalCallback(add), GlobalRemoveCallback(lambda *_args: None)
        )
        registry_interface = WlInterface.in_dll(library, "wl_registry_interface")
        registry = self._create(
            pointer(display),
            ctypes.c_uint32(WL_DISPLAY_GET_REGISTRY),
            ctypes.byref(registry_interface),
            pointer(None),
        )

        if not registry:
            return None

        # The events of GTK have to wait for its own loop
        queue = create_queue(display)
        set_queue(registry, queue)
        add_listener(registry, ctypes.addressof(listener), None)
        roundtrip(display, queue)
        manager = None

        if names:
            manager = self._bind(
                pointer(registry),
                ctypes.c_uint32(WL_REGISTRY_BIND),
                ctypes.byref(self._manager),
                ctypes.c_uint32(1),
                ctypes.c_uint32(names[0]),
                ctypes.c_char_p(MANAGER_NAME),
                ctypes.c_uint32(1),
                pointer(None),
            )
            # Its events are not needed, the main queue discards them
            set_queue(manager, None)

        destroy(registry)
        destroy_queue(queue)
        return manager

    def decorate(self, surface: int) -> None:
        """Ask for the title bar and the borders of a window."""
        decoration = self._create(
            ctypes.c_void_p(self.proxy),
            ctypes.c_uint32(MANAGER_CREATE),
            ctypes.byref(self._decoration),
            ctypes.c_void_p(None),
            ctypes.c_void_p(surface),
        )

        if decoration:
            self._marshal(
                ctypes.c_void_p(decoration),
                ctypes.c_uint32(DECORATION_REQUEST_MODE),
                ctypes.c_uint32(DECORATION_MODE_SERVER),
            )


def _watch_windows(gdk: ctypes.CDLL, manager: DecorationManager) -> None:
    """Decorate all the windows when they are shown, also the dialogs of GTK."""
    pointer, integer, gtype = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
    gtk = ctypes.CDLL(GTK_LIBRARY)
    gobject = ctypes.CDLL(GOBJECT_LIBRARY)

    is_a = _declare(gobject, "g_type_check_instance_is_a", integer, pointer, gtype)
    get_object = _declare(gobject, "g_value_get_object", pointer, pointer)
    window_type = _declare(gtk, "gtk_window_get_type", gtype)()
    get_kind = _declare(gtk, "gtk_window_get_window_type", integer, pointer)
    get_decorated = _declare(gtk, "gtk_window_get_decorated", integer, pointer)
    get_titlebar = _declare(gtk, "gtk_window_get_titlebar", pointer, pointer)
    get_window = _declare(gtk, "gtk_widget_get_window", pointer, pointer)
    get_surface = _declare(gdk, "gdk_wayland_window_get_wl_surface", pointer, pointer)

    def on_map(_hint, _count, values, _data):
        widget = get_object(values)

        if (
            is_a(widget, window_type)
            and get_kind(widget) == GTK_WINDOW_TOPLEVEL
            and get_decorated(widget)
            # These ones are decorated by GTK
            and not get_titlebar(widget)
        ):
            surface = get_surface(get_window(widget))

            if surface:
                manager.decorate(surface)

        return 1  # Wait for the next window

    hook = EmissionHook(on_map)
    _references.extend((manager, hook))

    lookup = _declare(gobject, "g_signal_lookup", ctypes.c_uint, ctypes.c_char_p, gtype)
    add_hook = _declare(
        gobject,
        "g_signal_add_emission_hook",
        ctypes.c_ulong,
        ctypes.c_uint,
        ctypes.c_uint32,
        EmissionHook,
        pointer,
        pointer,
    )
    _declare(gobject, "g_type_class_ref", pointer, gtype)(window_type)
    add_hook(lookup(b"map", window_type), 0, hook, None, None)
