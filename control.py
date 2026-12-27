"""Injects viewer input on the host and remembers what is held down."""
import sys

from pynput import keyboard, mouse

SPECIAL = {
    "Return": "enter", "BackSpace": "backspace", "Tab": "tab", "Escape": "esc",
    "space": "space", "Delete": "delete", "Insert": "insert", "Home": "home",
    "End": "end", "Prior": "page_up", "Next": "page_down", "Left": "left",
    "Right": "right", "Up": "up", "Down": "down", "Shift_L": "shift",
    "Shift_R": "shift_r", "Control_L": "ctrl", "Control_R": "ctrl_r",
    "Alt_L": "alt", "Alt_R": "alt_r", "Caps_Lock": "caps_lock",
    "Super_L": "cmd", "Super_R": "cmd_r", "Win_L": "cmd", "Win_R": "cmd_r",
    **{f"F{i}": f"f{i}" for i in range(1, 13)},
}
BUTTONS = {1: "left", 2: "middle", 3: "right"}


class Controller:
    def __init__(self):
        self.mouse = mouse.Controller()
        self.keys = keyboard.Controller()
        self.held_keys = {}
        self.held_buttons = set()

    def _resolve(self, msg):
        if sys.platform == "win32" and msg.get("vk"):
            return keyboard.KeyCode.from_vk(int(msg["vk"]))
        name = str(msg.get("sym", ""))
        if name in SPECIAL:
            return getattr(keyboard.Key, SPECIAL[name])
        text = name if len(name) == 1 else str(msg.get("char", ""))
        return text if len(text) == 1 and text.isprintable() else None

    def apply(self, msg, monitor):
        kind = msg.get("t")
        if kind in ("move", "button", "scroll"):
            x = min(max(float(msg["x"]), 0.0), 1.0)
            y = min(max(float(msg["y"]), 0.0), 1.0)
            self.mouse.position = (
                monitor["left"] + round(x * (monitor["width"] - 1)),
                monitor["top"] + round(y * (monitor["height"] - 1)),
            )
        if kind == "button" and msg.get("b") in BUTTONS:
            button = getattr(mouse.Button, BUTTONS[msg["b"]])
            if msg["down"]:
                self.mouse.press(button)
                self.held_buttons.add(button)
            else:
                self.mouse.release(button)
                self.held_buttons.discard(button)
        elif kind == "scroll":
            self.mouse.scroll(0, max(-10, min(10, int(msg["dy"]))))
        elif kind == "key":
            ident = str(msg.get("code"))
            if msg["down"]:
                key = self._resolve(msg)
                if key is not None:
                    self.keys.press(key)
                    self.held_keys[ident] = key
            elif ident in self.held_keys:
                self.keys.release(self.held_keys.pop(ident))
        elif kind == "release_all":
            self.release_all()

    def release_all(self):
        for key in self.held_keys.values():
            self.keys.release(key)
        for button in self.held_buttons:
            self.mouse.release(button)
        self.held_keys.clear()
        self.held_buttons.clear()
