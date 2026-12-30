#!/usr/bin/env python3
"""
Touchpad Server (single connection)
Run on PC:   python outenga.py
On phone:    open the printed http://IP:PORT  -> use as touchpad.
"""

import asyncio
import json
import socket
import sys
import time
import argparse
import subprocess
import re
from pathlib import Path
from aiohttp import web, WSMsgType

# ---------------------------------------------------------------------------
# Input injection (pynput)
# ---------------------------------------------------------------------------
try:
    from pynput.mouse import Controller as MouseController, Button as MouseButton
    from pynput.keyboard import Controller as KeyboardController, Key, KeyCode
    PINPUT = True
except Exception:
    PINPUT = False

MOUSE = None
KEYBOARD = None
SCREEN_W, SCREEN_H = 1920, 1080
POS_X, POS_Y = 960, 540


def _screen_size():
    try:
        if sys.platform.startswith("win"):
            import ctypes
            u = ctypes.windll.user32
            return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        if sys.platform == "darwin":
            out = subprocess.check_output(["system_profiler", "SPDisplaysDataType"]).decode()
            m = re.search(r"Resolution:\s*(\d+)\s*x\s*(\d+)", out)
            if m:
                return int(m.group(1)), int(m.group(2))
        else:
            out = subprocess.check_output(["xrandr"]).decode()
            m = re.search(r"current\s+(\d+)\s*x\s*(\d+)", out)
            if m:
                return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return 1920, 1080


def init_input():
    global MOUSE, KEYBOARD, SCREEN_W, SCREEN_H, POS_X, POS_Y
    SCREEN_W, SCREEN_H = _screen_size()
    if PINPUT:
        try:
            MOUSE = MouseController()
            KEYBOARD = KeyboardController()
            POS_X, POS_Y = MOUSE.position
        except Exception as e:
            print(f"[!] Could not init pynput: {e}")


def move_rel(dx, dy):
    global POS_X, POS_Y
    if MOUSE:
        MOUSE.move(int(round(dx)), int(round(dy)))
        try:
            POS_X, POS_Y = MOUSE.position
        except Exception:
            POS_X += dx
            POS_Y += dy
    else:
        POS_X = max(0, min(SCREEN_W - 1, POS_X + dx))
        POS_Y = max(0, min(SCREEN_H - 1, POS_Y + dy))


def _btn(name):
    return {"left": MouseButton.left,
            "right": MouseButton.right,
            "middle": MouseButton.middle}.get(name, MouseButton.left)


def click(button="left", count=1):
    if not MOUSE:
        return
    for _ in range(count):
        MOUSE.click(_btn(button))


def press_btn(button="left"):
    if MOUSE:
        MOUSE.press(_btn(button))


def release_btn(button="left"):
    if MOUSE:
        MOUSE.release(_btn(button))


def scroll(dx, dy):
    if MOUSE:
        MOUSE.scroll(int(dx), int(dy))


def type_text(text):
    if KEYBOARD and text:
        KEYBOARD.type(text)


def _resolve(name):
    if name is None:
        return None
    n = str(name).strip().lower()
    specials = {
        "enter": Key.enter, "return": Key.enter,
        "esc": Key.esc, "escape": Key.esc,
        "tab": Key.tab, "space": Key.space,
        "backspace": Key.backspace, "delete": Key.delete, "del": Key.delete,
        "up": Key.up, "down": Key.down, "left": Key.left, "right": Key.right,
        "home": Key.home, "end": Key.end,
        "pageup": Key.page_up, "pagedown": Key.page_down,
        "shift": Key.shift, "ctrl": Key.ctrl, "alt": Key.alt,
        "cmd": Key.cmd, "win": Key.cmd, "meta": Key.cmd,
        "capslock": Key.caps_lock,
        "f1": Key.f1, "f2": Key.f2, "f3": Key.f3, "f4": Key.f4,
        "f5": Key.f5, "f6": Key.f6, "f7": Key.f7, "f8": Key.f8,
        "f9": Key.f9, "f10": Key.f10, "f11": Key.f11, "f12": Key.f12,
        "playpause": Key.media_play_pause,
        "next": Key.media_next, "prev": Key.media_previous,
        "volup": Key.media_volume_up, "voldown": Key.media_volume_down,
        "mute": Key.media_volume_mute,
    }
    if n in specials:
        return specials[n]
    if len(name) == 1:
        return KeyCode.from_char(name)
    return None


def press_key(name):
    if not KEYBOARD:
        return
    k = _resolve(name)
    if k is None:
        return
    KEYBOARD.press(k)
    KEYBOARD.release(k)


def hotkey(*names):
    if not KEYBOARD:
        return
    keys = [k for k in (_resolve(n) for n in names) if k is not None]
    for k in keys:
        KEYBOARD.press(k)
    for k in reversed(keys):
        KEYBOARD.release(k)


def zoom(steps):
    if not MOUSE or not KEYBOARD:
        return
    if steps == 0:
        return
    try:
        KEYBOARD.press(Key.ctrl)
        MOUSE.scroll(0, int(steps))
    finally:
        try:
            KEYBOARD.release(Key.ctrl)
        except Exception:
            pass


def _parse_tokens(seq):
    if not seq:
        return []
    tokens = []
    i = 0
    s = seq.strip()
    while i < len(s):
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            break
        if s[i:i + 5].lower() == "type:":
            tokens.append(("type", s[i + 5:]))
            break
        j = i
        while j < len(s) and not s[j].isspace():
            j += 1
        tokens.append(("cmd", s[i:j]))
        i = j
    return tokens


def run_macro(seq):
    for kind, val in _parse_tokens(seq):
        if kind == "type":
            type_text(val)
        else:
            if "+" in val:
                hotkey(*[p for p in val.split("+") if p])
            else:
                press_key(val)
        time.sleep(0.02)


# ---------------------------------------------------------------------------
# Macros: built-in presets + user-defined, persisted to JSON
# ---------------------------------------------------------------------------
MACRO_FILE = Path(__file__).with_name("macros.json")

BUILTIN_MACROS = {
    "Copy":            "ctrl+c",
    "Cut":             "ctrl+x",
    "Paste":           "ctrl+v",
    "Select All":      "ctrl+a",
    "Undo":            "ctrl+z",
    "Redo":            "ctrl+y",
    "Save":            "ctrl+s",
    "Find":            "ctrl+f",
    "Print":           "ctrl+p",
    "New Tab":         "ctrl+t",
    "Close Tab":       "ctrl+w",
    "Reopen Tab":      "ctrl+shift+t",
    "Copy Tab URL":    "ctrl+l ctrl+c esc",
    "Refresh":         "f5",
    "Back":            "alt+left",
    "Forward":         "alt+right",
    "Task Manager":    "ctrl+shift+esc",
    "Run Dialog":      "win+r",
    "Show Desktop":    "win+d",
    "Lock Screen":     "win+l",
    "Screenshot":      "win+shift+s",
    "Switch Window":   "alt+tab",
    "Close Window":    "alt+f4",
    "Zoom In":         "ctrl+plus",
    "Zoom Out":        "ctrl+minus",
    "Zoom Reset":      "ctrl+0",
}


def _load_user_macros():
    try:
        if MACRO_FILE.exists():
            raw = MACRO_FILE.read_text(encoding="utf-8")
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
    except Exception as e:
        print(f"[!] Could not load macros.json: {e}")
    return {}


USER_MACROS = _load_user_macros()


def save_user_macros():
    try:
        tmp = MACRO_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(USER_MACROS, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(MACRO_FILE)
        json.loads(MACRO_FILE.read_text(encoding="utf-8"))
        return True, None
    except Exception as e:
        print(f"[!] Could not save macros.json: {e}")
        return False, str(e)


def all_macros():
    out = []
    for k, v in BUILTIN_MACROS.items():
        out.append({"name": k, "seq": v, "builtin": True})
    for k, v in USER_MACROS.items():
        if k in BUILTIN_MACROS:
            continue
        out.append({"name": k, "seq": v, "builtin": False})
    return out


# ---------------------------------------------------------------------------
# HTML / JS — mobile page
# ---------------------------------------------------------------------------
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#0f1115">
<title>Touchpad</title>
<style>
  :root{
    --bg:#0f1115; --panel:#171a21; --panel2:#1e222b; --accent:#5b8cff;
    --accent2:#7c5cff; --text:#e6e8ee; --muted:#8b93a7;
    --danger:#ff5c6c; --ok:#39d98a; --border:#262b36;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent;}
  html,body{height:100%;margin:0;background:var(--bg);color:var(--text);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
    overflow:hidden;overscroll-behavior:none;touch-action:none;user-select:none;
    -webkit-user-select:none;}
  #app{display:flex;flex-direction:column;height:100vh;height:100dvh;}

  header{display:flex;align-items:center;gap:8px;padding:8px 12px;
    background:var(--panel);border-bottom:1px solid var(--border);
    padding-top:calc(8px + env(safe-area-inset-top));}
  .dot{width:9px;height:9px;border-radius:50%;background:var(--danger);flex:none;}
  .dot.on{background:var(--ok);box-shadow:0 0 8px var(--ok);}
  header h1{font-size:14px;font-weight:600;margin:0;letter-spacing:.3px;}
  header .spacer{flex:1;}
  .chip{font-size:11px;color:var(--muted);background:var(--panel2);
    padding:4px 8px;border-radius:999px;border:1px solid var(--border);}

  #pad{flex:1;position:relative;background:
    radial-gradient(circle at 50% 40%,#1a1f2a 0%,#12151c 60%,#0f1115 100%);
    touch-action:none;overflow:hidden;display:flex;}
  #touchArea{flex:1;position:relative;touch-action:none;}
  #touchArea .hint{position:absolute;inset:0;display:flex;align-items:center;
    justify-content:center;color:#3a4152;font-size:13px;pointer-events:none;
    text-align:center;padding:20px;}
  #touchArea .hint span{background:rgba(255,255,255,.03);padding:8px 14px;
    border-radius:10px;border:1px solid var(--border);line-height:1.6;}
  .ripple{position:absolute;border-radius:50%;pointer-events:none;
    border:2px solid var(--accent);opacity:.7;transform:translate(-50%,-50%);
    animation:rip .45s ease-out forwards;}
  @keyframes rip{to{opacity:0;transform:translate(-50%,-50%) scale(2.4);}}

  /* Scroll wheel strip on the right edge of the pad */
  #wheel{display:none;width:56px;flex:none;position:relative;
    background:linear-gradient(180deg,#151a24,#0f1218);
    border-left:1px solid var(--border);
    touch-action:none;overflow:hidden;
    align-items:center;justify-content:center;flex-direction:column;
    user-select:none;}
  #wheel.show{display:flex;}
  #wheel .cap{font-size:9px;color:var(--muted);font-weight:700;
    letter-spacing:.5px;text-transform:uppercase;padding:4px 0;flex:none;
    pointer-events:none;}
  #wheel .track{flex:1;width:100%;position:relative;
    display:flex;align-items:center;justify-content:center;overflow:hidden;}
  #wheel .knob{width:34px;height:64px;border-radius:18px;
    background:linear-gradient(180deg,#2a3140,#1c222e);
    border:1px solid var(--border);
    box-shadow:inset 0 1px 0 rgba(255,255,255,.05), 0 2px 6px rgba(0,0,0,.5);
    display:flex;align-items:center;justify-content:center;
    color:var(--muted);font-size:18px;pointer-events:none;
    transition:transform .08s;}
  #wheel .knob .grip{font-size:20px;letter-spacing:-2px;line-height:1;}
  #wheel .endcap{flex:none;width:100%;height:34px;color:var(--muted);
    display:flex;align-items:center;justify-content:center;font-size:14px;
    cursor:pointer;}
  #wheel .endcap:active{background:rgba(255,255,255,.05);}
  #wheel .endcap.up{border-bottom:1px solid var(--border);}
  #wheel .endcap.down{border-top:1px solid var(--border);}

  /* Floating keyboard button */
  #kbFab{position:absolute;right:14px;bottom:14px;z-index:5;
    display:flex;align-items:center;gap:6px;
    padding:12px 16px;border-radius:14px;border:1px solid var(--border);
    background:linear-gradient(180deg,#1e2430,#151a24);color:var(--text);
    font-size:14px;font-weight:700;box-shadow:0 4px 16px rgba(0,0,0,.4);
    touch-action:manipulation;}
  #kbFab:active{transform:scale(.96);}
  #kbFab.active{background:linear-gradient(180deg,var(--accent),var(--accent2));
    border-color:transparent;color:#fff;}

  #kbProxy{position:absolute;left:-9999px;top:0;width:10px;height:10px;
    opacity:0;font-size:16px;border:none;background:transparent;
    pointer-events:none;}

  #kbBar{display:none;flex-wrap:wrap;gap:6px;padding:8px 10px;
    background:var(--panel);border-top:1px solid var(--border);}
  #kbBar.show{display:flex;}
  #kbBar button{flex:1 1 calc(20% - 6px);min-width:62px;
    padding:10px 4px;background:var(--panel2);border:1px solid var(--border);
    border-radius:10px;color:var(--text);font-size:12px;font-weight:700;
    display:flex;flex-direction:column;align-items:center;gap:2px;
    touch-action:manipulation;}
  #kbBar button:active{background:#262c38;transform:scale(.96);}
  #kbBar button.accent{background:linear-gradient(180deg,var(--accent),var(--accent2));
    border-color:transparent;color:#fff;}
  #kbBar button .k{font-size:15px;line-height:1;}

  .btnrow{display:none;gap:8px;padding:10px 12px;background:var(--panel);
    border-top:1px solid var(--border);}
  .btnrow.show{display:flex;}
  .btn{flex:1;padding:14px 0;background:var(--panel2);border:1px solid var(--border);
    border-radius:14px;color:var(--text);font-size:14px;font-weight:600;
    display:flex;align-items:center;justify-content:center;gap:6px;
    transition:transform .05s,background .15s;touch-action:none;}
  .btn:active{transform:scale(.96);background:#262c38;}
  .btn.mid{background:linear-gradient(180deg,#2a2140,#1e1830);}

  #arrows{display:none;grid-template-columns:repeat(3,1fr);gap:6px;
    padding:8px 12px;background:var(--panel);border-top:1px solid var(--border);}
  #arrows.show{display:grid;}
  #arrows .btn{padding:10px 0;font-size:16px;border-radius:12px;}
  #arrows .spacer{visibility:hidden;}

  nav.tabs{display:flex;background:var(--panel);border-top:1px solid var(--border);
    padding:6px 8px;gap:6px;padding-bottom:calc(6px + env(safe-area-inset-bottom));}
  nav.tabs button{flex:1;padding:10px 4px;background:transparent;border:none;
    color:var(--muted);font-size:12px;font-weight:600;border-radius:10px;
    display:flex;flex-direction:column;align-items:center;gap:3px;}
  nav.tabs button.active{color:var(--text);background:var(--panel2);}
  nav.tabs button .ico{font-size:18px;line-height:1;}

  .panel{display:none;position:absolute;inset:0;background:var(--bg);z-index:20;
    flex-direction:column;}
  .panel.open{display:flex;}
  .panel .head{display:flex;align-items:center;padding:10px 14px;
    border-bottom:1px solid var(--border);background:var(--panel);
    padding-top:calc(10px + env(safe-area-inset-top));}
  .panel .head h2{font-size:14px;margin:0;flex:1;}
  .panel .head button{background:var(--panel2);color:var(--text);
    border:1px solid var(--border);border-radius:10px;padding:6px 12px;font-size:13px;}
  .panel .body{flex:1;overflow:auto;padding:12px;}

  #macros .body h3{font-size:12px;color:var(--muted);text-transform:uppercase;
    letter-spacing:.5px;margin:6px 0 6px;font-weight:700;}
  .mgrid{display:grid;grid-template-columns:1fr 1fr;gap:8px;}
  .mbtn{display:flex;flex-direction:column;gap:2px;align-items:flex-start;
    background:var(--panel2);border:1px solid var(--border);border-radius:12px;
    padding:10px;color:var(--text);font-size:13px;font-weight:600;
    text-align:left;position:relative;min-height:52px;}
  .mbtn:active{background:#262c38;transform:scale(.98);}
  .mbtn .msq{font-size:10px;color:var(--muted);font-weight:500;word-break:break-all;}
  .mbtn .del{position:absolute;top:4px;right:4px;width:22px;height:22px;
    border-radius:6px;background:#3a1f26;color:#ff9aa5;border:1px solid #5a2a33;
    font-size:11px;line-height:18px;text-align:center;padding:0;}
  .mbtn.user .del{display:block;}
  .mbtn.user{background:linear-gradient(180deg,#1f2b3d,#1a2233);
    border-color:#2b3a5a;}

  .addform{display:flex;gap:6px;margin-top:12px;flex-wrap:wrap;}
  .addform input{flex:1;min-width:120px;background:var(--panel2);color:var(--text);
    border:1px solid var(--border);border-radius:10px;padding:10px;font-size:13px;}
  .addform button{background:linear-gradient(180deg,var(--accent),var(--accent2));
    border:none;color:white;border-radius:10px;padding:10px 16px;font-weight:700;}

  .setting{display:flex;align-items:center;justify-content:space-between;
    padding:12px 0;border-bottom:1px solid var(--border);gap:8px;}
  .setting label{font-size:13px;flex:1;}
  .setting input[type=range]{width:150px;accent-color:var(--accent);}
  .setting input[type=checkbox]{width:20px;height:20px;accent-color:var(--accent);flex:none;}
  .setting .val{font-size:12px;color:var(--muted);width:40px;text-align:right;}

  #toast{position:fixed;bottom:90px;left:50%;transform:translateX(-50%);
    background:rgba(0,0,0,.85);color:white;padding:8px 16px;border-radius:999px;
    font-size:12px;z-index:200;opacity:0;transition:opacity .2s;pointer-events:none;
    max-width:80vw;text-align:center;}
  #toast.show{opacity:1;}

  #reconnect{position:absolute;inset:0;background:rgba(15,17,21,.92);
    display:none;align-items:center;justify-content:center;flex-direction:column;
    gap:12px;z-index:100;padding:24px;text-align:center;}
  #reconnect.show{display:flex;}
  #reconnect h2{margin:0;font-size:16px;}
  #reconnect p{margin:0;color:var(--muted);font-size:12px;}
  #reconnect button{padding:12px 24px;border-radius:12px;border:none;
    background:linear-gradient(180deg,var(--accent),var(--accent2));
    color:white;font-size:14px;font-weight:700;}
</style>
</head>
<body>
<div id="app">

  <header>
    <div class="dot" id="connDot"></div>
    <h1>Touchpad</h1>
    <div class="spacer"></div>
    <div class="chip" id="statChip">connecting…</div>
  </header>

  <div id="pad">
    <div id="touchArea">
      <div class="hint" id="padHint"><span>1 finger: move &nbsp;•&nbsp; 2 fingers: scroll<br>Pinch: zoom &nbsp;•&nbsp; Tap: click &nbsp;•&nbsp; 2-finger tap: right-click</span></div>
    </div>
    <div id="wheel" aria-label="Scroll wheel">
      <div class="endcap up" id="wheelUp">▲</div>
      <div class="cap">Scroll</div>
      <div class="track" id="wheelTrack">
        <div class="knob" id="wheelKnob"><span class="grip">⋮⋮</span></div>
      </div>
      <div class="endcap down" id="wheelDown">▼</div>
    </div>
    <button id="kbFab">⌨️ Keyboard</button>
    <input id="kbProxy" type="text" autocomplete="off" autocorrect="off"
           autocapitalize="off" spellcheck="false" inputmode="text"
           readonly>
  </div>

  <div id="kbBar">
    <button data-hk="ctrl+x"><span class="k">✂</span>Cut</button>
    <button data-hk="ctrl+c"><span class="k">⧉</span>Copy</button>
    <button data-hk="ctrl+v"><span class="k">📋</span>Paste</button>
    <button data-hk="ctrl+a"><span class="k">▣</span>All</button>
    <button data-hk="ctrl+z"><span class="k">↶</span>Undo</button>
    <button data-hk="ctrl+y"><span class="k">↷</span>Redo</button>
    <button data-key="enter"><span class="k">⏎</span>Enter</button>
    <button data-key="backspace"><span class="k">⌫</span>Bksp</button>
    <button data-key="tab"><span class="k">⇥</span>Tab</button>
    <button data-key="esc"><span class="k">⎋</span>Esc</button>
    <button data-key="delete"><span class="k">⌦</span>Del</button>
    <button data-key="home"><span class="k">⤒</span>Home</button>
    <button data-key="end"><span class="k">⤓</span>End</button>
    <button data-hk="ctrl+s"><span class="k">💾</span>Save</button>
    <button data-hk="ctrl+f"><span class="k">🔍</span>Find</button>
    <button data-key="esc" class="accent"><span class="k">✕</span>Close KB</button>
  </div>

  <div class="btnrow" id="mouseRow">
    <button class="btn" id="btnLeft">Left</button>
    <button class="btn mid" id="btnMid">Middle</button>
    <button class="btn" id="btnRight">Right</button>
  </div>

  <div id="arrows">
    <div class="spacer"></div>
    <button class="btn" data-key="up">▲</button>
    <div class="spacer"></div>
    <button class="btn" data-key="left">◀</button>
    <button class="btn" data-key="down">▼</button>
    <button class="btn" data-key="right">▶</button>
  </div>

  <nav class="tabs">
    <button data-panel="settings"><span class="ico">⚙️</span>Settings</button>
    <button data-panel="controls"><span class="ico">🎛️</span>Controls</button>
    <button data-panel="macros"><span class="ico">⚡</span>Macros</button>
  </nav>

  <div class="panel" id="controls">
    <div class="head"><h2>Controls</h2><button onclick="closePanel()">Done</button></div>
    <div class="body">
      <div class="setting">
        <label>Show mouse buttons (Left / Middle / Right)</label>
        <input type="checkbox" id="tglMouse">
      </div>
      <div class="setting">
        <label>Show arrow keys</label>
        <input type="checkbox" id="tglArrows">
      </div>
      <div class="setting">
        <label>Show scroll wheel strip (right edge)</label>
        <input type="checkbox" id="tglWheel">
      </div>
      <div class="setting">
        <label>Pinch to zoom</label>
        <input type="checkbox" id="tglPinch" checked>
      </div>
      <p style="color:var(--muted);font-size:11px;margin-top:14px;line-height:1.5;">
        Hide these rows to give the touchpad more room. Your preference is saved on this phone.
      </p>
    </div>
  </div>

  <div class="panel" id="macros">
    <div class="head"><h2>Macros</h2><button onclick="closePanel()">Done</button></div>
    <div class="body">
      <h3>Built-in</h3>
      <div class="mgrid" id="builtinGrid"></div>
      <h3 style="margin-top:18px;">Custom</h3>
      <div class="mgrid" id="customGrid"></div>
      <div class="addform">
        <input id="mName" placeholder="Name">
        <input id="mSeq" placeholder="e.g. ctrl+shift+esc  or  type:hello">
        <button id="mAdd">Add custom</button>
      </div>
      <p style="color:var(--muted);font-size:11px;margin-top:10px;line-height:1.5;">
        Sequence syntax: space-separated tokens. <code>ctrl+c</code> = hotkey,
        <code>enter</code>/<code>tab</code> = key, <code>type:any text</code> = literal text.
        Tap any built-in to run it. Custom macros are saved to <code>macros.json</code>.
      </p>
    </div>
  </div>

  <div class="panel" id="settings">
    <div class="head"><h2>Settings</h2><button onclick="closePanel()">Done</button></div>
    <div class="body">
      <div class="setting">
        <label>Pointer sensitivity</label>
        <input type="range" id="sSens" min="0.1" max="5" step="0.1" value="1.2">
        <div class="val" id="sSensV">1.2</div>
      </div>
      <div class="setting">
        <label>Scroll sensitivity</label>
        <input type="range" id="sScroll" min="0.1" max="5" step="0.1" value="1.0">
        <div class="val" id="sScrollV">1.0</div>
      </div>
      <div class="setting">
        <label>Zoom sensitivity</label>
        <input type="range" id="sZoom" min="0.1" max="5" step="0.1" value="1.0">
        <div class="val" id="sZoomV">1.0</div>
      </div>
      <div class="setting"><label>Natural scroll</label><input type="checkbox" id="sNatural"></div>
      <div class="setting"><label>Natural zoom</label><input type="checkbox" id="sNatZoom"></div>
      <div class="setting"><label>Tap to click</label><input type="checkbox" id="sTap" checked></div>
      <div class="setting"><label>Two-finger tap = right-click</label><input type="checkbox" id="sTwoTap" checked></div>
    </div>
  </div>

  <div id="reconnect">
    <h2>Connection lost</h2>
    <p>Make sure the server is running, then retry.</p>
    <button id="retryBtn">Reconnect</button>
  </div>

  <div id="toast"></div>
</div>

<script>
(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const pad = $("#touchArea");          // gesture surface (left of wheel)
  const padOuter = $("#pad");           // container (holds wheel + kbFab)
  const wheel = $("#wheel");
  const connDot = $("#connDot");
  const statChip = $("#statChip");
  const reconnect = $("#reconnect");
  const mouseRow = $("#mouseRow");
  const arrowsRow = $("#arrows");
  const kbFab = $("#kbFab");
  const kbProxy = $("#kbProxy");
  const kbBar = $("#kbBar");

  const S = {
    sens: 1.2, scroll: 1.0, zoom: 1.0,
    natural: false, natZoom: false,
    tap: true, twoTap: true,
  };

  const UI_PREFS_KEY = "touchpad_ui_prefs";
  let uiPrefs = { showMouse: false, showArrows: false, showWheel: false, pinchZoom: true };
  try {
    const raw = localStorage.getItem(UI_PREFS_KEY);
    if (raw) uiPrefs = Object.assign(uiPrefs, JSON.parse(raw));
  } catch (e) {}

  function applyUiPrefs() {
    mouseRow.classList.toggle("show", !!uiPrefs.showMouse);
    arrowsRow.classList.toggle("show", !!uiPrefs.showArrows);
    wheel.classList.toggle("show", !!uiPrefs.showWheel);
    $("#tglMouse").checked = !!uiPrefs.showMouse;
    $("#tglArrows").checked = !!uiPrefs.showArrows;
    $("#tglWheel").checked = !!uiPrefs.showWheel;
    $("#tglPinch").checked = !!uiPrefs.pinchZoom;
  }
  function saveUiPrefs() {
    try { localStorage.setItem(UI_PREFS_KEY, JSON.stringify(uiPrefs)); } catch (e) {}
  }
  applyUiPrefs();

  $("#tglMouse").addEventListener("change", e => { uiPrefs.showMouse = e.target.checked; applyUiPrefs(); saveUiPrefs(); });
  $("#tglArrows").addEventListener("change", e => { uiPrefs.showArrows = e.target.checked; applyUiPrefs(); saveUiPrefs(); });
  $("#tglWheel").addEventListener("change", e => { uiPrefs.showWheel = e.target.checked; applyUiPrefs(); saveUiPrefs(); });
  $("#tglPinch").addEventListener("change", e => { uiPrefs.pinchZoom = e.target.checked; applyUiPrefs(); saveUiPrefs(); });

  // ---- WebSocket ------------------------------------------------------
  let ws = null;
  let connected = false;
  let retryTimer = null;

  function wsUrl() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    return `${proto}://${location.host}/ws`;
  }

  function connect() {
    statChip.textContent = "connecting…";
    try { ws = new WebSocket(wsUrl()); }
    catch (e) { scheduleRetry(); return; }

    ws.onopen = () => {
      connected = true;
      connDot.classList.add("on");
      statChip.textContent = "connected";
      reconnect.classList.remove("show");
      toast("Connected");
    };
    ws.onclose = () => {
      connected = false;
      connDot.classList.remove("on");
      statChip.textContent = "offline";
      reconnect.classList.add("show");
    };
    ws.onerror = () => { statChip.textContent = "error"; };
    ws.onmessage = ev => {
      try {
        const m = JSON.parse(ev.data);
        if (m.t === "macros") renderMacros(m.data);
        else if (m.t === "macro_saved") toast(m.ok ? "Macro saved" : ("Save failed: " + (m.error || "unknown")));
      } catch (e) {}
    };
  }
  function scheduleRetry() {
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, 1500);
  }
  $("#retryBtn").addEventListener("click", () => { reconnect.classList.remove("show"); connect(); });

  function send(o) {
    if (ws && ws.readyState === 1) { ws.send(JSON.stringify(o)); return true; }
    return false;
  }

  // ---- Scroll wheel strip --------------------------------------------
  // Drag up/down on the strip -> wheel scroll. Tap top/bottom endcaps ->
  // nudge one notch. Drag uses the same NOTCH accumulator as two-finger
  // scroll so it feels the same.
  (() => {
    const track = $("#wheelTrack");
    const knob = $("#wheelKnob");
    const upCap = $("#wheelUp");
    const downCap = $("#wheelDown");

    let dragging = false;
    let lastY = 0;
    let accum = 0;
    const NOTCH = 25;

    function emitScroll(dy) {
      if (dy === 0) return;
      // wheel "up" (scroll up) means positive wheel delta on Windows/mac
      send({ t: "scroll", dx: 0, dy: Math.trunc(dy) });
    }

    track.addEventListener("pointerdown", e => {
      dragging = true;
      track.setPointerCapture(e.pointerId);
      lastY = e.clientY;
      accum = 0;
      knob.style.transform = "scale(1.08)";
      e.preventDefault();
    }, { passive: false });

    track.addEventListener("pointermove", e => {
      if (!dragging) return;
      const dy = e.clientY - lastY;
      lastY = e.clientY;
      // Dragging down = scroll down (negative wheel delta)
      accum += dy;
      if (Math.abs(accum) >= NOTCH) {
        const steps = Math.trunc(accum / NOTCH);
        accum -= steps * NOTCH;
        // Screen "scroll down" = negative wheel delta
        emitScroll(-steps);
        // Move knob visually by a few px to give feedback
        const offset = Math.max(-18, Math.min(18, -dy));
        knob.style.transform = `translateY(${offset}px) scale(1.05)`;
      }
      e.preventDefault();
    }, { passive: false });

    function endDrag(e) {
      if (!dragging) return;
      dragging = false;
      knob.style.transform = "";
      e.preventDefault();
    }
    track.addEventListener("pointerup", endDrag);
    track.addEventListener("pointercancel", endDrag);
    track.addEventListener("pointerleave", endDrag);

    // Endcap taps = one notch
    upCap.addEventListener("pointerdown", e => {
      emitScroll(1);   // scroll up
      e.preventDefault();
    });
    downCap.addEventListener("pointerdown", e => {
      emitScroll(-1);  // scroll down
      e.preventDefault();
    });

    // prevent context menu on long-press
    wheel.addEventListener("contextmenu", e => e.preventDefault());
  })();

  // ---- Keyboard proxy + action bar -----------------------------------
  let kbActive = false;

  function activateKeyboard() {
    if (kbActive) return;
    kbActive = true;
    kbProxy.removeAttribute("readonly");
    kbProxy.style.pointerEvents = "auto";
    kbProxy.value = "";
    kbProxy.focus({ preventScroll: true });
    kbFab.classList.add("active");
    kbBar.classList.add("show");
  }
  function deactivateKeyboard() {
    if (!kbActive) return;
    kbActive = false;
    kbProxy.setAttribute("readonly", "");
    kbProxy.style.pointerEvents = "none";
    kbProxy.blur();
    kbFab.classList.remove("active");
    kbBar.classList.remove("show");
  }

  kbFab.addEventListener("click", e => {
    e.preventDefault();
    if (kbActive) deactivateKeyboard();
    else activateKeyboard();
  });

  kbProxy.addEventListener("blur", () => {
    if (kbActive) {
      setTimeout(() => {
        if (document.activeElement !== kbProxy && kbActive) {
          deactivateKeyboard();
        }
      }, 60);
    }
  });

  function mapSpecialKey(k) {
    switch (k) {
      case "Backspace": return "backspace";
      case "Enter":     return "enter";
      case "Tab":       return "tab";
      case "Escape":    return "esc";
      case "Delete":    return "delete";
      case "ArrowUp":   return "up";
      case "ArrowDown": return "down";
      case "ArrowLeft": return "left";
      case "ArrowRight":return "right";
      default:          return null;
    }
  }

  kbProxy.addEventListener("beforeinput", e => {
    if (!kbActive) return;
    const it = e.inputType || "";
    if (it === "insertCompositionText" || it === "deleteCompositionText") return;

    if (it === "insertText" || it === "insertReplacementText") {
      const data = e.data;
      if (data != null && data.length > 0) send({ t: "type", text: data });
      e.preventDefault();
      kbProxy.value = "";
      return;
    }
    if (it === "deleteContentBackward") {
      send({ t: "key", key: "backspace" });
      e.preventDefault(); kbProxy.value = ""; return;
    }
    if (it === "deleteContentForward") {
      send({ t: "key", key: "delete" });
      e.preventDefault(); kbProxy.value = ""; return;
    }
    if (it === "insertLineBreak" || it === "insertParagraph") {
      send({ t: "key", key: "enter" });
      e.preventDefault(); kbProxy.value = ""; return;
    }
    e.preventDefault();
    kbProxy.value = "";
  });

  let lastBackspace = 0;
  kbProxy.addEventListener("keydown", e => {
    if (!kbActive) return;
    if (e.key === "Backspace" && !e.isComposing) {
      const now = performance.now();
      if (now - lastBackspace > 30) {
        send({ t: "key", key: "backspace" });
        e.preventDefault();
      }
      lastBackspace = now;
    }
  });

  let composingText = "";
  kbProxy.addEventListener("compositionstart", () => { composingText = ""; });
  kbProxy.addEventListener("compositionupdate", e => { composingText = e.data || ""; });
  kbProxy.addEventListener("compositionend", e => {
    const text = e.data || composingText;
    if (text) send({ t: "type", text });
    composingText = "";
    kbProxy.value = "";
  });

  kbBar.querySelectorAll("button").forEach(b => {
    b.addEventListener("click", e => {
      e.preventDefault();
      if (b.classList.contains("accent")) { deactivateKeyboard(); return; }
      const hk = b.dataset.hk;
      const key = b.dataset.key;
      if (hk) send({ t: "hotkey", keys: hk.split("+") });
      else if (key) send({ t: "key", key });
      if (kbActive) {
        setTimeout(() => {
          if (kbActive) kbProxy.focus({ preventScroll: true });
        }, 20);
      }
    });
  });

  // ---- Pad gestures ---------------------------------------------------
  const pointers = new Map();
  let gesture = null;
  let lastTapT = 0, lastTapPos = null;
  let twoTapCand = false, twoTapTimer = null;
  const TAP_MS = 250, TAP_DIST = 12;
  const PINCH_RATIO_TRIGGER = 0.12;
  const SCROLL_MOVE_TRIGGER  = 14;

  function padPoint(e) {
    const r = pad.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function ripple(x, y, color) {
    const r = document.createElement("div");
    r.className = "ripple";
    r.style.left = x + "px"; r.style.top = y + "px";
    r.style.width = "34px"; r.style.height = "34px";
    if (color) r.style.borderColor = color;
    pad.appendChild(r);
    setTimeout(() => r.remove(), 500);
  }
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  pad.addEventListener("pointerdown", e => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    pad.setPointerCapture(e.pointerId);
    const p = padPoint(e);
    pointers.set(e.pointerId, {
      id: e.pointerId, sx: p.x, sy: p.y, x: p.x, y: p.y,
      t0: performance.now(), moved: false,
    });
    const hint = pad.querySelector(".hint");
    if (hint) hint.style.opacity = "0";

    if (pointers.size === 1) {
      gesture = { type: "move" };
      twoTapCand = false;
    } else if (pointers.size === 2) {
      twoTapCand = true;
      clearTimeout(twoTapTimer);
      twoTapTimer = setTimeout(() => { twoTapCand = false; }, TAP_MS + 60);
      const arr = [...pointers.values()];
      gesture = {
        type: "twofinger",
        startDist: dist(arr[0], arr[1]),
        startMidX: (arr[0].sx + arr[1].sx) / 2,
        startMidY: (arr[0].sy + arr[1].sy) / 2,
        lmX: (arr[0].x + arr[1].x) / 2,
        lmY: (arr[0].y + arr[1].y) / 2,
        mode: "unknown",
        zoomAccum: 0,
      };
    }
    e.preventDefault();
  }, { passive: false });

  let accX = 0, accY = 0, accTimer = null;
  function flushScroll() {
    const NOTCH = 25;
    if (Math.abs(accY) >= NOTCH) {
      const wy = Math.trunc(accY / NOTCH);
      if (wy) { send({ t: "scroll", dx: 0, dy: wy }); accY -= wy * NOTCH; }
    }
    if (Math.abs(accX) >= NOTCH) {
      const wx = Math.trunc(accX / NOTCH);
      if (wx) { send({ t: "scroll", dx: wx, dy: 0 }); accX -= wx * NOTCH; }
    }
    clearTimeout(accTimer);
    accTimer = setTimeout(() => { accX = 0; accY = 0; }, 180);
  }

  pad.addEventListener("pointermove", e => {
    const pt = pointers.get(e.pointerId);
    if (!pt) return;
    const p = padPoint(e);
    const dx = p.x - pt.x, dy = p.y - pt.y;
    pt.x = p.x; pt.y = p.y;
    if (Math.hypot(p.x - pt.sx, p.y - pt.sy) > TAP_DIST) pt.moved = true;

    if (pointers.size === 1 && gesture && gesture.type === "move") {
      send({ t: "move", dx: dx * S.sens, dy: dy * S.sens });
      e.preventDefault();
      return;
    }

    if (pointers.size === 2 && gesture && gesture.type === "twofinger") {
      const arr = [...pointers.values()];
      const d = dist(arr[0], arr[1]);
      const mx = (arr[0].x + arr[1].x) / 2;
      const my = (arr[0].y + arr[1].y) / 2;

      if (gesture.mode === "unknown") {
        const ratio = Math.abs(d - gesture.startDist) / Math.max(gesture.startDist, 1);
        const moved = Math.hypot(mx - gesture.startMidX, my - gesture.startMidY);
        if (ratio > PINCH_RATIO_TRIGGER && uiPrefs.pinchZoom) gesture.mode = "pinch";
        else if (moved > SCROLL_MOVE_TRIGGER) gesture.mode = "scroll";
        gesture.lmX = mx; gesture.lmY = my;
      }

      if (gesture.mode === "scroll") {
        let sdx = (mx - gesture.lmX) * S.scroll;
        let sdy = (my - gesture.lmY) * S.scroll;
        gesture.lmX = mx; gesture.lmY = my;
        if (S.natural) { sdx = -sdx; sdy = -sdy; }
        accX += sdx; accY += sdy;
        flushScroll();
      } else if (gesture.mode === "pinch") {
        const ratio = d / Math.max(gesture.lastDist || gesture.startDist, 1);
        gesture.lastDist = d;
        let steps = (ratio - 1) * 8 * S.zoom;
        if (S.natZoom) steps = -steps;
        gesture.zoomAccum += steps;
        const NOTCH = 1.0;
        if (Math.abs(gesture.zoomAccum) >= NOTCH) {
          const z = Math.trunc(gesture.zoomAccum / NOTCH);
          if (z !== 0) { send({ t: "zoom", steps: z }); gesture.zoomAccum -= z * NOTCH; }
        }
      }
      e.preventDefault();
    }
  }, { passive: false });

  function endPointer(e, cancelled) {
    const pt = pointers.get(e.pointerId);
    if (!pt) return;
    const dur = performance.now() - pt.t0;
    const moved = pt.moved;
    pointers.delete(e.pointerId);

    if (!cancelled && !moved && dur < TAP_MS) {
      if (pointers.size === 0) {
        if (S.tap) {
          ripple(pt.sx, pt.sy);
          const now = performance.now();
          const near = lastTapPos && Math.hypot(pt.sx - lastTapPos.x, pt.sy - lastTapPos.y) < 40;
          if (now - lastTapT < 320 && near) {
            send({ t: "click", button: "left", count: 2 });
            lastTapT = 0; lastTapPos = null;
          } else {
            send({ t: "click", button: "left", count: 1 });
            lastTapT = now; lastTapPos = { x: pt.sx, y: pt.sy };
          }
        }
      } else if (pointers.size === 1) {
        if (twoTapCand && S.twoTap) {
          ripple(pt.sx, pt.sy, "#7c5cff");
          send({ t: "click", button: "right", count: 1 });
          twoTapCand = false;
          clearTimeout(twoTapTimer);
        }
      }
    }

    if (pointers.size === 0) gesture = null;
    else if (pointers.size === 1) gesture = { type: "move" };
  }
  pad.addEventListener("pointerup", e => endPointer(e, false));
  pad.addEventListener("pointercancel", e => endPointer(e, true));
  pad.addEventListener("contextmenu", e => e.preventDefault());

  // ---- Buttons --------------------------------------------------------
  function bindHold(el, onDown, onUp) {
    let active = false;
    el.addEventListener("pointerdown", e => {
      active = true; el.setPointerCapture(e.pointerId); onDown();
      e.preventDefault();
    }, { passive: false });
    const up = () => { if (!active) return; active = false; onUp && onUp(); };
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("pointerleave", up);
  }
  bindHold($("#btnLeft"),
    () => send({ t: "down", button: "left" }),
    () => send({ t: "up", button: "left" }));
  $("#btnMid").addEventListener("pointerdown", e => { send({ t: "click", button: "middle", count: 1 }); e.preventDefault(); });
  $("#btnRight").addEventListener("pointerdown", e => { send({ t: "click", button: "right", count: 1 }); e.preventDefault(); });

  document.querySelectorAll("#arrows .btn").forEach(b => {
    b.addEventListener("pointerdown", e => { send({ t: "key", key: b.dataset.key }); e.preventDefault(); });
  });

  // ---- Tabs -----------------------------------------------------------
  document.querySelectorAll("nav.tabs button").forEach(b => {
    b.addEventListener("click", () => {
      const p = b.dataset.panel;
      document.querySelectorAll("nav.tabs button").forEach(x => x.classList.remove("active"));
      b.classList.add("active");
      document.querySelectorAll(".panel").forEach(x => x.classList.remove("open"));
      $("#" + p).classList.add("open");
      if (p === "macros") send({ t: "get_macros" });
    });
  });
  window.closePanel = () => {
    document.querySelectorAll(".panel").forEach(x => x.classList.remove("open"));
    document.querySelectorAll("nav.tabs button").forEach(x => x.classList.remove("active"));
  };

  // ---- Macros ---------------------------------------------------------
  function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

  function makeMacroBtn(m) {
    const d = document.createElement("button");
    d.className = "mbtn" + (m.builtin ? "" : " user");
    d.innerHTML = `<span>${esc(m.name)}</span>
                   <span class="msq">${esc(m.seq)}</span>
                   ${m.builtin ? "" : '<span class="del" title="Delete">✕</span>'}`;
    d.addEventListener("click", ev => {
      if (ev.target.classList.contains("del")) {
        ev.stopPropagation();
        send({ t: "del_macro", name: m.name });
        setTimeout(() => send({ t: "get_macros" }), 120);
        return;
      }
      send({ t: "macro", seq: m.seq });
      toast("Run: " + m.name);
    });
    return d;
  }

  function renderMacros(list) {
    const bg = $("#builtinGrid");
    const cg = $("#customGrid");
    bg.innerHTML = ""; cg.innerHTML = "";
    const builtins = (list || []).filter(m => m.builtin);
    const customs = (list || []).filter(m => !m.builtin);
    builtins.forEach(m => bg.appendChild(makeMacroBtn(m)));
    if (!customs.length) {
      cg.innerHTML = `<div style="color:var(--muted);font-size:12px;padding:4px 0;
        grid-column:1/-1;">No custom macros yet.</div>`;
    } else {
      customs.forEach(m => cg.appendChild(makeMacroBtn(m)));
    }
  }

  $("#mAdd").addEventListener("click", () => {
    const name = $("#mName").value.trim(), seq = $("#mSeq").value.trim();
    if (!name || !seq) return toast("Enter name and sequence");
    send({ t: "add_macro", name, seq });
    $("#mName").value = ""; $("#mSeq").value = "";
    setTimeout(() => send({ t: "get_macros" }), 150);
  });

  // ---- Settings -------------------------------------------------------
  $("#sSens").addEventListener("input", e => { S.sens = parseFloat(e.target.value); $("#sSensV").textContent = S.sens.toFixed(1); });
  $("#sScroll").addEventListener("input", e => { S.scroll = parseFloat(e.target.value); $("#sScrollV").textContent = S.scroll.toFixed(1); });
  $("#sZoom").addEventListener("input", e => { S.zoom = parseFloat(e.target.value); $("#sZoomV").textContent = S.zoom.toFixed(1); });
  $("#sNatural").addEventListener("change", e => S.natural = e.target.checked);
  $("#sNatZoom").addEventListener("change", e => S.natZoom = e.target.checked);
  $("#sTap").addEventListener("change", e => S.tap = e.target.checked);
  $("#sTwoTap").addEventListener("change", e => S.twoTap = e.target.checked);

  // ---- Toast ----------------------------------------------------------
  let toastTimer = null;
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 1600);
  }

  document.addEventListener("gesturestart", e => e.preventDefault());
  document.addEventListener("dblclick", e => e.preventDefault());

  connect();
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# HTTP + WS handler
# ---------------------------------------------------------------------------
CURRENT_WS = None
CURRENT_PEER = None


async def index(request):
    return web.Response(text=INDEX_HTML, content_type="text/html")


async def ws_handler(request):
    global CURRENT_WS, CURRENT_PEER
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)

    peer = request.remote
    if CURRENT_WS and not CURRENT_WS.closed:
        old_peer = CURRENT_PEER
        try:
            await CURRENT_WS.close(code=1000, message=b"replaced")
        except Exception:
            pass
        print(f"[~] Replacing old connection from {old_peer}")

    CURRENT_WS = ws
    CURRENT_PEER = peer
    print(f"[+] Phone connected: {peer}")

    async def send_macros():
        await ws.send_str(json.dumps({"t": "macros", "data": all_macros()}))

    async def send_saved(ok, error=None):
        await ws.send_str(json.dumps({"t": "macro_saved", "ok": ok, "error": error}))

    try:
        async for wmsg in ws:
            if wmsg.type != WSMsgType.TEXT:
                continue
            try:
                msg = json.loads(wmsg.data)
            except Exception:
                continue
            t = msg.get("t")
            if t == "move":
                move_rel(msg.get("dx", 0), msg.get("dy", 0))
            elif t == "click":
                click(msg.get("button", "left"), int(msg.get("count", 1)))
            elif t == "down":
                press_btn(msg.get("button", "left"))
            elif t == "up":
                release_btn(msg.get("button", "left"))
            elif t == "scroll":
                scroll(msg.get("dx", 0), msg.get("dy", 0))
            elif t == "zoom":
                zoom(msg.get("steps", 0))
            elif t == "type":
                type_text(msg.get("text", ""))
            elif t == "key":
                press_key(msg.get("key"))
            elif t == "hotkey":
                keys = msg.get("keys") or []
                if keys:
                    hotkey(*keys)
            elif t == "get_macros":
                await send_macros()
            elif t == "add_macro":
                name = (msg.get("name") or "").strip()
                seq = (msg.get("seq") or "").strip()
                if name and seq:
                    USER_MACROS[name] = seq
                    ok, err = save_user_macros()
                    await send_saved(ok, err)
                    await send_macros()
                else:
                    await send_saved(False, "empty name or sequence")
            elif t == "del_macro":
                name = msg.get("name") or ""
                if name in USER_MACROS:
                    del USER_MACROS[name]
                    ok, err = save_user_macros()
                    await send_saved(ok, err)
                    await send_macros()
                else:
                    await send_saved(False, "built-in macros cannot be deleted")
            elif t == "macro":
                seq = msg.get("seq", "")
                try:
                    loop = asyncio.get_event_loop()
                    await loop.run_in_executor(None, run_macro, seq)
                except Exception as e:
                    print(f"[!] Macro error: {e}")
    except asyncio.CancelledError:
        pass
    finally:
        if CURRENT_WS is ws:
            CURRENT_WS = None
            CURRENT_PEER = None
        print(f"[-] Phone disconnected: {peer}")
    return ws


# ---------------------------------------------------------------------------
# IP detection
# ---------------------------------------------------------------------------
def local_ips():
    found = {}

    def add(ip, label):
        if ip and ":" not in ip and not ip.startswith("127.") and ip not in found:
            found[ip] = label

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        add(s.getsockname()[0], "LAN / hotspot (recommended)")
        s.close()
    except Exception:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ":" in ip or ip.startswith("127."):
                continue
            if ip.startswith("100."):
                label = "Tailscale / VPN"
            elif ip.startswith("192.168.56."):
                label = "VirtualBox host-only"
            elif ip.startswith("172.") and ip.split(".")[1].isdigit():
                second = int(ip.split(".")[1])
                if 16 <= second <= 31:
                    label = "Docker / WSL / Hyper-V"
                else:
                    label = "network"
            elif ip.startswith("169.254."):
                label = "link-local (usually ignore)"
            else:
                label = "network"
            add(ip, label)
    except Exception:
        pass

    return sorted(found.items(), key=lambda kv: (0 if "recommended" in kv[1] else 1, kv[0]))


def make_app():
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    init_input()

    ips = local_ips()
    print("\n" + "=" * 64)
    print("  Touchpad Server")
    print("=" * 64)
    print("  Open one of these on your phone's browser:")
    for ip, label in ips:
        marker = ">>>" if "recommended" in label else "   "
        print(f"  {marker} http://{ip}:{args.port:<5}  ({label})")
    print(f"  >>> http://127.0.0.1:{args.port:<5}        (this PC only)")
    print("=" * 64)
    print(f"  Built-in macros : {len(BUILTIN_MACROS)}")
    print(f"  Custom macros   : {len(USER_MACROS)}  (saved in {MACRO_FILE.name})")
    print("=" * 64 + "\n")
    if not PINPUT:
        print("  ! pynput not installed — dry run mode")
        print("  ! install with:  pip install pynput\n")

    try:
        web.run_app(make_app(), host=args.host, port=args.port,
                    print=None, handle_signals=True)
    except KeyboardInterrupt:
        print("\n[!] Shutting down (Ctrl+C)…")
    finally:
        print("Goodbye.")


if __name__ == "__main__":
    main()