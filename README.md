# waylock

An accessible session locker for Wayland compositors that support
the **ext-session-lock-v1** protocol — including MiracleWM (via Mir),
which advertises `ext_session_lock_manager_v1`. Built for the Access
OS WM edition.

waylock uses the real session-lock protocol through
gtk4-layer-shell's companion **Gtk4SessionLock** library. It is *not*
a plain overlay window pretending to lock: while locked, the
compositor itself withholds the session, and only a successful PAM
authentication in the waylock process releases it.

## Accessibility design

- The password prompt is a plain, labelled `Gtk.PasswordEntry`
  (accessible label "Password"), fully exposed over AT-SPI, so Orca
  can find, focus and drive it.
- Lock, failed-attempt and unlock events are also announced through
  speech-dispatcher (the `speechd` module, falling back to
  `spd-say`) — the same speech stack Orca uses.
- Escape never unlocks. A wrong password clears the entry, announces
  "Incorrect password. Session remains locked.", and the session
  stays locked.

## How it works

- `Gtk4SessionLock.Instance` drives the protocol: one lock surface is
  created per monitor from the instance's `monitor` signal and
  assigned with `assign_window_to_monitor`, as in the upstream
  example.
- Authentication is against PAM (service `login` by default) through
  libpam via ctypes, so the system password and account rules apply
  unchanged. PAM conversation responses are allocated with libc
  `calloc`/`strdup`, because PAM takes ownership of them and frees
  them with C `free()`.
- Layer-shell note (learned from the Access OS GTK shell prototype):
  libgtk-4 must not be linked before libgtk4-layer-shell. Launch
  with `LD_PRELOAD=/usr/lib64/libgtk4-layer-shell.so.0 waylock`
  (the script also tries to preload it via ctypes itself).

## Usage

    waylock [--service login] [--user USER]

Exit codes: `0` = locked and later unlocked cleanly,
`2` = session-lock protocol unsupported / lock failed,
`3` = Gtk4SessionLock bindings unavailable (waylock refuses to fake
a lock without the protocol).

## Test results (Dec 17, 2026)

Fedora 45 MiracleWM Live spin, miracle-wm 0.11.0, KVM on hermes-boo.
Guest registry probe (`wayland-info`): the compositor advertises
`ext_session_lock_manager_v1` version 1 (and `ext_data_control_manager_v1`;
no `zwlr_data_control_manager_v1`).

- Live lock: waylock printed `LOCKED`, a lock surface was assigned
  to the monitor, and the lock announcement went out via speechd.
  Screendump shows the lock prompt.
- AT-SPI walk of the locked screen found: frame `waylock` (ACTIVE),
  label `Session locked`, label `Enter your password to unlock`,
  **password text `Password` (FOCUSED, EDITABLE, FOCUSABLE)**, and
  button `Unlock`.
- Escape at the prompt: session stayed locked.
- Wrong password + Enter: `AUTH FAILED (attempt 1)`, failure
  announced, session stayed locked (process alive, prompt up).
- Correct password + Enter: `AUTH OK`, `UNLOCKED`, waylock exited.
- The ctypes PAM path was also verified standalone before the lock
  test: correct password → `True`, wrong password → `False`.

The guest test password was a throwaway value set only inside the
disposable live VM.

## Status

Working prototype, tested end-to-end as above. Not yet packaged;
session integration (lock keybind / idle lock in the MiracleWM
config) belongs to access-os-config.
