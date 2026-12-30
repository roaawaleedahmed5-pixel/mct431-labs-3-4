"""Lab 3 MQTT sensor, keepalive interruption and GPIO2 control."""
import json
import select
import sys
from time import ticks_add, ticks_diff, ticks_ms

from umqtt.simple import MQTTClient


class MqttBoard:
    def __init__(self, reading, led, host, student_id, port):
        self.reading = reading
        self.led = led
        self.host = host
        self.port = port
        self.client_id = ("esp32-" + student_id).encode()
        prefix = ("mct431/" + student_id + "/").encode()
        self.reading_topic = prefix + b"reading"
        self.command_topic = prefix + b"cmd"
        self.reply_topic = prefix + b"reply"
        self.client = None
        self.qos = 1
        self.keepalive = 30
        self.rate = 1000
        self.seq = 0
        self.hung = None
        self.backlog = []
        self.replies = []
        self.dropped = 0
        self.next_sample = ticks_add(ticks_ms(), self.rate)
        self.next_connect = ticks_ms()
        self.next_ping = ticks_ms()

    def connect(self):
        client = MQTTClient(self.client_id, self.host, self.port, keepalive=self.keepalive)
        client.set_callback(self.command_received)
        try:
            client.connect(clean_session=False, timeout=3)
            client.subscribe(self.command_topic, 1)
        except OSError:
            if client.sock:
                client.sock.close()
            raise
        self.client = client
        self.next_ping = ticks_add(ticks_ms(), self.keepalive * 500)
        print("MQTT ready port={} keepalive={} qos={}".format(self.port, self.keepalive, self.qos))

    def close(self):
        if self.client:
            self.client.sock.close()
            self.client = None
        self.next_connect = ticks_ms()

    def command_received(self, _, payload):
        if payload in (b"LED ON", b"LED OFF"):
            on = payload == b"LED ON"
            self.led(on)
            self.replies.append(b"led on" if on else b"led off")

    def sample(self):
        self.seq += 1
        payload = json.dumps(self.reading(self.seq)).encode()
        if self.qos == 1 or (self.client and self.hung is None):
            self.backlog.append((self.qos, payload))
        else:
            self.dropped += 1

    def service(self, now):
        if self.hung is not None:
            if ticks_diff(now, self.hung) < 0:
                return
            self.hung = None
            self.close()
            print("HANG done seq={} dropped={} queued={}".format(self.seq, self.dropped, len(self.backlog)))
        try:
            if self.client is None:
                if ticks_diff(now, self.next_connect) >= 0:
                    self.connect()
                return
            self.client.check_msg()
            if self.replies:
                self.client.publish(self.reply_topic, self.replies[0], qos=1)
                self.replies.pop(0)
            if self.backlog:
                qos, data = self.backlog[0]
                self.client.publish(self.reading_topic, data, qos=qos)
                self.backlog.pop(0)
            if ticks_diff(now, self.next_ping) >= 0:
                self.client.ping()
                self.next_ping = ticks_add(now, self.keepalive * 500)
        except OSError as error:
            self.close()
            self.next_connect = ticks_add(ticks_ms(), 1000)
            print("MQTT reconnect", error)

    def command(self, line):
        fields = line.strip().upper().split()
        if len(fields) == 2 and fields[1].isdigit():
            key, arg = fields[0], int(fields[1])
            if key == "QOS" and arg in (0, 1):
                self.qos = arg
                print("QOS", arg)
                return
            if key == "RATE" and 100 <= arg <= 10000:
                self.rate = arg
                self.next_sample = ticks_add(ticks_ms(), arg)
                print("RATE", arg)
                return
            if key == "KEEPALIVE" and 2 <= arg <= 120:
                self.keepalive = arg
                self.close()
                print("KEEPALIVE", arg)
                return
            if key == "HANG" and 1 <= arg <= 20 and self.hung is None and self.client:
                self.dropped = 0
                self.hung = ticks_add(ticks_ms(), arg * 1000)
                print("HANG {} start seq={} qos={}".format(arg, self.seq, self.qos))
                return
        if fields == ["STATUS"]:
            print("STATUS rate_ms={} keepalive={} qos={} seq={} queue={}".format(
                self.rate, self.keepalive, self.qos, self.seq, len(self.backlog)))
        elif fields:
            print("Use KEEPALIVE 5, RATE 200, QOS 0/1, HANG 10 or STATUS")

    def run(self):
        poll = select.poll()
        poll.register(sys.stdin, select.POLLIN)
        command = ""
        try:
            while True:
                if poll.poll(20):
                    char = sys.stdin.read(1)
                    if char in ("\r", "\n"):
                        self.command(command)
                        command = ""
                    elif char and len(command) < 80:
                        command += char
                now = ticks_ms()
                if ticks_diff(now, self.next_sample) >= 0:
                    self.next_sample = ticks_add(self.next_sample, self.rate)
                    self.sample()
                self.service(now)
        finally:
            self.close()
