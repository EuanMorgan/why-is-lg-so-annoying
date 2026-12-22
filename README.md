# Why is LG so annoying

Because LG is ridiculously annoying. Changing the brightness on my LG TV takes about a thousand clicks and a loading screen, and the setting is buried in the advanced settings.

So a Raspberry Pi Pico W does it for me. It talks to the TV over wifi, and I can control it in three ways:

- **Alexa.** The Pico pretends to be a Philips Hue bridge, so Alexa finds two lights called "Night mode" and "TV brightness". I say "Alexa, turn on night mode" or "Alexa, set TV brightness to 40".
- **A small local web app.** Open the Pico's IP address in a browser on the same wifi for a night mode button, a day mode button and a brightness slider.
- **A schedule.** Day mode comes on at 9am UK time. If the TV is off then, the Pico keeps trying until it is on.

| | Backlight | Blue light filter | Sound |
| --- | --- | --- | --- |
| Day mode | 90 | Off | Optical |
| Night mode | 0 | On | TV speakers |

## Setup

1. Install MicroPython on a Pico W.
2. Create `pico-tv/secrets.py`:

   ```python
   WIFI_SSID = "your wifi name"
   WIFI_PASSWORD = "your wifi password"
   TV_KEY = ""
   ```

3. Copy everything in `pico-tv/` to the Pico and restart it.
4. Turn the TV on and change the brightness from the web app. Accept the pairing request on the TV. The Pico saves the key.
5. Say "Alexa, discover devices".

The web app has no password, so anyone on the wifi can use it.

## Other scripts

- `tv-brightness` makes the same changes from a Mac: `tv-brightness dim`, `tv-brightness bright` or `tv-brightness 40`.
- `awake-on-mains` and `charger-watch` are unrelated Mac power scripts.
