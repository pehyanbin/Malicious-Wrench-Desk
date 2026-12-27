# WrenchDesk

Remote desktop: screen view, mouse, keyboard, clipboard text, file send (viewer to host).
Traffic is end-to-end encrypted between host and viewer; the relay only forwards it.

## Setup (Windows 11, Python 3.11+)

    py -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt

## Run

    python relay.py                      (on a machine both sides can reach, TCP 5800)
    python host.py <relay-address>       (machine to be controlled)
    python viewer.py <relay-address> <ID>

The host uses a fixed ID (config.FIXED_ID, default 481516234) and has a Disconnect button.
There is no password and no connection prompt; any viewer with the ID connects directly.
Received files go to Downloads\WrenchDesk. Running host.py with python.exe relaunches
itself under pythonw.exe with no console window.

To start the host automatically at Windows logon:

    python install_startup.py <relay-address>

Remove it with:

    python install_startup.py --remove

## Limits

Streams up to 1920x1080 with a 60 FPS cap. F11 toggles fullscreen. Primary monitor only, no audio, no UAC or lock screen control, one viewer per host.
