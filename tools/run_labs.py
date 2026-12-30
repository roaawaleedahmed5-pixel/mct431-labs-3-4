"""Execute the hardware assignments and save serial, host and packet evidence."""
import argparse
from contextlib import contextmanager
import csv
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from board_console import BoardConsole

ROOT = Path(__file__).resolve().parents[1]
DUMPCAP = Path(r"C:\Program Files\Wireshark\dumpcap.exe")


@contextmanager
def saved_process(directory, filename, command, **kwargs):
    with (directory / filename).open("x", encoding="utf-8") as log:
        with subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, **kwargs) as proc:
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    proc.terminate()


def checked(process, timeout):
    code = process.wait(timeout)
    if code:
        raise RuntimeError(f"Experiment process exited with status {code}: {process.args[1:]}")


def run_client(directory, label, script, *args, timeout=150):
    print(f"Running {label}", flush=True)
    with saved_process(directory, label + ".txt", [sys.executable, "-u", script, *map(str, args)]) as proc:
        checked(proc, timeout)


@contextmanager
def capture(args, directory, mode):
    port_filter = "tcp port 1883" if mode == "mqtt" else "udp port 5683"
    command = [str(DUMPCAP), "-i", args.interface, "-f",
               f"host {args.board_ip} and {port_filter}", "-a", "duration:310", "-q",
               "-w", str(directory / "packets.pcapng")]
    with saved_process(directory, "capture-log.txt", command, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) as proc:
        time.sleep(1)
        if proc.poll() is not None:
            raise RuntimeError("Wireshark capture could not start. See capture-log.txt.")
        try:
            yield
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.CTRL_BREAK_EVENT)
                try:
                    proc.wait(4)
                except subprocess.TimeoutExpired:
                    pass


def expect(board, command, output=None, timeout=8):
    board.send(command)
    return board.wait_for(output or command, timeout)


def mqtt_run(args, directory, board):
    board.start("mqtt", args.broker, args.student_id)
    prefix = (args.broker, args.student_id)
    script = "mqtt_client.py"
    run_client(directory, "1ab-60s-subscriber", script, *prefix, "log",
               "--csv", directory / "readings.csv")
    expect(board, "KEEPALIVE 5")
    board.wait_for("MQTT ready")
    gap_csv = directory / "hang-readings.csv"
    run = [sys.executable, "-u", script, *prefix, "log", "--duration", "37", "--csv", str(gap_csv)]
    windows = []
    print("Running 1c QoS 0 and QoS 1 interruptions", flush=True)
    with saved_process(directory, "1c-hang-subscriber.txt", run) as proc:
        time.sleep(3)
        for qos in (0, 1):
            expect(board, f"QOS {qos}")
            first = expect(board, "HANG 10", "HANG 10 start")
            last = board.wait_for("HANG done", 15)
            windows.append((qos, int(re.search(r"seq=(\d+)", first)[1]),
                            int(re.search(r"seq=(\d+)", last)[1])))
            board.wait_for("MQTT ready")
            time.sleep(3)
        checked(proc, 20)
    with gap_csv.open(newline="", encoding="utf-8") as handle:
        received = {int(row["seq"]) for row in csv.DictReader(handle)}
    with (directory / "1c-gap-summary.txt").open("x", encoding="utf-8") as handle:
        for qos, first, last in windows:
            inside = set(range(first + 1, last + 1))
            missing = sorted(inside - received)
            print(f"QoS {qos} seq={first+1}..{last} generated={len(inside)} "
                  f"received={len(inside & received)} missing={len(missing)} "
                  f"missing_seq={','.join(map(str, missing))}", file=handle)
    expect(board, "RATE 200")
    run_client(directory, "2ab-led-control", script, *prefix, "led")
    run_client(directory, "2c-noise-comparison", script, *prefix, "noise", "--csv",
               directory / "noise-comparison.csv")


def coap_run(args, directory, board):
    board.start("coap")
    script = "coap_client.py"
    prefix = (args.board_ip, int(args.student_id[-1]))
    run_client(directory, "1a-confirmable-get", script, *prefix, "con",
               "--csv", directory / "readings.csv")
    run_client(directory, "1b-non-confirmable-get", script, *prefix, "non",
               "--csv", directory / "readings-non.csv")
    expect(board, "RATE 200")
    run_client(directory, "2a-observe-led", script, *prefix, "observe")
    expect(board, "RESET")
    expect(board, "RATE 1000")
    expect(board, "CONFIRM ON")
    expect(board, "STATUS", "STATUS rate_ms=")
    run_client(directory, "2b-withhold-ack", script, *prefix, "withhold", timeout=130)
    expect(board, "STATUS", "STATUS rate_ms=")
    expect(board, "STATS", "STATS {")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("student_id")
    parser.add_argument("board_ip")
    parser.add_argument("broker")
    parser.add_argument("interface")
    parser.add_argument("mode", choices=("mqtt", "coap", "both"))
    parser.add_argument("--output", type=Path, default=ROOT / "evidence")
    args = parser.parse_args()
    if not args.student_id.isascii() or not args.student_id.isdigit():
        parser.error("Provide the smaller student ID, including any leading zeros.")
    runs = (("mqtt", mqtt_run), ("coap", coap_run))
    for mode, run in runs:
        if args.mode not in (mode, "both"):
            continue
        directory = args.output.resolve() / mode
        directory.mkdir(parents=True)
        with capture(args, directory, mode):
            with (directory / "board-serial.txt").open("x", encoding="utf-8") as transcript:
                with BoardConsole("COM3", transcript) as board:
                    run(args, directory, board)


if __name__ == "__main__":
    main()
