"""Timestamped ESP32 serial console used for the live lab runs."""
from collections import deque
from datetime import datetime
import threading
import time

import serial


class BoardConsole:
    def __init__(self, port, transcript):
        self.port = serial.serial_for_url(port, do_not_open=True, baudrate=115200, timeout=.15)
        self.port.dtr = False
        self.port.rts = False
        self.log = transcript
        self.lines = deque(maxlen=1000)
        self.condition = threading.Condition()
        self.done = threading.Event()

    def __enter__(self):
        self.port.open()
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        self.port.write(b"\x03\x03\x02")
        time.sleep(.4)
        return self

    def __exit__(self, *_):
        self.port.write(b"\x03")
        time.sleep(.25)
        self.done.set()
        self.reader.join(1)
        self.port.close()

    def log_line(self, direction, message):
        stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self.log.write(f"{stamp} {direction} {message}\n")
        self.log.flush()

    def read(self):
        pending = b""
        while not self.done.is_set():
            pending += self.port.read(self.port.in_waiting or 1)
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                text = line.decode(errors="replace").strip("\r")
                if text:
                    with self.condition:
                        self.log_line("ESP32 >", text)
                        self.lines.append(text)
                        self.condition.notify_all()

    def send(self, command):
        with self.condition:
            self.log_line("host  >", command)
            self.port.write(command.encode() + b"\r")

    def wait_for(self, phrase, timeout=8):
        end = time.monotonic() + timeout
        with self.condition:
            while True:
                while self.lines:
                    message = self.lines.popleft()
                    if message.startswith(phrase):
                        return message
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"No board line beginning with {phrase!r}")
                self.condition.wait(remaining)

    def start(self, mode, broker=None, student_id=None, port=1883):
        args = (mode,) if mode == "coap" else (mode, broker, student_id, port)
        self.send("import lab_board; lab_board.run" + repr(args))
        self.wait_for("COAP ready" if mode == "coap" else "MQTT ready", timeout=15)
