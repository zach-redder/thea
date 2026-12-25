# desktop

The THEA desktop app, built with [Tauri 2](https://tauri.app): her web UI in a
native window, push-to-talk from anywhere, and the bridge that lets her use this
PC one approved action at a time. How it works and what's off limits:
[`docs/desktop.md`](../../docs/desktop.md).

```
bridge/      checks and does what she asks; no window code, unit-tested
src-tauri/   the app: connection, windows, tray, shortcut
ui/          the app's own two pages (the question, the connection settings)
```

Needs Rust, the MSVC build tools with a Windows SDK, and WebView2 (part of
Windows 11).

```bash
just desktop-test     # fmt, clippy, tests
just desktop-dev      # run it
just desktop-build    # the installer, in target/release/bundle/nsis/
```

If Rust isn't on your PATH, set `CARGO_HOME` and `RUSTUP_HOME` and add its `bin`
folder to PATH first.
