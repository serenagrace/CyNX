# CyNX

Nintendo Switch control and macros for Cynthia. Bluetooth uses NXBT;
wired control uses the separate Raspberry Pi [CyNX Wired](https://github.com/serenagrace/cynx-wired) service.

## Getting started

Use Cynthia 2.3+ and Python 3.11. Install NXBT build dependencies:
`libdbus-1-dev libglib2.0-dev pkg-config` on Debian/Ubuntu, or
`dbus glib2 pkgconf` on Arch. Bluetooth also needs BlueZ and
`hciconfig`, `hcitool`, `sdptool` (Arch: `bluez-deprecated-tools`).

Merge into `plugins.toml` and restart through Cynthia's non-root environment:

```toml
plugins = ["serenagrace/cynx"]
```

Keep existing `nxbt`/`cynx` configuration and permissions. For wired
authentication, put `CYNX_PASSPHRASE` in each application's private `.env`.

## FAQ

**Which transport does `/switch connect` use?** It prefers a discovered Pi but
retains an active Bluetooth connection. `/nxbt connect` and `/cynx connect` are
explicit.

**Is CV required?** No, but CyCV enables scene-aware automation and safe
CV-assisted actions. Verify the console's starting state before running macros.

**Can I show inputs?** CyAPI enables `/api/inputs` and `/pane/inputs`;
`cynx.api_enabled` and `cynx.overlay_enabled` control them.

[Controller and macro guide](https://serenegrace.io/docs/cynthia/plugins/cynx/).
Licensed under [GPL-3.0-or-later](LICENSE).
