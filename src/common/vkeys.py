"""A module for simulating low-level keyboard and mouse key presses."""

import ctypes
import time
import win32con
import win32api
from src.common import config, hooks, log, utils
from ctypes import wintypes
from random import gauss, random

import atexit
import threading

# Address of the usb_loopback HID server (the device plugged into the game PC)
HOST = "192.168.1.132"
PORT = 9999

KEY_PRESS_DEVIATION_PERCENTAGE = 15

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MAPVK_VK_TO_VSC = 0

# https://docs.microsoft.com/en-us/windows/win32/inputdev/virtual-key-codes?redirectedfrom=MSDN
KEY_MAP = {
    "left": 0x25,  # Arrow keys
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "backspace": 0x08,  # Special keys
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "caps lock": 0x14,
    "esc": 0x1B,
    "space": 0x20,
    "page up": 0x21,
    "page down": 0x22,
    "end": 0x23,
    "home": 0x24,
    "insert": 0x2D,
    "delete": 0x2E,
    "0": 0x30,  # Numbers
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
    "4": 0x34,
    "5": 0x35,
    "6": 0x36,
    "7": 0x37,
    "8": 0x38,
    "9": 0x39,
    "a": 0x41,  # Letters
    "b": 0x42,
    "c": 0x43,
    "d": 0x44,
    "e": 0x45,
    "f": 0x46,
    "g": 0x47,
    "h": 0x48,
    "i": 0x49,
    "j": 0x4A,
    "k": 0x4B,
    "l": 0x4C,
    "m": 0x4D,
    "n": 0x4E,
    "o": 0x4F,
    "p": 0x50,
    "q": 0x51,
    "r": 0x52,
    "s": 0x53,
    "t": 0x54,
    "u": 0x55,
    "v": 0x56,
    "w": 0x57,
    "x": 0x58,
    "y": 0x59,
    "z": 0x5A,
    "f1": 0x70,  # Functional keys
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "num lock": 0x90,
    "scroll lock": 0x91,
    ";": 0xBA,  # Special characters
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}


#################################
#     C Struct Definitions      #
#################################
wintypes.ULONG_PTR = wintypes.WPARAM


class KeyboardInput(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", wintypes.ULONG_PTR),
    )

    def __init__(self, *args, **kwargs):
        super(KeyboardInput, self).__init__(*args, **kwargs)
        if not self.dwFlags & KEYEVENTF_UNICODE:
            self.wScan = user32.MapVirtualKeyExW(self.wVk, MAPVK_VK_TO_VSC, 0)


class MouseInput(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", wintypes.ULONG_PTR),
    )


class HardwareInput(ctypes.Structure):
    _fields_ = (
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    )


class Input(ctypes.Structure):
    class _Input(ctypes.Union):
        _fields_ = (("ki", KeyboardInput), ("mi", MouseInput), ("hi", HardwareInput))

    _anonymous_ = ("_input",)
    _fields_ = (("type", wintypes.DWORD), ("_input", _Input))


LPINPUT = ctypes.POINTER(Input)


def err_check(result, _, args):
    if result == 0:
        raise ctypes.WinError(ctypes.get_last_error())
    else:
        return args


user32.SendInput.errcheck = err_check
user32.SendInput.argtypes = (wintypes.UINT, LPINPUT, ctypes.c_int)


#################################
#        Input Backends         #
#################################
class SendInputBackend:
    """Sends input with the Windows SendInput API on this PC (the default)."""

    name = "local"

    def key_down(self, key):
        x = Input(type=INPUT_KEYBOARD, ki=KeyboardInput(wVk=KEY_MAP[key]))
        user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))

    def key_up(self, key):
        x = Input(
            type=INPUT_KEYBOARD,
            ki=KeyboardInput(wVk=KEY_MAP[key], dwFlags=KEYEVENTF_KEYUP),
        )
        user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))

    def move_mouse(self, position):
        win32api.SetCursorPos(position)

    def click(self, position, button):
        if button == "left":
            down_event, up_event = (
                win32con.MOUSEEVENTF_LEFTDOWN,
                win32con.MOUSEEVENTF_LEFTUP,
            )
        else:
            down_event, up_event = (
                win32con.MOUSEEVENTF_RIGHTDOWN,
                win32con.MOUSEEVENTF_RIGHTUP,
            )
        win32api.SetCursorPos(position)
        win32api.mouse_event(down_event, position[0], position[1], 0, 0)
        win32api.mouse_event(up_event, position[0], position[1], 0, 0)

    def release_all(self):
        for key in list(_held):
            self.key_up(key)


class SocketBackend:
    """Sends input as USB HID reports through usb_loopback's socket senders."""

    name = "socket"
    BUTTONS = {"left": 1, "right": 2}

    def __init__(self, host=HOST, port=PORT):
        from usb_loopback.client.io_interface import (
            SocketKeySender,
            SocketMouseSender,
            VK_TO_HID,
        )

        self.hid_map = {
            key: VK_TO_HID[vk] for key, vk in KEY_MAP.items() if vk in VK_TO_HID
        }
        missing = sorted(set(KEY_MAP) - set(self.hid_map))
        if missing:
            print(
                f"[!] These keys have no USB HID code and will be ignored: {', '.join(missing)}"
            )
        self.keys = SocketKeySender(host, port)
        self.mouse = SocketMouseSender(host, port)
        self.pressed = []
        self.lock = threading.Lock()

    def _send_pressed(self):
        if self.pressed:
            self.keys.send_key_combination(list(self.pressed))
        else:
            self.keys.release_all_keys()

    def key_down(self, key):
        code = self.hid_map.get(key)
        if code is None:
            print(f"[!] Key '{key}' has no USB HID code, ignored")
            return
        with self.lock:
            if code not in self.pressed:
                self.pressed.append(code)
                self._send_pressed()

    def key_up(self, key):
        code = self.hid_map.get(key)
        if code is None:
            return
        with self.lock:
            if code in self.pressed:
                self.pressed.remove(code)
                self._send_pressed()

    def move_mouse(self, position):
        self.mouse.move_mouse_absolute(*position)

    def click(self, position, button):
        # Absolute move, short settle, then press, 0.1 s, release, like cube's click_at.
        # usb_loopback's click_button sends its press and release reports with position
        # (0, 0), and an absolute mouse goes where its reports say, so the click would land
        # in the top-left corner of the screen. Send them as absolute moves to POSITION.
        x, y = position
        code = self.BUTTONS[button]
        self.mouse.move_mouse_absolute(x, y)
        time.sleep(0.15)
        self.mouse.pressed_buttons.add(code)
        self.mouse.move_mouse_absolute(x, y)
        time.sleep(0.1)
        self.mouse.pressed_buttons.discard(code)
        self.mouse.move_mouse_absolute(x, y)

    def release_all(self):
        with self.lock:
            self.pressed.clear()
            self.keys.release_all_keys()

    def ping(self):
        """Returns whether the HID server accepted a connection."""

        return self.keys.sender.socket is not None


class DryRunBackend:
    """Sends nothing; records every event. Used by tests, the simulator and --dry-run."""

    name = "dry-run"

    def __init__(self, verbose=False, listener=None):
        self.events = []
        self.verbose = verbose
        self.listener = listener  # Optional callable(event, args), e.g. a simulator

    def _record(self, event, *args):
        self.events.append((time.time(), event) + args)
        if self.verbose:
            print(f"[dry-run] {event} {args}")
        if self.listener:
            self.listener(event, args)

    def key_down(self, key):
        self._record("down", key)

    def key_up(self, key):
        self._record("up", key)

    def move_mouse(self, position):
        self._record("move", tuple(position))

    def click(self, position, button):
        self._record("click", tuple(position), button)

    def release_all(self):
        self._record("release_all")


_backend = SendInputBackend()
_held = set()  # Key names currently held down through this module
_facing = None  # The arrow key that turned the character last, or None if unknown


def dump_command(name):
    """Tells the test programs that the command NAME, or one step of a move, starts."""

    hooks.emit("command", name=name)


def dump_note(text):
    """Tells the test programs a remark about the current command."""

    hooks.emit("note", text=text)


def _dump(key, action):
    """Logs a key that was just pressed (+) or released (-), and tells the test programs."""

    hooks.emit("key", key=key, down=action == "+")
    log.key(key, action)


def set_backend(backend):
    """Switches where input goes. Releases anything held on the old backend first."""

    global _backend
    release_all()
    _backend = backend
    print(f"[~] Input backend: {backend.name}")
    return backend


def get_backend():
    return _backend


def use_socket(host=HOST, port=PORT):
    """Route keyboard and mouse input through usb_loopback (--2pc)."""

    global HOST, PORT
    HOST, PORT = host, port
    return set_backend(SocketBackend(host, port))


def enable_two_pc(host=HOST, port=PORT):
    """Old name for use_socket."""

    return use_socket(host, port)


def release_all():
    """Releases every held key. Safe to call at any time, including at exit."""

    global _facing
    try:
        _backend.release_all()
    except Exception as e:
        print(f"[!] Could not release keys: {e}")
    for key in list(_held):
        _dump(key, "-")
    _held.clear()
    _facing = None  # The user may turn the character meanwhile


atexit.register(release_all)


def is_held(key):
    """Returns whether KEY is held down through this module."""

    return key in _held


def facing():
    """Returns whether the character faces 'left' or 'right', or None if that is not known."""

    return _facing


#################################
#           Functions           #
#################################
@utils.run_if_enabled
def key_down(key):
    """
    Simulates a key-down action. Can be cancelled by Bot.toggle_enabled.
    :param key:     The key to press.
    :return:        None
    """

    key = key.lower()
    if key not in KEY_MAP.keys():
        print(f"Invalid keyboard input: '{key}'.")
        return
    global _facing
    if key in ("left", "right"):
        _facing = key
    repeated = key in _held
    _held.add(key)
    _backend.key_down(key)
    if not repeated:
        _dump(key, "+")


def key_up(key):
    """
    Simulates a key-up action. Cannot be cancelled by Bot.toggle_enabled.
    This is to ensure no keys are left in the 'down' state when the program pauses.
    :param key:     The key to press.
    :return:        None
    """

    key = key.lower()
    if key not in KEY_MAP.keys():
        print(f"Invalid keyboard input: '{key}'.")
        return
    held = key in _held
    _held.discard(key)
    _backend.key_up(key)
    if held:
        _dump(key, "-")


@utils.run_if_enabled
def press(key, n, down_time=0.05, up_time=0.1):
    """
    Presses KEY N times, holding it for DOWN_TIME seconds, and releasing for UP_TIME seconds.
    :param key:         The keyboard input to press.
    :param n:           Number of times to press KEY.
    :param down_time:   Duration of down-press (in seconds).
    :param up_time:     Duration of release (in seconds).
    :return:            None
    """

    for _ in range(n):
        key_down(key)
        time.sleep(
            down_time + gauss(0, down_time * (KEY_PRESS_DEVIATION_PERCENTAGE / 100))
        )
        key_up(key)
        time.sleep(up_time + gauss(0, up_time * (KEY_PRESS_DEVIATION_PERCENTAGE / 100)))


@utils.run_if_enabled
def move_mouse(position):
    """
    Moves the mouse cursor to POSITION without clicking.
    :param position:    The (x, y) screen position to move to.
    :return:            None
    """

    _backend.move_mouse(position)


@utils.run_if_enabled
def click(position, button="left"):
    """
    Simulate a mouse click with BUTTON at POSITION.
    :param position:    The (x, y) screen position at which to click.
    :param button:      Either the left or right mouse button.
    :return:            None
    """

    if button not in ["left", "right"]:
        print(f"'{button}' is not a valid mouse button.")
        return
    _backend.click(position, button)
