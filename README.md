# GNOME Phone Remote

Use your phone as a remote for a GNOME laptop on the same Wi-Fi network. Run the controller on the laptop, scan its QR code, and use your phone's browser to move the cursor, switch apps, or adjust playback.

| Laptop pairing page | Phone controller |
| --- | --- |
| <img src="docs/screenshots/laptop-pairing.png" width="480" alt="Pairing page with a QR code and a button to generate a new one"> | <img src="docs/screenshots/phone-controller.png" width="230" alt="Phone controller with keyboard, audio, brightness, and mouse controls"> |

The interface is currently in Indonesian. The QR code in the screenshot belongs to a test session.

## Requirements

- A laptop running GNOME on Wayland. Fedora Workstation 45 is the tested host.
- Python 3.12 or later with PyGObject, the GNOME desktop portal, WirePlumber (`wpctl`), `libqrencode`, and the `ip` command.
- A phone with a QR-capable camera and a browser. Connect both devices to the same IPv4 Wi-Fi network.

Install the Fedora packages if they are missing.

```sh
sudo dnf install git python3 python3-gobject-base xdg-desktop-portal-gnome \
  wireplumber qrencode-libs iproute
```

## Run and pair

Open a terminal in your GNOME desktop session and run the controller as your regular user.

```sh
git clone https://github.com/mqqff/gnome-phone-remote.git
cd gnome-phone-remote
/usr/bin/python3 controller.py
```

1. Approve keyboard and mouse access in the GNOME dialog.
2. Open **Pairing HP** in your laptop browser. The controller opens it at startup and prints a local link in the terminal if you need to open it again.
3. Scan the QR code with your phone's camera and open the link it shows. The controls appear as soon as pairing succeeds.

Each QR code works once and expires after five minutes. The paired browser remembers its access for that laptop address, so you can bookmark the controller page. Use **Buat QR baru** to pair another browser or **Cabut izin HP** to revoke access. If GNOME ends the input session, use **Minta izin** to request it again. Press Ctrl+C in the terminal to stop the controller.

## Controls

| Control | What it does |
| --- | --- |
| Trackpad and clicks | Swipe to move the pointer. Use the separate left and right mouse buttons to click. |
| Keyboard | Send arrow keys, Space, or Enter to the focused app. Hold an arrow to repeat it. |
| App and window switching | `Alt+Tab` switches apps. `` Alt+` `` switches windows within the same app. |
| Audio | Adjust the current default output or toggle mute. Hold either volume button to repeat it. |
| Playback | Play/pause, next, and previous for the last MPRIS player to play media. Pausing it keeps it selected. |
| Brightness | Dim or brighten the built-in laptop display. |

Playback controls require a compatible player. If several players were open when the service started, start playback in the one you want to control. [MPRIS specification](https://specifications.freedesktop.org/mpris/latest/)

## Network and session limits

- The phone connects over plain HTTP on TCP port `8765`. Use trusted Wi-Fi and keep the port off the internet. If the phone cannot reach the laptop, check the host firewall and whether the Wi-Fi network isolates clients.
- The pairing page runs only on the laptop. One phone browser can have access at a time.
- The laptop must be unlocked to accept commands. Use the laptop display to see the result of each action.
- Keyboard shortcuts and brightness control depend on GNOME. Touch gestures are limited to moving the pointer and tapping the mouse buttons.

## Tested on

- **Fedora Workstation 45, GNOME 51.1 on Wayland, Python 3.15.2.** Live checks covered keyboard input, both window-switching shortcuts, pointer movement, left click, volume, and the built-in backlight.
- **Chrome touch emulation.** Checked QR decoding and automatic pairing, all 18 buttons including right click, hold-to-repeat, and the layout at 320 px and 375 px plus landscape.
- **D-Bus test players.** Checked playback commands, selection of the most recently playing player, and what happens when it closes. The Python tests also cover pairing, revocation, and commands rejected while locked.

Physical phone cameras and other desktop environments have yet to be tested.

```sh
/usr/bin/python3 -m unittest -v
```

## License

[MIT](LICENSE)
