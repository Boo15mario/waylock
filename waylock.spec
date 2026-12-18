Name:           waylock
Version:        0.1.0
Release:        2%{?dist}
Summary:        Accessible ext-session-lock session locker for Wayland

License:        MIT
URL:            https://github.com/Boo15mario/waylock
Source0:        %{name}-%{version}.tar.gz

BuildArch:      noarch
Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       gtk4-layer-shell
Requires:       speech-dispatcher-utils
Requires:       pam

%description
Waylock is an accessible session locker for Wayland compositors
that support the ext-session-lock-v1 protocol, including MiracleWM
(via Mir), built for the Access OS WM edition. It uses the real
session-lock protocol through gtk4-layer-shell's companion
Gtk4SessionLock library: while locked, the compositor itself
withholds the session, and only a successful PAM authentication in
the waylock process releases it. It is not a plain overlay window
pretending to lock, and it refuses to fake a lock when the
protocol bindings are unavailable.

The password prompt is a plain, labelled Gtk.PasswordEntry fully
exposed over AT-SPI, so Orca can find, focus and drive it; lock,
failed-attempt and unlock events are also announced through
speech-dispatcher. Escape never unlocks, and a wrong password
leaves the session locked. Authentication is against PAM (service
"login" by default) through libpam, so the system password and
account rules apply unchanged.

This package is built for Access OS, a Fedora Remix. It is not
provided or supported by the Fedora Project.

%prep
%autosetup -n %{name}-%{version}

%build
# Nothing to build - a single pure-Python program, installed as-is.

%install
install -d %{buildroot}%{_bindir}
install -p -m 0755 waylock.py %{buildroot}%{_bindir}/waylock

%files
%license LICENSE
%doc README.md
%{_bindir}/waylock

%changelog
* Fri Dec 18 2026 Alek Don Balaberda <alek@boo15mario.com> - 0.1.0-2
- Fix Hermes review findings: allow only one PAM authentication
  transaction at a time (in-flight guard, submissions disabled
  until it completes, thread-creation failure handled), and make
  each monitor's entry/Unlock button submit that entry's own
  password, clearing the password from all entries after any
  submission.

* Fri Dec 18 2026 Alek Don Balaberda <alek@boo15mario.com> - 0.1.0-1
- Initial package of Waylock 0.1.0 for the Access OS COPR: the
  VM-tested ext-session-lock locker (Orca-readable password
  prompt, PAM authentication, speech announcements), installed as
  /usr/bin/waylock.
