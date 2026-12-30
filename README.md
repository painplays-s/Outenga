# Touchpad Server (Outenga)

Use your phone as a wireless touchpad and keyboard for your PC. Run a small Python server on the PC, open the printed address in the phone's browser, and control the mouse/keyboard over Wi-Fi or a hotspot — no app installation needed on the phone.

## Requirements

- Python 3
- `aiohttp` and `pynput` (install with `pip install -r req.txt`)

If `pynput` is not installed, the server starts in **dry run mode**: it accepts connections and prints commands without injecting input.

## Run

```bash
python outenga.py
```

The server prints the available network addresses. On your phone's browser, open the recommended `http://<IP>:8080` (or `http://127.0.0.1:8080` for the PC itself).

Options:

```bash
python outenga.py --host 0.0.0.0 --port 8080
```

| Flag | Default | Description |
| --- | --- | --- |
| `--host` | `0.0.0.0` | Bind address (`127.0.0.1` restricts to this PC only) |
| `--port` | `8080` | HTTP / WebSocket port |

Only one phone is connected at a time; a new connection replaces the previous one.

## Gestures & controls

- **1 finger:** move the pointer
- **2 fingers:** scroll (or pinch to zoom, when enabled)
- **Tap:** left click · **Double tap:** double click · **2-finger tap:** right click
- **Scroll wheel strip** (right edge), **mouse buttons** (Left/Middle/Right), **arrow keys**, and an **on-screen keyboard** can be toggled from the Controls tab; preferences are saved in the phone's `localStorage`.
- **Settings tab:** pointer / scroll / zoom sensitivity, natural scroll, natural zoom, tap-to-click, two-finger-tap right-click.

## Macros

The Macros tab lists built-in shortcuts (Copy, Paste, Undo, Task Manager, Run Dialog, Screenshot, etc.) and lets you add or delete custom ones. Custom macros are stored in `macros.json` next to `outenga.py`.

Sequence syntax — space-separated tokens:

- `ctrl+c`, `ctrl+shift+esc` — key combinations (`+` joins keys)
- `enter`, `tab`, `f5`, `win+r` — single keys
- `type:hello world` — literal text (must be the last token)
- Tokens can be chained, e.g. `ctrl+l ctrl+c esc`

## Security note

By default the server binds to `0.0.0.0` with **no authentication** — anyone who can reach the port can control the PC. Use it on a trusted network/hotspot, restrict with `--host 127.0.0.1` when possible, or put it behind a firewall/VPN.
