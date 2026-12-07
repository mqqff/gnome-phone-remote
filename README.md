# GNOME Phone Remote

Control a computer running GNOME from your phone's browser. The [online panel](https://mqqff.github.io/gnome-phone-remote/) lets you choose Wi-Fi or Bluetooth.

| Computer pairing page | Phone controller |
| --- | --- |
| <img src="docs/screenshots/computer-pairing.png" width="480" alt="Pairing page with a QR code and a button to generate a new one"> | <img src="docs/screenshots/phone-controller.png" width="230" alt="Phone controller with keyboard, audio, brightness, and mouse controls"> |

## Requirements

- A computer running GNOME on Wayland.
- Python 3.12 or later with PyGObject, the GNOME desktop portal, WirePlumber (`wpctl`), `libqrencode`, and the `ip` command.
- For Wi-Fi, a phone with a QR-capable camera and a browser on the same IPv4 Wi-Fi network.
- For Bluetooth, BlueZ and a Bluetooth Low Energy adapter that supports advertising on the computer, plus Chrome on Android.

Install the Fedora packages if they are missing.

```sh
sudo dnf install git python3 python3-gobject-base xdg-desktop-portal-gnome \
  wireplumber qrencode-libs iproute
```

## Wi-Fi

Open a terminal in your GNOME desktop session and run the controller as your regular user.

```sh
git clone https://github.com/mqqff/gnome-phone-remote.git
cd gnome-phone-remote
/usr/bin/python3 controller.py
```

1. Approve keyboard and mouse access in the GNOME dialog.
2. Look for **Pair your phone** in the browser on your computer. If the page does not open, use the link in the terminal.
3. Scan the QR code with your phone's camera and open the link it shows. The controls appear as soon as pairing succeeds.

Each QR code works once and expires after five minutes. You can also enter the 6-digit code from the computer. Choose **New QR code** to pair another browser or **Revoke access** to disconnect the paired phone. If GNOME ends the input session, choose **Request access**. Press Ctrl+C in the terminal to stop the controller.

## Direct Bluetooth

Turn on Bluetooth on both devices and start the controller with Bluetooth enabled. With Wi-Fi connected, this command starts both modes so you can switch from the phone.

```sh
/usr/bin/python3 controller.py --bluetooth
```

1. Approve keyboard and mouse access in the GNOME dialog on the computer.
2. Open the [online panel](https://mqqff.github.io/gnome-phone-remote/) in Chrome on Android and select **Bluetooth**.
3. Tap **Connect via Bluetooth**, choose **GNOME RC**, and confirm the Bluetooth pairing prompt if it appears.
4. On the computer's pairing page, choose **Allow phone**. The controller remembers that phone for future connections.

Chrome loads the panel over HTTPS. The controls travel over encrypted Bluetooth after pairing. Use **Revoke Bluetooth access** on the computer to remove the approved phone. [Chrome Web Bluetooth requirements](https://developer.chrome.com/docs/capabilities/bluetooth)

Use the **Wi-Fi** and **Bluetooth** buttons at the top of the phone panel to switch. Scan the Wi-Fi QR once when pairing over Wi-Fi. Your browser can reopen the Wi-Fi address after switching to Bluetooth.

## Controls

| Control | What it does |
| --- | --- |
| Trackpad and clicks | Swipe to move the pointer. Use the separate left and right mouse buttons to click. |
| Keyboard | Send arrow keys, Space, or Enter to the focused app. Hold an arrow to repeat it. |
| App and window switching | `Alt+Tab` switches apps. `` Alt+` `` switches windows within the same app. |
| Audio | Adjust the current default output or toggle mute. Hold either volume button to repeat it. |
| Playback | Play/pause, next, and previous for the last MPRIS player to play media. Pausing it keeps it selected. |
| Brightness | Dim or brighten the built-in computer display. |

Playback controls require a compatible player. If several players were open when the service started, start playback in the one you want to control. [MPRIS specification](https://specifications.freedesktop.org/mpris/latest/)

## Network and session limits

- Wi-Fi mode uses plain HTTP on TCP port `8765`. Use trusted Wi-Fi and keep the port off the internet. If the phone cannot reach the computer, check its firewall and whether Wi-Fi client isolation is enabled.
- The pairing page runs only on the computer. One phone browser can have access at a time.
- The computer must be unlocked to accept commands. Use the computer display to see the result of each action.
- Keyboard shortcuts and brightness control depend on GNOME. Touch gestures are limited to moving the pointer and tapping the mouse buttons.

## Tested on

- **Fedora Workstation 45, GNOME 51.1 on Wayland, Python 3.15.2.** Live checks covered keyboard input, both window-switching shortcuts, pointer movement, left click, volume, and the built-in backlight.
- **Chrome touch emulation.** Checked QR decoding and automatic pairing, all 18 buttons including right click, hold-to-repeat, and the layout at 320 px and 375 px plus landscape.
- **Chrome on Android over Bluetooth.** A physical phone paired with the Fedora computer and sent input through the published HTTPS panel.
- **D-Bus test players.** Checked playback commands, selection of the most recently playing player, and what happens when it closes. The Python tests also cover pairing, revocation, and commands rejected while locked.

Camera-based QR scanning on a physical phone and other desktop environments have yet to be tested.

```sh
/usr/bin/python3 -m unittest -v
```

## License

[MIT](LICENSE)
