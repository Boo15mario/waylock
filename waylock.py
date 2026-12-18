#!/usr/bin/env python3
#
# waylock - an accessible session locker for Wayland compositors that
# support the ext-session-lock-v1 protocol (e.g. MiracleWM via Mir).
#
# waylock uses the real session-lock protocol through
# gtk4-layer-shell's companion Gtk4SessionLock library. It is NOT a
# plain overlay window: while locked, the compositor itself withholds
# the session from every other client, and only a successful PAM
# authentication in this process releases it.
#
# Accessibility design:
#   * The password entry is a plain, labelled Gtk.Entry, fully exposed
#     over AT-SPI, so Orca can read and drive it.
#   * Lock, failed-attempt and unlock events are also announced through
#     speech-dispatcher (speechd module, spd-say fallback) — the same
#     speech stack Orca uses — so state changes are heard even if
#     focus is elsewhere.
#   * Escape never unlocks. A wrong password clears the entry,
#     announces the failure, and the session stays locked.
#
# Authentication is against PAM (service "login") via libpam, so the
# system password, account and expiry rules apply unchanged.
#
# Layer-shell note (from the Access OS GTK shell prototype):
# libgtk-4 must not be linked before libgtk4-layer-shell. Launch with
#   LD_PRELOAD=/usr/lib64/libgtk4-layer-shell.so.0 waylock
# (this script also tries to preload both layer-shell libraries
# itself via ctypes before importing Gtk).
#
# Usage:  waylock [--service login] [--user USER]
# Exit codes: 0 = locked and later unlocked cleanly,
#             2 = session-lock protocol unavailable / lock failed,
#             3 = Gtk4SessionLock bindings unavailable.
#
# MIT license - see LICENSE.

import argparse
import ctypes
import ctypes.util
import getpass
import os
import subprocess
import sys
import threading

# Try to get the layer-shell / session-lock libraries linked before
# GTK (see header note).
for _cand in ("/usr/lib64/libgtk4-layer-shell.so.0",
              "/usr/lib/libgtk4-layer-shell.so.0",
              "/usr/lib64/libgtk4-layer-shell.so.0",
              "/usr/lib/libgtk4-layer-shell.so.0"):
    if os.path.exists(_cand):
        try:
            ctypes.CDLL(_cand, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

SessionLock = None
try:
    gi.require_version("Gtk4SessionLock", "1.0")
    from gi.repository import Gtk4SessionLock as SessionLock  # noqa: E402
except Exception as e:  # pragma: no cover - depends on guest packages
    print("waylock: Gtk4SessionLock bindings unavailable: %r" % e,
          file=sys.stderr)

# ---------------------------------------------------------------- PAM

PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_ERROR_MSG = 3
PAM_TEXT_INFO = 4


class _PamMessage(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class _PamResponse(ctypes.Structure):
    # resp is char* in C; c_void_p has identical layout and accepts
    # the libc-allocated addresses assigned below.
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]


_CONV_FUNC = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(_PamMessage)),
    ctypes.POINTER(ctypes.POINTER(_PamResponse)), ctypes.c_void_p)


class _PamConv(ctypes.Structure):
    _fields_ = [("conv", _CONV_FUNC), ("appdata_ptr", ctypes.c_void_p)]


class _PamHandle(ctypes.Structure):
    pass


def pam_authenticate(service, user, password):
    """Return True iff PAM accepts (user, password) for service.

    PAM takes ownership of the conversation responses and frees them
    with C free(), so the response array and strings are allocated
    with libc calloc/strdup — never with Python-managed memory.
    """
    libpam = ctypes.CDLL("libpam.so.0", mode=ctypes.RTLD_GLOBAL)
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    libc.calloc.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libpam.pam_start.restype = ctypes.c_int
    libpam.pam_start.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_PamConv),
        ctypes.POINTER(ctypes.POINTER(_PamHandle))]
    libpam.pam_authenticate.restype = ctypes.c_int
    libpam.pam_authenticate.argtypes = [
        ctypes.POINTER(_PamHandle), ctypes.c_int]
    libpam.pam_acct_mgmt.restype = ctypes.c_int
    libpam.pam_acct_mgmt.argtypes = [
        ctypes.POINTER(_PamHandle), ctypes.c_int]
    libpam.pam_end.restype = ctypes.c_int
    libpam.pam_end.argtypes = [ctypes.POINTER(_PamHandle), ctypes.c_int]

    PAM_CONV_ERR = 19
    pw_bytes = password.encode()
    user_bytes = user.encode()

    def _conv(nmsg, msg, resp, _appdata):
        try:
            addr = libc.calloc(nmsg, ctypes.sizeof(_PamResponse))
            if not addr:
                return PAM_CONV_ERR
            arr = (_PamResponse * nmsg).from_address(addr)
            for i in range(nmsg):
                style = msg[i].contents.msg_style
                if style == PAM_PROMPT_ECHO_OFF:
                    arr[i].resp = ctypes.c_void_p(
                        libc.strdup(pw_bytes))
                elif style == PAM_PROMPT_ECHO_ON:
                    # ECHO_ON prompts ask for the user name.
                    arr[i].resp = ctypes.c_void_p(
                        libc.strdup(user_bytes))
                elif style in (PAM_ERROR_MSG, PAM_TEXT_INFO):
                    arr[i].resp = None
                else:
                    return PAM_CONV_ERR
                arr[i].resp_retcode = 0
            resp[0] = ctypes.cast(addr, ctypes.POINTER(_PamResponse))
            return PAM_SUCCESS
        except Exception as e:
            print("waylock: PAM conv error: %r" % e, file=sys.stderr)
            return PAM_CONV_ERR

    conv_cb = _CONV_FUNC(_conv)
    conv = _PamConv(conv_cb, None)
    handle = ctypes.POINTER(_PamHandle)()
    rc = libpam.pam_start(service.encode(), user.encode(),
                          ctypes.byref(conv), ctypes.byref(handle))
    if rc != PAM_SUCCESS:
        print("waylock: pam_start rc=%d" % rc, file=sys.stderr)
        return False
    try:
        rc = libpam.pam_authenticate(handle, 0)
        if rc != PAM_SUCCESS:
            return False
        rc = libpam.pam_acct_mgmt(handle, 0)
        return rc == PAM_SUCCESS
    finally:
        libpam.pam_end(handle, rc)


# -------------------------------------------------------------- speech

def speak(text):
    """Announce text via speech-dispatcher. Returns the path used."""
    try:
        import speechd
        client = speechd.SSIPClient("waylock")
        try:
            client.speak(text)
        finally:
            client.close()
        return "speechd"
    except Exception:
        pass
    try:
        subprocess.Popen(["spd-say", text],
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return "spd-say"
    except Exception as e:
        print("waylock: speech failed: %r" % e, file=sys.stderr)
        return None


# -------------------------------------------------------------- locker

CSS = b"""
window { background-color: #101418; }
label.title { color: white; font-size: 26px; font-weight: bold; }
label.status { color: #ffb3b3; font-size: 16px; }
label.hint { color: #cccccc; font-size: 14px; }
entry { font-size: 18px; min-height: 42px; }
button { font-size: 16px; min-height: 38px; }
"""


class Locker:
    def __init__(self, service, user):
        self.service = service
        self.user = user
        self.attempts = 0
        self.unlocked = False
        self.instance = SessionLock.Instance.new()
        self.windows = []
        self.entries = []
        self.buttons = []
        self.status_labels = []
        # Hermes finding #13: only one PAM transaction may be in
        # flight at a time. While True, submissions are ignored and
        # the entries/buttons are insensitive.
        self.auth_in_flight = False
        self.instance.connect("locked", self._on_locked)
        self.instance.connect("unlocked", self._on_unlocked)
        self.instance.connect("failed", self._on_failed)
        # The library emits "monitor" for each output the lock must
        # cover; lock surfaces are created and assigned there, as the
        # upstream example does, rather than waiting for "locked".
        try:
            self.instance.connect("monitor", self._on_monitor)
        except TypeError:
            print("waylock: no 'monitor' signal; will assign on locked",
                  flush=True)

    # -- UI ---------------------------------------------------------
    def _build_window(self, monitor):
        win = Gtk.Window()
        win.set_title("waylock")
        win.set_decorated(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        title = Gtk.Label(label="Session locked")
        title.add_css_class("title")
        box.append(title)

        hint = Gtk.Label(label="Enter your password to unlock")
        hint.add_css_class("hint")
        box.append(hint)

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(False)
        entry.set_size_request(320, -1)
        try:
            entry.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Password"])
        except Exception:
            pass
        # Hermes finding #14: this entry's activate signal submits
        # THIS entry, not entries[0].
        entry.connect("activate",
                      lambda _w, e=entry: self._on_activate(e))
        box.append(entry)
        self.entries.append(entry)

        status = Gtk.Label(label="")
        status.add_css_class("status")
        box.append(status)
        self.status_labels.append(status)

        button = Gtk.Button(label="Unlock")
        # Hermes finding #14: this button submits the entry on its
        # own monitor, not entries[0].
        button.connect("clicked",
                       lambda _b, e=entry: self._on_activate(e))
        box.append(button)
        self.buttons.append(button)

        win.set_child(box)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            win.get_display(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        return win

    # -- session-lock signal handlers --------------------------------
    def _on_monitor(self, _inst, monitor):
        win = self._build_window(monitor)
        self.windows.append(win)
        self.instance.assign_window_to_monitor(win, monitor)
        win.set_visible(True)
        print("waylock: lock surface assigned to a monitor", flush=True)

    def _on_locked(self, _inst):
        print("waylock: LOCKED", flush=True)
        if not self.windows:
            # Fallback for libraries without the "monitor" signal:
            # assign one window per monitor now.
            display = Gdk.Display.get_default()
            monitors = display.get_monitors()
            for i in range(monitors.get_n_items()):
                monitor = monitors.get_item(i)
                win = self._build_window(monitor)
                self.windows.append(win)
                self.instance.assign_window_to_monitor(win, monitor)
                win.set_visible(True)
        if self.entries:
            self.entries[0].grab_focus()
        used = speak("Session locked. Enter your password to unlock.")
        print("waylock: speech via %s" % used, flush=True)

    def _on_unlocked(self, _inst):
        print("waylock: UNLOCKED", flush=True)
        self.unlocked = True
        for win in self.windows:
            win.set_visible(False)

    def _on_failed(self, _inst):
        print("waylock: LOCK FAILED (compositor refused)", flush=True)
        speak("Locking failed.")
        GLib.idle_add(self._quit, 2)

    # -- authentication ----------------------------------------------
    def _set_auth_sensitive(self, sensitive):
        for widget in list(self.entries) + list(self.buttons):
            try:
                widget.set_sensitive(sensitive)
            except Exception:
                pass

    def _clear_all_entries(self):
        # Hermes finding #14: after any submission, no monitor's
        # entry may retain a typed password.
        for entry in self.entries:
            entry.set_text("")

    def _on_activate(self, entry):
        # Hermes findings #13/#14: `entry` is the entry that was
        # activated (its own monitor's), and only one PAM transaction
        # may run at a time — extra activations while one is in
        # flight are ignored.
        if entry is None or self.auth_in_flight:
            return
        password = entry.get_text()
        self._clear_all_entries()
        self.auth_in_flight = True
        self._set_auth_sensitive(False)
        for label in self.status_labels:
            label.set_text("Checking…")
        try:
            threading.Thread(
                target=self._auth_worker, args=(password,),
                daemon=True).start()
        except Exception as e:
            # Thread creation failed: no worker will ever call
            # _auth_done, so clear the in-flight flag here or the
            # locker would be permanently unsubmittable.
            print("waylock: could not start PAM worker: %r" % e,
                  file=sys.stderr)
            self.auth_in_flight = False
            self._set_auth_sensitive(True)
            for label in self.status_labels:
                label.set_text(
                    "Authentication unavailable — try again")
            speak("Authentication unavailable. Try again.")

    def _auth_worker(self, password):
        try:
            ok = pam_authenticate(self.service, self.user, password)
        except Exception as e:
            print("waylock: PAM error: %r" % e, file=sys.stderr)
            ok = False
        GLib.idle_add(self._auth_done, ok)

    def _auth_done(self, ok):
        # Completion path (success and failure alike): the
        # transaction is over, so submissions are accepted again.
        self.auth_in_flight = False
        self._set_auth_sensitive(True)
        if ok:
            print("waylock: AUTH OK", flush=True)
            speak("Unlocked.")
            self.instance.unlock()
            GLib.timeout_add(600, self._quit, 0)
        else:
            self.attempts += 1
            print("waylock: AUTH FAILED (attempt %d)" % self.attempts,
                  flush=True)
            for label in self.status_labels:
                label.set_text("Incorrect password — still locked")
            speak("Incorrect password. Session remains locked.")
            if self.entries:
                self.entries[0].grab_focus()
        return False

    # -- lifecycle -----------------------------------------------------
    def _quit(self, code):
        self._exit_code = code
        self._loop.quit()
        return False

    def run(self):
        self._exit_code = 0
        self._loop = GLib.MainLoop()
        if hasattr(SessionLock, "is_supported") and \
                not SessionLock.is_supported():
            print("waylock: ext-session-lock not supported by "
                  "compositor", file=sys.stderr)
            return 2
        print("waylock: requesting session lock for user %s (service %s)"
              % (self.user, self.service), flush=True)
        self.instance.lock()
        self._loop.run()
        return self._exit_code


def main():
    ap = argparse.ArgumentParser(prog="waylock")
    ap.add_argument("--service", default="login",
                    help="PAM service to authenticate against")
    ap.add_argument("--user", default=getpass.getuser(),
                    help="user to authenticate as")
    args = ap.parse_args()

    if SessionLock is None:
        print("waylock: no Gtk4SessionLock bindings — cannot lock safely",
              file=sys.stderr)
        return 3

    Gtk.init()
    locker = Locker(args.service, args.user)
    return locker.run()


if __name__ == "__main__":
    sys.exit(main())
