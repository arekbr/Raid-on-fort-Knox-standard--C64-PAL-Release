"""Boot both media in VICE and exercise the title and port 2 on PAL and NTSC."""

import os
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

BUILD = Path(os.environ.get("BUILD", "build"))
PROGRAM = BUILD / "raid-on-fort-knox-c64.prg"
UP, DOWN, LEFT, RIGHT, FIRE = 1, 2, 4, 8, 16


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Monitor:
    """Subset of the VICE binary monitor protocol, API version 2."""

    def __init__(self, sock):
        self.sock = sock
        self.request = 0
        self.hits = set()

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("VICE closed the monitor connection")
            data.extend(chunk)
        return bytes(data)

    def packet(self):
        stx, version, size, kind, error, request = struct.unpack("<BBIBBI", self.read(12))
        require((stx, version) == (2, 2), "Unexpected VICE protocol")
        data = self.read(size)
        if error:
            raise RuntimeError(f"VICE command {kind:#x} returned error {error:#x}")
        if kind == 0x11 and data[4]:
            self.hits.add(int.from_bytes(data[:4], "little"))
        return request, data

    def send(self, command, body=b""):
        self.request += 1
        self.sock.sendall(struct.pack("<BBIIB", 2, 2, len(body), self.request, command) + body)
        while True:
            request, data = self.packet()
            if request == self.request:
                return data

    def memory(self, start, size=1):
        params = struct.pack("<BHHBH", 0, start, start + size - 1, 0, 0)
        data = self.send(0x01, params)[2:]
        require(len(data) == size, f"Short memory read at {start:#x}")
        return data

    def joystick(self, directions=0):
        self.send(0xA2, struct.pack("<HH", 1, 255 ^ directions))

    def keys(self, codes):
        self.send(0x72, bytes([len(codes)]) + codes)

    def stop_at(self, address):
        params = struct.pack("<HHBBBB", address, address, 1, 1, 4, 0)
        number = int.from_bytes(self.send(0x12, params)[:4], "little")
        self.hits.discard(number)
        self.send(0xAA)
        try:
            while number not in self.hits:
                self.packet()
        except TimeoutError as error:
            raise TimeoutError(f"Did not reach {address:#x}") from error
        self.send(0x13, struct.pack("<I", number))


@contextmanager
def emulator(image, standard, log):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        address = reservation.getsockname()
    args = [
        os.environ.get("X64SC", "x64sc"),
        "-default",
        "-console",
        "-warp",
        "+sound",
        "-" + standard,
        "+autostart-delay-random",
        "-raminitrandomchance",
        "0",
        "-controlport2device",
        "37",
        "-binarymonitor",
        "-binarymonitoraddress",
        f"ip4://127.0.0.1:{address[1]}",
    ]
    if image.suffix == ".d64":
        args += [
            "-drive8type",
            "1541",
            "-drive8truedrive",
            "+trapdevice8",
            "+autostart-handle-tde",
            "-attach8ro",
        ]
    else:
        args += ["-autostartprgmode", "1"]
    proc = subprocess.Popen(
        [*args, "-autostart", str(image.resolve())], stdout=log, stderr=subprocess.STDOUT
    )
    try:
        deadline = time.monotonic() + 15
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                sock = socket.create_connection(address, timeout=1)
                break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("Could not start the VICE binary monitor")
        with sock:
            sock.settimeout(30)
            monitor = Monitor(sock)
            monitor.joystick()
            yield monitor
            with suppress(OSError):
                monitor.send(0xBB)
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def symbols():
    result = {}
    for line in PROGRAM.with_suffix(".lbl").read_text().splitlines():
        _, value, name = line.split()
        result[name.lstrip(".")] = int(value, 16)
    return result


def play(vice, image, standard):
    labels = symbols()

    def value(name):
        return vice.memory(labels[name])[0]

    def position():
        ptr = int.from_bytes(vice.memory(labels["pp"], 2), "little")
        row, column = divmod(ptr - 0x0400, 40)
        return row - 1, column - 9

    # Verify both entry points and the font that the VIC reads on each page.
    def check_credits():
        require(vice.memory(0xD018)[0] & 0xFE == 0x1E, "Wrong credits font")
        line = bytes(c & 63 for c in b"BY JOHN MOYNIHAN".center(22))
        require(vice.memory(0x0400 + 15 * 40 + 9, 22) == line, "Wrong credit line")
        for row in (17, 18, 19, 20):
            require(vice.memory(0x0400 + row * 40 + 9, 22) == b" " * 22, "Expected a blank line")

    vice.stop_at(labels["long_delay"])
    check_credits()
    vice.stop_at(labels["kgetin"])
    title = vice.memory(0x0400, 1000)
    vice.keys(b"C")
    vice.stop_at(labels["draw_title"])
    check_credits()
    vice.stop_at(labels["kgetin"])
    require(vice.memory(0xD018)[0] & 0xFE == 0x1C, "Wrong title font")
    require(vice.memory(0x0400, 1000) == title, "Title changed after credits")
    require(value("ntsc") == int(standard == "ntsc"), "Wrong SID clock")
    require(
        vice.memory(0x0314, 2) == labels["irq_tick"].to_bytes(2, "little"),
        "Game IRQ was not installed",
    )
    raw = PROGRAM.read_bytes()
    start = labels["game_data"]
    require(
        vice.memory(start, 0x3800 - start) == raw[2 + start - 0x0801 :],
        "Loaded game data differs from the PRG",
    )
    if image.suffix == ".d64":
        vice.joystick(FIRE)
        level = 1
    else:
        vice.keys(b" \x85")
        level = 2
    vice.stop_at(labels["game_pass"])
    vice.joystick()
    require(value("nguards") == level, "Wrong number of guards")
    require(position() == (1, 19), "Wrong starting cell")
    for direction, goal in [(DOWN, (3, 19)), (LEFT, (3, 18)), (RIGHT, (3, 19)), (UP, (1, 19))]:
        vice.joystick(direction)
        for _ in range(32):
            vice.stop_at(labels["player_anim"])
            if position() == goal:
                break
        require(position() == goal, f"Expected {goal}, got {position()}")
    print(f"{standard.upper()} {image.suffix[1:].upper()} passed at level {level}")


def main():
    for standard in ("pal", "ntsc"):
        for image in (PROGRAM, PROGRAM.with_suffix(".d64")):
            with tempfile.TemporaryFile() as log:
                try:
                    with emulator(image, standard, log) as vice:
                        play(vice, image, standard)
                except Exception:
                    log.seek(0)
                    print(log.read().decode(errors="replace")[-2000:])
                    raise


if __name__ == "__main__":
    main()
