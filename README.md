# waylock

An accessible GTK4 layer-shell session lock screen for Wayland that starts Orca at the lock screen, with high-contrast and font-scaling options.

## Why

A lock screen a screen-reader user cannot read is a lock-out, not a lock screen. MiracleWM's stock shell locker is QuickShell-based and exposes nothing to AT-SPI. waylock is a GTK lock screen designed accessibility-first, following the approach waygreet uses for the greetd login screen: bring the screen reader up with the lock UI, keep every control named and keyboard-reachable.

## Design notes

- GTK4 + gtk4-layer-shell lock surface.
- Orca is started alongside the lock screen so the password prompt and status are spoken.
- High-contrast theme and font-scaling options, shared in spirit with waygreet's greeter configuration.
- Kept as its own small, auditable repo: login (waygreet) and session lock have different lifecycles and failure modes.

## Status

Initial scaffold — no code yet.

## License

MIT — see [LICENSE](LICENSE).
