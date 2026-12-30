"""MCT 431 Lab 3 subscriber, LED controller and noise comparison."""
import argparse
from collections import Counter, deque
import csv
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, Queue
import random
from statistics import mean
import threading
import time

import paho.mqtt.client as mqtt


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def decide(on, value, threshold, hysteresis):
    if not on:
        return value > threshold
    return value >= threshold - hysteresis if hysteresis else value > threshold


class LabClient:
    def __init__(self, broker, port, student_id, mode):
        self.events = Queue()
        self.ready = threading.Event()
        self.failure = None
        prefix = f"mct431/{student_id}/"
        self.reading = prefix + "reading"
        self.reply = prefix + "reply"
        self.command = prefix + "cmd"
        client_id = f"logger-{student_id}" if mode == "log" else f"{mode}-{student_id}"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id)
        self.client.on_connect = lambda client, _, flags, reason, props: self.connected(client, reason, mode)
        self.client.on_subscribe = self.subscribed
        self.client.on_message = self.received
        self.broker = broker
        self.port = port

    def connected(self, client, reason, mode):
        if reason.is_failure:
            self.failure = str(reason)
            self.ready.set()
            return
        subscriptions = [(self.reading, 1)]
        if mode == "led":
            subscriptions.append((self.reply, 1))
        client.subscribe(subscriptions)

    def subscribed(self, _client, _userdata, _mid, reasons, _props):
        if any(reason.is_failure for reason in reasons):
            self.failure = str(reasons)
        print(f"{timestamp()} SUBACK " + ", ".join(str(reason) for reason in reasons), flush=True)
        self.ready.set()

    def received(self, _client, _userdata, message):
        self.events.put((time.monotonic(), timestamp(), message.topic, message.payload, message.qos))

    def __enter__(self):
        self.client.connect(self.broker, self.port, keepalive=30)
        self.client.loop_start()
        if not self.ready.wait(6) or self.failure:
            self.__exit__()
            raise RuntimeError(f"MQTT subscription failed ({self.failure or 'timeout'})")
        return self

    def __exit__(self, *_):
        self.client.disconnect()
        self.client.loop_stop()

    def event(self, deadline):
        while time.monotonic() < deadline:
            try:
                yield self.events.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                return

    def log(self, duration, window, readings_path):
        counts = Counter()
        last_values = deque(maxlen=window)
        received = 0
        with open(readings_path, "x", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("time", "seq", "value"))
            for _, stamp, _, payload, qos in self.event(time.monotonic() + duration):
                data = json.loads(payload)
                seq, value = int(data["seq"]), float(data["value"])
                received += 1
                counts[seq] += 1
                last_values.append(value)
                writer.writerow((stamp, seq, value))
                handle.flush()
                print(f"{stamp} seq={seq} value={value:g} qos={qos}", flush=True)
                if counts[seq] == 2:
                    print(f"repeat {seq}", flush=True)
                if received % window == 0:
                    print(f"window={window} min={min(last_values):.3f} "
                          f"mean={mean(last_values):.3f} max={max(last_values):.3f}", flush=True)
        if not counts:
            raise RuntimeError("No MQTT readings received.")
        missing = sorted(set(range(min(counts), max(counts) + 1)) - counts.keys())
        for seq in missing:
            print(f"missing {seq}", flush=True)
        print(f"SUMMARY readings={received} missing={len(missing)} "
              f"repeated={sum(count > 1 for count in counts.values())}", flush=True)

    def led_control(self, duration, threshold):
        pending = None
        on = False
        times = []
        states = Counter()
        deadline = time.monotonic() + duration
        for received, stamp, topic, payload, _ in self.event(deadline):
            if pending and received - pending[0] > 3:
                raise TimeoutError(f"No board reply for LED {'ON' if pending[1] else 'OFF'}")
            if topic == self.reading:
                value = float(json.loads(payload)["value"])
                desired = decide(on, value, threshold, 1)
                if desired != on and pending is None:
                    state = "ON" if desired else "OFF"
                    sent = time.monotonic()
                    result = self.client.publish(self.command, f"LED {state}", qos=1)
                    if result.rc != mqtt.MQTT_ERR_SUCCESS:
                        raise RuntimeError(f"LED publish failed: {result.rc}")
                    print(f"{timestamp()} command=LED {state} value={value:g}", flush=True)
                    pending = sent, desired
            elif pending:
                sent, desired = pending
                state = "on" if desired else "off"
                if payload.decode().strip().lower() == f"led {state}":
                    delay = (received - sent) * 1000
                    times.append(delay)
                    states[state] += 1
                    on = desired
                    pending = None
                    print(f"{stamp} reply=led {state} rtt_ms={delay:.3f}", flush=True)
        if len(times) < 6 or min(states["on"], states["off"]) < 2:
            raise RuntimeError(f"Only {len(times)} LED replies: {dict(states)}")
        print(f"SUMMARY round_trips={len(times)} on={states['on']} off={states['off']} "
              f"mean_ms={mean(times):.3f}", flush=True)

    def noise(self, duration, threshold, csv_path):
        rng = random.Random(431)
        samples = {}
        for _, _, _, payload, _ in self.event(time.monotonic() + duration):
            data = json.loads(payload)
            samples.setdefault(int(data["seq"]), float(data["value"]))
        if len(samples) < 20:
            raise RuntimeError("Insufficient samples for the noise comparison.")
        crossings = []
        commands = [[], []]
        states = [False, False]
        clean_state = None
        with open(csv_path, "x", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("seq", "value", "noise", "noisy_value", "clean_crossing",
                             "single_command", "hysteresis_command"))
            for seq, value in sorted(samples.items()):
                noise = rng.uniform(-1.0, 1.0)
                noisy = value + noise
                single = value > threshold
                crossing = single != clean_state and clean_state is not None
                if crossing:
                    crossings.append(seq)
                clean_state = single
                changes = ["", ""]
                for strategy, band in enumerate((0, 1)):
                    output = decide(states[strategy], noisy, threshold, band)
                    if output != states[strategy]:
                        commands[strategy].append(seq)
                        changes[strategy] = "on" if output else "off"
                    states[strategy] = output
                writer.writerow((seq, value, f"{noise:.6f}", f"{noisy:.6f}", int(crossing), *changes))
        if len(crossings) < 4:
            raise RuntimeError("Insufficient complete threshold crossings.")
        compared = [[], []]
        for index in range(1, len(crossings) - 1):
            cross = crossings[index]
            lower = (crossings[index - 1] + cross) / 2
            upper = (cross + crossings[index + 1]) / 2
            counts = [sum(lower <= seq < upper for seq in series) for series in commands]
            for results, count in zip(compared, counts):
                results.append(count)
            print(f"crossing_seq={cross} single={counts[0]} hysteresis={counts[1]}", flush=True)
        print(f"SUMMARY crossings={len(compared[0])} seed=431 "
              f"single_commands={sum(compared[0])} single_per_crossing={mean(compared[0]):.3f} "
              f"hysteresis_commands={sum(compared[1])} hysteresis_per_crossing={mean(compared[1]):.3f}",
              flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("broker")
    parser.add_argument("student_id")
    parser.add_argument("mode", choices=("log", "led", "noise"))
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--csv", type=Path, default=Path("readings.csv"))
    args = parser.parse_args()
    if not args.student_id.isascii() or not args.student_id.isdigit():
        parser.error("student_id must be the smaller numeric student ID.")
    digit = int(args.student_id[-1])
    with LabClient(args.broker, args.port, args.student_id, args.mode) as client:
        if args.mode == "log":
            client.log(args.duration or 60, 5 + digit, args.csv)
        elif args.mode == "led":
            client.led_control(args.duration or 32, 25 + digit % 4)
        else:
            client.noise(args.duration or 40, 25 + digit % 4, args.csv)


if __name__ == "__main__":
    main()
