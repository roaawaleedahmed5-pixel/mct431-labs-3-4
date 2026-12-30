"""MCT 431 Lab 4 client using UDP and a struct-based CoAP codec."""
import argparse
import csv
from datetime import datetime
import json
import random
import socket
from statistics import mean
import struct
import time

from coap_wire import (
    ACK, CHANGED, CON, CONTENT, EMPTY, GET, NON, OBSERVE, PUT, URI_PATH, decode, encode,
)

TYPES = ("CON", "NON", "ACK", "RST")


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def measure(sock, digit, kind, csv_path):
    start = time.perf_counter()
    samples = []
    count = 20 + digit
    with open(csv_path, "x", newline="", encoding="utf-8") as output:
        readings = csv.writer(output)
        readings.writerow(("time", "seq", "value"))
        for index in range(count):
            time.sleep(max(0, start + index - time.perf_counter()))
            mid = 1000 * (digit + 1) + index
            token = struct.pack("!H", index + 1)
            request = encode(kind, GET, mid, token, ((URI_PATH, b"reading"),))
            if index == 0:
                print("first_request_hex=" + request.hex(" "), flush=True)
            sent = time.perf_counter()
            sock.send(request)
            deadline = sent + 0.95
            matched = False
            while time.perf_counter() < deadline:
                sock.settimeout(max(.001, deadline - time.perf_counter()))
                try:
                    reply = sock.recv(2048)
                except TimeoutError:
                    break
                arrived = time.perf_counter()
                reply_type, code, reply_mid, reply_token, _, payload = decode(reply)
                if reply_token != token:
                    print(f"{timestamp()} ignored token={reply_token.hex()}", flush=True)
                    continue
                if code != CONTENT or (kind == CON and (reply_type != ACK or reply_mid != mid)):
                    raise ValueError(f"Unexpected response type={reply_type} code={code} MID={reply_mid}")
                if kind == NON and reply_type != NON:
                    raise ValueError(f"Expected NON reply, got {TYPES[reply_type]}")
                data = json.loads(payload)
                matched = True
                now = timestamp()
                delay_ms = (arrived - sent) * 1000
                samples.append(delay_ms)
                readings.writerow((now, data["seq"], data["value"]))
                print(f"{now} seq={data['seq']} value={data['value']} rtt_ms={delay_ms:.3f} "
                      f"request_mid={mid} response_type={TYPES[reply_type]} "
                      f"response_mid={reply_mid} token={token.hex()}", flush=True)
                break
            if not matched:
                print(f"{timestamp()} timeout request_mid={mid}", flush=True)
    if samples:
        print(f"SUMMARY received={len(samples)} sent={count} min_ms={min(samples):.3f} "
              f"mean_ms={mean(samples):.3f} max_ms={max(samples):.3f}", flush=True)
    if not samples:
        raise SystemExit("No CoAP readings received.")


def observe(sock, digit, duration, ack_limit):
    observe_token = b"\x80\x00"
    observe_mid = 20000
    token_number = 0x9000
    threshold = 25 + digit % 4
    led = False
    pending = {}
    last_observe = None
    acks = 0
    withheld = 0
    changes = 0
    now = time.perf_counter()
    deadline = now + duration
    print(f"{timestamp()} Observe register MID={observe_mid} token={observe_token.hex()} "
          f"threshold_on={threshold} threshold_off={threshold - 1}", flush=True)
    registration = encode(CON, GET, observe_mid, observe_token,
                          ((OBSERVE, b""), (URI_PATH, b"reading")))
    registration_delay = random.uniform(2.0, 3.0)
    registration_deadline = now + registration_delay
    registration_retries = 0
    sock.send(registration)
    sock.settimeout(.25)
    while time.perf_counter() < deadline or (pending and time.perf_counter() < deadline + 12):
        current = time.perf_counter()
        if last_observe is None and current >= registration_deadline and registration_retries < 4:
            sock.send(registration)
            registration_delay *= 2
            registration_deadline = current + registration_delay
            registration_retries += 1
        for put_token, transaction in pending.items():
            sent, put_mid, state, packet, retries, delay, due = transaction
            if retries < 4 and current >= due:
                sock.send(packet)
                transaction[4:] = [retries + 1, delay * 2, current + delay * 2]
                print(f"{timestamp()} retry LED {state} MID={put_mid} token={put_token.hex()}", flush=True)
        try:
            reply = sock.recv(2048)
        except TimeoutError:
            continue
        arrived = time.perf_counter()
        kind, code, mid, token, options, payload = decode(reply)
        if token in pending:
            sent, sent_mid, state, _, _, _, _ = pending.pop(token)
            if code != CHANGED or kind != ACK or mid != sent_mid:
                raise ValueError(f"Unexpected LED reply MID={mid} code={code}")
            changes += 1
            print(f"{timestamp()} LED {state} reply=2.04 rtt_ms={(arrived-sent)*1000:.3f} "
                  f"MID={mid} token={token.hex()}", flush=True)
            continue
        if token != observe_token or code != CONTENT or OBSERVE not in options:
            continue
        sequence = int.from_bytes(options[OBSERVE][0], "big")
        sample = json.loads(payload)
        action = "none"
        if kind == CON:
            if ack_limit is None or acks < ack_limit:
                sock.send(encode(ACK, EMPTY, mid))
                acks += 1
                action = "sent"
            else:
                action = "withheld"
                withheld += 1
        print(f"{timestamp()} t_s={arrived-now:.3f} {TYPES[kind]} MID={mid} "
              f"observe={sequence} seq={sample['seq']} value={sample['value']} ack={action}", flush=True)
        if last_observe is not None and not 0 < (sequence - last_observe) % (1 << 24) < (1 << 23):
            continue
        last_observe = sequence
        if ack_limit is not None:
            continue
        desired = sample["value"] > threshold if not led else sample["value"] >= threshold - 1
        if desired != led and not pending and arrived < deadline:
            led = desired
            token_number += 1
            put_token = struct.pack("!H", token_number)
            put_mid = observe_mid + token_number - 0x9000
            state = "on" if led else "off"
            packet = encode(CON, PUT, put_mid, put_token, ((URI_PATH, b"led"),), state.encode())
            sent = time.perf_counter()
            delay = random.uniform(2.0, 3.0)
            pending[put_token] = [sent, put_mid, state, packet, 0, delay, sent + delay]
            sock.send(packet)
    print(f"{timestamp()} SUMMARY elapsed_s={time.perf_counter()-now:.3f} "
          f"confirmed_notifications_acked={acks} acks_withheld={withheld} "
          f"led_responses={changes} unanswered_puts={len(pending)}",
          flush=True)
    if ack_limit is None and (changes < 4 or pending):
        raise SystemExit("The Observe run did not finish four successful LED changes.")
    if ack_limit is not None and (acks != ack_limit or not withheld):
        raise SystemExit("The client did not reach the ACK withholding phase.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("digit", type=int, choices=range(10), help="A from the handout")
    parser.add_argument("mode", choices=("con", "non", "observe", "withhold"))
    parser.add_argument("--port", type=int, default=5683)
    parser.add_argument("--csv", default="readings.csv")
    parser.add_argument("--duration", type=float)
    args = parser.parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((args.host, args.port))
        if args.mode in ("con", "non"):
            measure(sock, args.digit, CON if args.mode == "con" else NON, args.csv)
        else:
            withheld = args.mode == "withhold"
            observe(sock, args.digit, args.duration or (108 if withheld else 32), 10 if withheld else None)


if __name__ == "__main__":
    main()
