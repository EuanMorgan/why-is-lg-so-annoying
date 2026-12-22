import socket, ssl, json, os, binascii
import secrets

HOST = "LGwebOSTV.local"
PORT = 3001
KEY_FILE = "tv_key.txt"


def saved_key():
    try:
        with open(KEY_FILE) as f:
            return f.read().strip()
    except OSError:
        return secrets.TV_KEY


class TV:
    def __init__(self):
        addr = socket.getaddrinfo(HOST, PORT)[0][-1]
        # MicroPython's TLS socket has no settimeout, so timeouts go on the plain socket underneath.
        self.raw = socket.socket()
        self.raw.settimeout(10)
        self.raw.connect(addr)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_NONE
        self.sock = ctx.wrap_socket(self.raw, server_hostname=HOST)
        key = binascii.b2a_base64(os.urandom(16)).strip()
        self.sock.write((
            "GET / HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (HOST, PORT, key.decode())
        ).encode())
        status = self.sock.readline()
        if b" 101 " not in status:
            raise OSError("TV refused websocket: %s" % status)
        while self.sock.readline() not in (b"\r\n", b""):
            pass
        with open("manifest.json") as f:
            manifest = json.load(f)
        key = saved_key()
        self._send({
            "type": "register",
            "id": "register_0",
            "payload": {
                "client-key": key,
                "forcePairing": False,
                "manifest": manifest,
                "pairingType": "PROMPT",
            },
        })
        while True:
            msg = self._recv()
            if msg.get("type") == "registered":
                break
            if msg.get("type") == "error":
                raise OSError("TV rejected pairing: %s" % msg)
            # The TV has forgotten the key and is asking on screen whether to allow the Pico.
            if msg.get("payload", {}).get("pairingType") == "PROMPT":
                self.raw.settimeout(60)
        new_key = msg["payload"]["client-key"]
        if new_key != key:
            with open(KEY_FILE, "w") as f:
                f.write(new_key)
        self.raw.settimeout(10)
        self.next_id = 1

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.read(n - len(buf))
            if not chunk:
                raise OSError("TV closed the connection")
            buf += chunk
        return buf

    def _send(self, obj):
        data = json.dumps(obj).encode()
        n = len(data)
        if n < 126:
            header = bytes((0x81, 0x80 | n))
        else:
            header = bytes((0x81, 0x80 | 126, n >> 8, n & 0xFF))
        mask = os.urandom(4)
        body = bytearray(data)
        for i in range(n):
            body[i] ^= mask[i & 3]
        self.sock.write(header + mask + body)

    def _recv(self):
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                hi, lo = self._read(2)
                n = hi << 8 | lo
            elif n == 127:
                n = int.from_bytes(self._read(8), "big")
            data = self._read(n)
            if b0 & 0x0F == 1:
                return json.loads(data)

    def request(self, uri, payload=None):
        msg_id = self.next_id
        self.next_id += 1
        self._send({"id": msg_id, "type": "request", "uri": "ssap://" + uri, "payload": payload or {}})
        while True:
            msg = self._recv()
            if msg.get("id") == msg_id:
                break
        if msg.get("type") == "error" or not msg.get("payload", {}).get("returnValue"):
            raise OSError("TV request %s failed: %s" % (uri, msg))
        return msg["payload"]

    # The TV doesn't expose picture settings over its normal API, so this opens an
    # alert whose close action calls the internal settings service, then closes it.
    def luna(self, uri, params):
        action = {"uri": "luna://" + uri, "params": params}
        alert = self.request("system.notifications/createAlert", {
            "message": " ",
            "buttons": [{"label": "", "onClick": action["uri"], "params": params}],
            "onclose": action,
            "onfail": action,
        })
        self.request("system.notifications/closeAlert", {"alertId": alert["alertId"]})

    def set_picture(self, settings):
        self.luna("com.webos.settingsservice/setSystemSettings", {"category": "picture", "settings": settings})

    def set_sound_output(self, output):
        self.request("com.webos.service.apiadapter/audio/changeSoundOutput", {"output": output})

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


DAY_LEVEL = 90
NIGHT_LEVEL = 0


def run(action):
    tv = TV()
    try:
        if action == "dim":
            tv.set_picture({"backlight": NIGHT_LEVEL, "eyeComfortMode": "on"})
            tv.set_sound_output("tv_speaker")
        elif action == "bright":
            tv.set_picture({"backlight": DAY_LEVEL, "eyeComfortMode": "off"})
            tv.set_sound_output("external_optical")
        else:
            tv.set_picture({"backlight": int(action)})
    finally:
        tv.close()
