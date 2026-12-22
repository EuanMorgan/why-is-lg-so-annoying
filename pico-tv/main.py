import asyncio, json, socket, struct, time
import machine, network, ntptime, rp2
import lgtv, secrets

rp2.country("GB")
network.hostname("pico-tv")
wlan = network.WLAN(network.STA_IF)
led = machine.Pin("LED", machine.Pin.OUT)


def connect_wifi():
    wlan.active(True)
    wlan.config(pm=network.WLAN.PM_NONE)
    wlan.connect(secrets.WIFI_SSID, secrets.WIFI_PASSWORD)
    for _ in range(60):
        if wlan.isconnected():
            led.on()
            return
        time.sleep(0.5)
    machine.reset()


connect_wifi()
IP = wlan.ifconfig()[0]
MAC = wlan.config("mac").hex()

# Alexa finds these by pretending to be a Philips Hue bridge, which it controls locally.
# The ids, types and JSON copy Espalexa exactly, because Echos silently drop devices
# that don't look like what they expect.
lights = {
    str(int(MAC[6:], 16) << 7 | idx): {"idx": idx, "name": name, "on": on, "bri": 229, "dimmable": dimmable}
    for idx, name, on, dimmable in ((0, "Night mode", False, False), (1, "TV brightness", True, True))
}
NIGHT_MODE = next(id for id, l in lights.items() if not l["dimmable"])

pending = []

DAY_MODE_HOUR = 9


def uk_time():
    t = time.time()
    year = time.gmtime(t)[0]

    # The clocks change at 01:00 UTC on the last Sunday of March and of October.
    def last_sunday(month):
        weekday = time.gmtime(time.mktime((year, month, 31, 1, 0, 0, 0, 0)))[6]
        return time.mktime((year, month, 31 - (weekday + 1) % 7, 1, 0, 0, 0, 0))

    if last_sunday(3) <= t < last_sunday(10):
        t += 3600
    return time.gmtime(t)


def light_json(id):
    l = lights[id]
    uniqueid = "%s-%02X-00:11" % (":".join(MAC[i:i + 2] for i in range(0, 12, 2)).upper(), l["idx"] + 1)
    if l["dimmable"]:
        return {
            "state": {"on": l["on"], "bri": l["bri"], "alert": "none", "mode": "homeautomation", "reachable": True},
            "type": "Dimmable light", "name": l["name"], "modelid": "LWB010", "manufacturername": "Philips",
            "productname": "E1", "uniqueid": uniqueid, "swversion": "espalexa-2.7.0",
        }
    return {
        "state": {"on": l["on"], "alert": "none", "reachable": True},
        "type": "On/off light", "name": l["name"], "modelid": "HASS321", "manufacturername": "Philips",
        "uniqueid": uniqueid, "swversion": "espalexa-2.7.0",
    }


def apply_light(id, change):
    l = lights[id]
    l.update({k: change[k] for k in ("on", "bri") if k in change})
    if id == NIGHT_MODE:
        pending.append("dim" if l["on"] else "bright")
    elif "bri" in change:
        l["on"] = True
        pending.append(str(round(l["bri"] * 100 / 254)))
    else:
        pending.append(str(round(l["bri"] * 100 / 254)) if l["on"] else "0")
    return [{"success": {"/lights/1/state/": True}}]


DESCRIPTION = """<?xml version="1.0" ?><root xmlns="urn:schemas-upnp-org:device-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><URLBase>http://{ip}:80/</URLBase><device><deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType><friendlyName>Pico TV ({ip})</friendlyName><manufacturer>Royal Philips Electronics</manufacturer><manufacturerURL>http://www.philips.com</manufacturerURL><modelDescription>Philips hue Personal Wireless Lighting</modelDescription><modelName>Philips hue bridge 2012</modelName><modelNumber>929000226503</modelNumber><modelURL>http://www.meethue.com</modelURL><serialNumber>{serial}</serialNumber><UDN>uuid:2f402f80-da50-11e1-9b23-{serial}</UDN><presentationURL>index.html</presentationURL></device></root>""".format(ip=IP, serial=MAC)

PAGE = """<!doctype html><meta name=viewport content="width=device-width"><title>TV</title>
<style>body{font:18px system-ui;margin:2em;display:grid;gap:1em;max-width:20em}button{font:inherit;padding:1em}</style>
<button onclick="fetch('/dim',{method:'POST'})">Night mode</button>
<button onclick="fetch('/bright',{method:'POST'})">Day mode</button>
<input type=range min=0 max=100 onchange="fetch('/backlight/'+this.value,{method:'POST'})">"""


def handle(method, path, body):
    parts = [p for p in path.split("?")[0].split("/") if p]
    if path == "/description.xml":
        return "text/xml", DESCRIPTION
    if parts == []:
        return "text/html", PAGE
    if method == "POST" and parts in (["dim"], ["bright"]):
        pending.append(parts[0])
        return "text/plain", "ok"
    if method == "POST" and len(parts) == 2 and parts[0] == "backlight" and parts[1].isdigit():
        pending.append(str(min(100, int(parts[1]))))
        return "text/plain", "ok"
    if parts == ["api"] and method == "POST":
        return "application/json", json.dumps([{"success": {"username": "2WLEDHardQrI3WHYTHoMcXHgEspsM8ZZRpSKtBQr"}}])
    if len(parts) >= 2 and parts[0] == "api":
        rest = parts[2:]
        if rest == []:
            return "application/json", json.dumps({"lights": {id: light_json(id) for id in lights}})
        if rest == ["lights"]:
            return "application/json", json.dumps({id: light_json(id) for id in lights})
        if len(rest) == 2 and rest[0] == "lights" and rest[1] in lights:
            return "application/json", json.dumps(light_json(rest[1]))
        if len(rest) == 3 and rest[0] == "lights" and rest[1] in lights and method == "PUT":
            return "application/json", json.dumps(apply_light(rest[1], json.loads(body)))
        return "application/json", "{}"
    return None


async def serve(reader, writer):
    try:
        method, path, _ = (await reader.readline()).decode().split(" ", 2)
        print("http", method, path)
        length = 0
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b""):
                break
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        body = (await reader.readexactly(length)).decode() if length else ""
        result = handle(method, path, body)
        if result:
            ctype, text = result
            data = text.encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (ctype.encode(), len(data)))
            writer.write(data)
        else:
            writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
    except Exception as e:
        print("http error", e)
    finally:
        writer.close()
        await writer.wait_closed()


async def ssdp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", 1900))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                    struct.pack("4s4s", bytes([239, 255, 255, 250]), bytes(int(n) for n in IP.split("."))))
    sock.setblocking(False)
    reply = (
        "HTTP/1.1 200 OK\r\nEXT:\r\nCACHE-CONTROL: max-age=100\r\n"
        "LOCATION: http://%s:80/description.xml\r\nSERVER: FreeRTOS/6.0.5, UPnP/1.0, IpBridge/1.17.0\r\n"
        "hue-bridgeid: %s\r\nST: urn:schemas-upnp-org:device:basic:1\r\n"
        "USN: uuid:2f402f80-da50-11e1-9b23-%s::upnp:rootdevice\r\n\r\n" % (IP, MAC, MAC)
    ).encode()
    while True:
        try:
            data, addr = sock.recvfrom(1024)
        except OSError:
            await asyncio.sleep_ms(100)
            continue
        if b"M-SEARCH" in data:
            print("ssdp from", addr[0], [l for l in data.split(b"\r\n") if l.upper().startswith(b"ST:")])
        if b"M-SEARCH" in data and (b"upnp:rootdevice" in data or b"ssdp:all" in data or b"asic:1" in data):
            sock.sendto(reply, addr)


def run_tv(action):
    try:
        lgtv.run(action)
    except Exception as e:
        print("tv", action, "failed:", e)
        return False
    if action in ("dim", "bright"):
        lights[NIGHT_MODE]["on"] = action == "dim"
    return True


clock_set = False
day_mode_date = None


def after_day_mode_hour():
    return clock_set and uk_time()[3] >= DAY_MODE_HOUR


# Day mode is tried once a minute from 9am until it works, so it still happens if the
# TV is off at 9 and turned on later. Any change made by hand after 9 cancels it, and
# so does starting up after 9, so a power cut at night doesn't undo night mode.
async def day_mode_schedule():
    global clock_set, day_mode_date
    while True:
        if not clock_set or uk_time()[3:5] == (3, 0):
            try:
                ntptime.settime()
                if not clock_set and after_day_mode_hour():
                    day_mode_date = uk_time()[:3]
                clock_set = True
            except OSError:
                pass
        if after_day_mode_hour() and day_mode_date != uk_time()[:3] and run_tv("bright"):
            day_mode_date = uk_time()[:3]
        await asyncio.sleep(60)


# TV calls block for about a second, so they run here after the HTTP reply has gone out.
async def worker():
    global day_mode_date
    while True:
        if pending:
            action = pending.pop(0)
            if run_tv(action) and after_day_mode_hour():
                day_mode_date = uk_time()[:3]
        elif not wlan.isconnected():
            led.off()
            machine.reset()
        await asyncio.sleep_ms(100)


async def main():
    await asyncio.start_server(serve, "0.0.0.0", 80)
    print("ready on http://%s/" % IP)
    await asyncio.gather(ssdp(), worker(), day_mode_schedule())


asyncio.run(main())
