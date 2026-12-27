"""Register or remove the WrenchDesk host in the current user's Windows startup."""
import argparse
import sys
from pathlib import Path

import config

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "WrenchDeskHost"


def pythonw_for(exe):
    exe = Path(exe).resolve()
    if exe.name.lower() == "pythonw.exe":
        return exe
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def install(relay, port):
    import winreg

    host = Path(__file__).resolve().parent / "host.py"
    interpreter = pythonw_for(sys.executable)
    command = f'"{interpreter}" "{host}" "{relay}" --port {port}'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
    return command


def remove():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
        return True
    except FileNotFoundError:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("relay", nargs="?")
    ap.add_argument("--port", type=int, default=config.RELAY_PORT)
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args()
    if args.remove:
        print("removed" if remove() else "not installed")
        return
    if not args.relay:
        ap.error("relay address is required to install")
    print(f"installed: {install(args.relay, args.port)}")


if __name__ == "__main__":
    main()
