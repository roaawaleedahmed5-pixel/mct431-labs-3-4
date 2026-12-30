"""Lab 4 CoAP endpoints and Observe notifications on the ESP32."""
import json
import os
import select
import socket
import sys
from time import ticks_add, ticks_diff, ticks_ms

from coap_wire import (
    ACK, BAD_REQUEST, CHANGED, CON, CONTENT, CONTENT_FORMAT, EMPTY, GET, NON,
    NOT_FOUND, OBSERVE, PUT, RST, URI_PATH, decode, encode, uint_option,
)

FORMATS = ((CONTENT_FORMAT, b"\x32"),)


class ClientObserver:
    def __init__(self, peer, token):
        self.peer = peer
        self.token = token
        self.pending = None


class CoapBoard:
    def __init__(self, reading, led, host="0.0.0.0", port=5683):
        self.reading = reading
        self.led = led
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.mid = int.from_bytes(os.urandom(2), "big")
        self.observer = None
        self.previous = {}
        self.rate = 1000
        self.confirm = False
        self.seq = 0
        self.stats = {"get": 0, "put": 0, "sent": 0, "acked": 0, "retry": 0, "expired": 0}
        self.next_sample = ticks_add(ticks_ms(), self.rate)

    def next_mid(self, exclude=None):
        self.mid = (self.mid + 1) & 65535
        if self.mid == exclude:
            self.mid = (self.mid + 1) & 65535
        return self.mid

    def data(self):
        return json.dumps(self.reading(self.seq)).encode()

    def publish(self, now):
        observer = self.observer
        if not observer or observer.pending:
            return
        kind = CON if self.confirm else NON
        mid = self.next_mid()
        options = ((OBSERVE, uint_option(self.seq & 0xFFFFFF)),) + FORMATS
        packet = encode(kind, CONTENT, mid, observer.token, options, self.data())
        self.sock.sendto(packet, observer.peer)
        self.stats["sent"] += 1
        if kind == CON:
            delay = 2000 + int.from_bytes(os.urandom(2), "big") % 1001
            observer.pending = [mid, packet, self.seq, 0, delay, ticks_add(now, delay)]

    def retransmit(self, now):
        observer = self.observer
        if not observer or not observer.pending:
            return
        mid, packet, seq, count, delay, deadline = observer.pending
        if ticks_diff(now, deadline) < 0:
            return
        if count == 4:
            self.observer = None
            self.stats["expired"] += 1
            print("Observe stopped ticks_ms={} MID={} seq={} retries={}".format(now, mid, seq, count))
            return
        self.sock.sendto(packet, observer.peer)
        self.stats["retry"] += 1
        observer.pending = [mid, packet, seq, count + 1, delay * 2, ticks_add(now, delay * 2)]
        print("Observe retry {} ticks_ms={} MID={} seq={}".format(count + 1, now, mid, seq))

    def receive(self):
        packet, peer = self.sock.recvfrom(2048)
        try:
            kind, code, mid, token, options, payload = decode(packet)
        except ValueError:
            return
        observer = self.observer
        if kind in (ACK, RST):
            if (code == EMPTY and not token and not options and not payload and observer
                    and observer.peer == peer and observer.pending and observer.pending[0] == mid):
                if kind == ACK:
                    observer.pending = None
                    self.stats["acked"] += 1
                else:
                    self.observer = None
            return
        key = peer, mid
        now = ticks_ms()
        if key in self.previous:
            expiry, response = self.previous[key]
            if ticks_diff(expiry, now) > 0:
                self.sock.sendto(response, peer)
                return
        path = options.get(URI_PATH, [])
        reply_options = ()
        reply_payload = b""
        if code == GET and path == [b"reading"]:
            self.stats["get"] += 1
            reply = CONTENT
            reply_options = FORMATS
            reply_payload = self.data()
            if options.get(OBSERVE) == [b""]:
                self.observer = ClientObserver(peer, token)
                reply_options = ((OBSERVE, uint_option(self.seq & 0xFFFFFF)),) + FORMATS
            elif options.get(OBSERVE) == [b"\x01"]:
                if observer and observer.peer == peer and observer.token == token:
                    self.observer = None
        elif code == PUT and path == [b"led"]:
            if payload in (b"on", b"off"):
                self.led(payload == b"on")
                self.stats["put"] += 1
                reply = CHANGED
            else:
                reply = BAD_REQUEST
        else:
            reply = NOT_FOUND
        response = encode(ACK if kind == CON else NON, reply,
                          mid if kind == CON else self.next_mid(mid), token, reply_options, reply_payload)
        if len(self.previous) >= 64:
            self.previous.pop(next(iter(self.previous)))
        self.previous[key] = (ticks_add(now, 247000), response)
        self.sock.sendto(response, peer)

    def command(self, line):
        fields = line.strip().upper().split()
        if fields[:1] == ["RATE"] and len(fields) == 2 and fields[1].isdigit():
            rate = int(fields[1])
            if 100 <= rate <= 10000:
                self.rate = rate
                self.next_sample = ticks_add(ticks_ms(), rate)
                print("RATE", rate)
                return
        if fields in (["CONFIRM", "ON"], ["CONFIRM", "OFF"]):
            self.confirm = fields[1] == "ON"
            print("CONFIRM", fields[1])
        elif fields == ["STATUS"]:
            observer = self.observer
            print("STATUS rate_ms={} confirm={} observer={} pending={} seq={}".format(
                self.rate, self.confirm, bool(observer), bool(observer and observer.pending), self.seq))
        elif fields == ["STATS"]:
            print("STATS", json.dumps(self.stats))
        elif fields == ["RESET"]:
            self.observer = None
            self.previous.clear()
            for key in self.stats:
                self.stats[key] = 0
            self.led(False)
            print("RESET")
        elif fields:
            print("Use RATE 1000, CONFIRM ON/OFF, STATUS, STATS, or RESET")

    def run(self):
        poll = select.poll()
        poll.register(self.sock, select.POLLIN)
        poll.register(sys.stdin, select.POLLIN)
        print("COAP ready UDP 5683")
        command = ""
        try:
            while True:
                for source, _ in poll.poll(20):
                    if source is self.sock:
                        self.receive()
                    else:
                        char = sys.stdin.read(1)
                        if char in ("\r", "\n"):
                            self.command(command)
                            command = ""
                        elif char and len(command) < 80:
                            command += char
                now = ticks_ms()
                self.retransmit(now)
                if ticks_diff(now, self.next_sample) >= 0:
                    self.next_sample = ticks_add(self.next_sample, self.rate)
                    self.seq += 1
                    self.publish(now)
        finally:
            self.sock.close()
