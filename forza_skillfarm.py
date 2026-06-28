"""
Forza Horizon - skill point farm helper  (image-matching version)
=================================================================

Every frame it scans the live screen for THREE template images and presses a key
when one is found on screen. No OCR, no Tesseract.

    xrestart.png       found on screen ->  presses  X
    restartevent.png   found on screen ->  presses ENTER
    startracevent.png  found on screen ->  presses ENTER
    (nothing found)                     ->  holds W to drive

The templates were captured on a 4K (3840-wide) screen. The script downscales the
live frame to a fixed width and sweeps a range of template sizes (multi-scale
matching), so it still matches at 1440p, 1080p, etc.

PUT THE THREE .png FILES IN THE SAME FOLDER AS THIS SCRIPT.

Hotkeys (work even while the game has focus):
        F8 = start/stop toggle      F9 = quit

Windows only. Run as Administrator. Use Borderless / Windowed display mode.
"""

import os
import time
import ctypes
from ctypes import wintypes

import numpy as np
import cv2
import mss
import keyboard

# ===================== CONFIG (tune if needed) =====================
TOGGLE_KEY = "f8"
QUIT_KEY   = "f9"
MONITOR_INDEX = 1            # 1 = primary monitor. Use 2 if game is on a 2nd screen.

TEMPLATE_SOURCE_W = 3840     # width of the screen the templates were captured on (4K)
FRAME_W = 1600              # live frame is downscaled to this width before matching
MATCH_THRESHOLD = 0.70       # 0..1. Raise if it false-triggers, lower if it misses.
SCALE_MIN, SCALE_MAX, SCALE_STEPS = 0.6, 1.4, 9   # size-tolerance sweep around expected

PRESS_DEBOUNCE = 0.7         # min seconds between key presses (scanning never pauses)
LOOP_DELAY = 0.02
DEBUG = True                # prints per-template match scores each frame
# ===================================================================

# Hardware scan codes (set 1)
SC_W, SC_ENTER, SC_X = 0x11, 0x1C, 0x2D

# template file  ->  (label, key to press)
TEMPLATE_KEYS = {
    "xrestart.png":      ("X_RESTART",  SC_X),
    "restartevent.png":  ("RESTART",    SC_ENTER),
    "startracevent.png": ("STARTRACE",  SC_ENTER),
}

# ---------- SendInput keyboard via ctypes (scan codes) ----------
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP    = 0x0002
INPUT_KEYBOARD     = 1
ULONG_PTR = wintypes.WPARAM


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]


_SendInput = ctypes.windll.user32.SendInput
_SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_SendInput.restype = wintypes.UINT


def _key(scan, up):
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD,
                u=_INPUTunion(ki=KEYBDINPUT(0, scan, flags, 0, 0)))
    _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def key_down(scan): _key(scan, False)
def key_up(scan):   _key(scan, True)


def tap(scan, hold=0.06):
    key_down(scan)
    time.sleep(hold)
    key_up(scan)


# ---------- state ----------
enabled = False
quitting = False
w_is_down = False


def set_w(down):
    global w_is_down
    if down and not w_is_down:
        key_down(SC_W); w_is_down = True
    elif not down and w_is_down:
        key_up(SC_W); w_is_down = False


def toggle():
    global enabled
    enabled = not enabled
    if not enabled:
        set_w(False)
    print(f"[BOT] {'ON' if enabled else 'OFF'}")


def request_quit():
    global quitting
    quitting = True


# ---------- load templates ----------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
templates = []   # (label, key, gray_image, expected_width_in_frame)
for fname, (label, key) in TEMPLATE_KEYS.items():
    path = os.path.join(SCRIPT_DIR, fname)
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        print(f"!! MISSING TEMPLATE: {path}")
        continue
    expected_w = img.shape[1] * FRAME_W / TEMPLATE_SOURCE_W
    templates.append((label, key, img, expected_w))

if not templates:
    raise SystemExit("No templates loaded. Put the .png files next to this script.")


def best_score(frame_gray, templ, expected_w):
    """Highest normalized-correlation score for this template across the size sweep."""
    best = 0.0
    fh, fw = frame_gray.shape[:2]
    for s in np.linspace(SCALE_MIN, SCALE_MAX, SCALE_STEPS):
        tw = max(8, int(expected_w * s))
        th = max(8, int(templ.shape[0] * (tw / templ.shape[1])))
        if tw >= fw or th >= fh:
            continue
        rt = cv2.resize(templ, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(frame_gray, rt, cv2.TM_CCOEFF_NORMED)
        _, mx, _, _ = cv2.minMaxLoc(res)
        if mx > best:
            best = mx
    return best


def detect(frame_bgr):
    scale = FRAME_W / frame_bgr.shape[1]
    small = cv2.resize(frame_bgr, (FRAME_W, int(frame_bgr.shape[0] * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

    scores = [(label, key, best_score(gray, templ, ew))
              for (label, key, templ, ew) in templates]
    label, key, score = max(scores, key=lambda r: r[2])
    if score >= MATCH_THRESHOLD:
        return label, key, scores
    return "DRIVE", None, scores


def main():
    keyboard.add_hotkey(TOGGLE_KEY, toggle)
    keyboard.add_hotkey(QUIT_KEY, request_quit)
    print(f"Loaded {len(templates)} templates. {TOGGLE_KEY.upper()} = start/stop, {QUIT_KEY.upper()} = quit")

    last_press = 0.0
    with mss.mss() as sct:
        mon = sct.monitors[MONITOR_INDEX]
        while not quitting:
            if not enabled:
                set_w(False)
                time.sleep(0.1)
                continue
            try:
                frame = np.array(sct.grab(mon))[:, :, :3]   # BGRA -> BGR
                state, key, scores = detect(frame)

                if DEBUG:
                    s = "  ".join(f"{lbl}={sc:.2f}" for lbl, _, sc in scores)
                    print(f"{state:<10} | {s}")

                if state == "DRIVE":
                    set_w(True)
                else:
                    set_w(False)
                    now = time.time()
                    if now - last_press >= PRESS_DEBOUNCE:
                        tap(key)
                        last_press = now
            except Exception as e:
                print("loop error:", e)
            time.sleep(LOOP_DELAY)

    set_w(False)
    print("Stopped.")


if __name__ == "__main__":
    try:
        main()
    finally:
        set_w(False)
