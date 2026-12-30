"""Confirm both recorded MQTT noise-control schedules on the actual board."""
import argparse
import csv
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from board_console import BoardConsole
from mqtt_client import LabClient, timestamp


def acknowledged(client, command):
    expected = f"led {command.lower()}".encode()
    result = client.client.publish(client.command, f"LED {command}", qos=1)
    if result.rc:
        raise RuntimeError(f"Publish failed for LED {command}: {result.rc}")
    for _, _, topic, payload, _ in client.event(time.monotonic() + 4):
        if topic == client.reply and payload.strip().lower() == expected:
            return
    raise TimeoutError(f"No board reply for LED {command}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("broker")
    parser.add_argument("student_id")
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("transcript", type=Path)
    args = parser.parse_args()
    with args.input_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    crossings = [int(row["seq"]) for row in rows if int(row["clean_crossing"])]
    first = (crossings[0] + crossings[1]) / 2
    last = (crossings[-2] + crossings[-1]) / 2
    with args.transcript.open("x", encoding="utf-8") as transcript:
        with BoardConsole("COM3", transcript) as board:
            board.start("mqtt", args.broker, args.student_id)
            with LabClient(args.broker, 1883, args.student_id, "led") as client:
                for column in ("single_command", "hysteresis_command"):
                    acknowledged(client, "OFF")
                    total = 0
                    for row in rows:
                        command = row[column]
                        if command:
                            acknowledged(client, command.upper())
                            counted = first <= int(row["seq"]) < last
                            total += counted
                            print(f"{timestamp()} mode={column} source_seq={row['seq']} "
                                  f"sent=LED {command.upper()} reply=led {command} counted={int(counted)}",
                                  flush=True)
                    print(f"SUMMARY mode={column} replies_in_complete_windows={total}", flush=True)


if __name__ == "__main__":
    main()
