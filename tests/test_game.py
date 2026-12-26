"""Run the linked C64 program against a small KERNAL and CIA test fixture."""

import os
import unittest
from collections import deque
from pathlib import Path
from zipfile import ZipFile

from py65.devices.mpu6502 import MPU

BUILD = Path(os.environ.get("BUILD", "build"))
PROGRAM = BUILD / "raid-on-fort-knox-c64.prg"
SPACE, F1 = 0x20, 0x85
UP, LEFT, RIGHT, DOWN = range(4)
STEPS = (-40, -1, 1, 40)
JOYSTICK = (1, 4, 8, 2)
KEYS = (41, 42, 50, 44)
WALL, GOLD, HALF = 0x5C, 0x51, 0x57
GETIN, KEY_COUNT, KEY_BUFFER = 0xFFE4, 0xC6, 0x0277
JOY2 = 0xDC00


def cell(row, column):
    return 0x0400 + (row + 1) * 40 + column + 9


class Machine:
    """Use real 6502 code for game logic. Skip waits and supply one IRQ per step."""

    def __init__(self, pal=True):
        self.sym = {}
        for line in PROGRAM.with_suffix(".lbl").read_text().splitlines():
            _, address, name = line.split()
            self.sym[name.lstrip(".")] = int(address, 16)
        raw = PROGRAM.read_bytes()
        if raw[:2] != b"\x01\x08" or raw[6:11] != b"\x9e2061":
            raise ValueError("Expected a BASIC program with SYS 2061")
        self.ram = ram = bytearray(65536)
        ram[0x0801 : 0x0801 + len(raw) - 2] = raw[2:]
        ram[0x02A6] = int(pal)
        ram[0xCB] = 64
        ram[JOY2] = 0xFF
        ram[0xD015] = 0xFF
        # The KERNAL saves A, X and Y before entering the IRQ vector at $0314.
        ram[0xFFFE:] = b"\x00\xf0"
        ram[0xF000:0xF008] = bytes.fromhex("48 8a 48 98 48 6c 14 03")
        ram[0xEA31:0xEA37] = bytes.fromhex("68 a8 68 aa 68 40")
        self.cpu = MPU(memory=ram, pc=0x080D)
        self.cpu.sp = 0xF6
        self.cpu.p &= ~self.cpu.INTERRUPT
        self.polls = 0
        self.delays = 0
        self.sweeps = 0

    def __getitem__(self, name):
        return self.ram[self.sym[name]]

    def __setitem__(self, name, value):
        self.ram[self.sym[name]] = value

    def put(self, address, data):
        self.ram[address : address + len(data)] = data

    def queue(self, *keys):
        self.put(KEY_BUFFER, keys)
        self.ram[KEY_COUNT] = len(keys)

    def step(self):
        cpu, ram = self.cpu, self.ram
        if cpu.pc == GETIN:
            self.polls += 1
            cpu.a = 0
            if ram[KEY_COUNT]:
                cpu.a = ram[KEY_BUFFER]
                ram[KEY_COUNT] -= 1
                n = ram[KEY_COUNT]
                ram[KEY_BUFFER : KEY_BUFFER + n] = ram[KEY_BUFFER + 1 : KEY_BUFFER + 1 + n]
            cpu.x, cpu.y = 0xA5, 0x5A
        elif cpu.pc == self.sym["long_delay"]:
            self.delays += 1
            ram[0xA2] = (ram[0xA2] + 18) & 255
        elif cpu.pc == self.sym["sweep_delay"]:
            self.sweeps += 1
        else:
            cpu.step()
            return
        cpu.pc = (cpu.stPopWord() + 1) & 0xFFFF

    def until(self, condition, limit=160000):
        for _ in range(limit):
            if condition():
                return
            self.step()
        raise AssertionError(f"Program timed out at ${self.cpu.pc:04x}")

    def at(self, label):
        address = self.sym[label]
        self.until(lambda: self.cpu.pc == address)

    def title(self):
        self.until(lambda: self.ram[cell(21, 21)] == 0x1D)

    def ready(self):
        self.until(lambda: self.polls >= 24 and self.cpu.pc == GETIN)

    def start(self, level=1):
        self.ready()
        self.queue(*([SPACE] * (level - 1)), F1)
        self.at("game_pass")

    def tick(self, direction=None, key=None, freeze_guards=False):
        if freeze_guards:
            self.ram[self.sym["tm"] + 1] = 255
        self.ram[0xCB] = 64 if key is None else KEYS[key]
        self.ram[JOY2] = 255 if direction is None else 255 ^ JOYSTICK[direction]
        self.ram[0xA2] = (self.ram[0xA2] + 1) & 255
        self.cpu.irq()
        self.at("game_pass")
        self.step()
        self.at("game_pass")

    def position(self):
        return self.cpu.WordAt(self.sym["pp"])


class DownloadTests(unittest.TestCase):
    def test_player_zip(self):
        root = Path(__file__).resolve().parents[1]
        with ZipFile(root / "release" / "raid-on-fort-knox-c64-1.0.zip") as archive:
            self.assertEqual(archive.read(PROGRAM.name)[:2], b"\x01\x08")
            self.assertEqual(len(archive.read(PROGRAM.with_suffix(".d64").name)), 174848)
            guide = archive.read("PLAY.txt")
            self.assertEqual(guide, (root / "PLAY.txt").read_bytes())
            self.assertIn(b"John Moynihan", guide)
            license_file = root / "licenses" / "GPL-3.0.txt"
            self.assertEqual(archive.read(license_file.name), license_file.read_bytes())


class GameTests(unittest.TestCase):
    def test_boot(self):
        game = Machine()
        game.ready()
        self.assertEqual(game.delays, 4)
        self.assertEqual(game.ram[0xD015], 0)
        self.assertEqual(game.ram[0xD018] & 0xFE, 0x1C)
        self.assertEqual(game.cpu.WordAt(0x314), game.sym["irq_tick"])
        self.assertEqual(game.ram[0xCC], 1)
        for column in (5, 13):
            start = cell(3, column)
            self.assertEqual(game.ram[start : start + 5], b"0000 ")

    def test_credits(self):
        def row(n):
            start = cell(n, 0)
            return game.ram[start : start + 22]

        def code(c):
            if c.islower():
                return 104 + "acrs".index(c)
            return ord(c) & 63

        def check_page():
            self.assertEqual(game.ram[0xD018] & 0xFE, 0x1E)
            for n, text in (
                (13, "ORIGINAL VIC-20 GAME"),
                (14, "BY JOHN MOYNIHAN"),
                (15, "(C) COMMODORE 1982"),
                (16, ""),
                (17, ""),
                (18, ""),
                (19, ""),
                (20, "BUILT WITH Oscar64"),
            ):
                expected = bytes(map(code, text.center(22)))
                self.assertEqual(row(n), expected)
                for c in set(expected) - {32}:
                    glyph = 0x3800 + c * 8
                    self.assertTrue(any(game.ram[glyph : glyph + 8]))

        game = Machine()
        game.at("long_delay")
        check_page()
        game.ready()
        game.queue(SPACE, 0x1D, 0x11, ord("C"))
        game.ram[0xCB] = 20
        game.until(lambda: game.ram[0xD018] == 0x1E and game.ram[0xD011] & 16)
        for _ in range(1000):
            game.step()
        check_page()
        game.ram[0xCB] = 64
        game.ready()
        self.assertEqual(game.ram[0xD018] & 0xFE, 0x1C)
        self.assertEqual(game.ram[0xD016] & 7, 1)
        self.assertEqual(game.ram[0xD011] & 7, 4)
        self.assertEqual(game.ram[cell(21, 20)], ord("2"))
        self.assertEqual(row(17), bytes(map(code, "HOLD C FOR CREDITS".center(22))))

        game.ram[0xCB] = 20
        game.queue(ord("C"), SPACE, F1)
        game.at("game_pass")
        self.assertEqual(game["level"], 3)
        self.assertEqual(game.ram[0xD018] & 0xFE, 0x1C)

    def test_fire_from_credits(self):
        game = Machine()
        game.ready()
        game.ram[0xCB] = 20
        game.queue(SPACE, ord("C"))
        game.until(lambda: game.ram[0xD018] == 0x1E and game.ram[0xD011] & 16)
        game.ram[JOY2] &= ~16
        game.at("draw_title")
        game.ram[JOY2] |= 16
        game.at("game_pass")
        self.assertEqual(game["nguards"], 2)
        self.assertEqual(game.ram[0xD018] & 0xFE, 0x1C)

    def test_high_score(self):
        for last, high in (
            (12340, 12349),
            (12349, 12340),
            (12345, 12345),
            (0, 9),
            (20000, 19999),
            (9999, 10000),
        ):
            with self.subTest(last=last, high=high):
                game = Machine()
                game.at("front_end")
                game.put(game.sym["sv"], f"{last:05}".encode())
                game.put(game.sym["sv"] + 16, f"{high:05}".encode())
                game.ready()
                for column, score in ((5, last), (13, max(high, last))):
                    start = cell(3, column)
                    self.assertEqual(game.ram[start : start + 5], f"{score:05}".encode())

    def test_early_f1(self):
        game = Machine()
        game.title()
        game.queue(F1)
        game.at("game_pass")
        self.assertEqual(game.position(), cell(1, 19))

    def test_fire_while_title_appears(self):
        game = Machine()
        game.title()
        game.ram[JOY2] &= ~16
        game.until(lambda: game.cpu.pc in (game.sym["game_pass"], game.sym["long_delay"]))
        game.ram[JOY2] |= 16
        self.assertEqual(game.cpu.pc, game.sym["game_pass"])

    def test_buffered_space_and_start(self):
        for level in range(1, 5):
            with self.subTest(level=level):
                game = Machine()
                game.start(level)
                self.assertEqual(game["level"], level)
                self.assertEqual(game["nguards"], level)
                self.assertEqual(game["barperiod"], 9 - level)
                v = game.sym["vault"]
                self.assertEqual(game.ram[v : v + 3], bytes([level] * 3))

    def test_selection_wraps(self):
        game = Machine()
        game.title()
        game.queue(SPACE, SPACE, SPACE, SPACE, SPACE)
        game.ready()
        self.assertEqual(game.ram[cell(21, 20)], ord("2"))
        self.assertEqual(game["level"], 2)

    def test_discard_input_from_splash(self):
        game = Machine()
        game.at("long_delay")
        game.queue(SPACE, F1)
        game.ready()
        self.assertEqual(game["level"], 1)

    def test_controls(self):
        for keyboard in (False, True):
            with self.subTest(keyboard=keyboard):
                game = Machine()
                game.start()
                for direction, target in [
                    (DOWN, (3, 19)),
                    (LEFT, (3, 18)),
                    (RIGHT, (3, 19)),
                    (UP, (1, 19)),
                ]:
                    for _ in range(32):
                        if keyboard:
                            game.tick(key=direction)
                        else:
                            game.tick(direction, key=direction ^ 3)
                        if game.position() == cell(*target):
                            break
                    self.assertEqual(game.position(), cell(*target))
                    self.assertEqual(game["pdir"], direction)

    def test_title_adjustment(self):
        game = Machine()
        game.ready()
        for i in range(1, 10):
            game.queue(0x1D, 0x11)
            game.until(lambda end=game.polls + 2: game.polls >= end and game.cpu.pc == GETIN)
            self.assertEqual(game.ram[0xD016], i % 8)
            self.assertEqual(game.ram[0xD011], 0x10 | ((3 + i) % 8))
        for row in range(25):
            for col in range(40):
                if not (1 <= row <= 23 and 9 <= col <= 30):
                    self.assertEqual(game.ram[0x400 + 40 * row + col], WALL)

    def test_lost_cargo_and_restart(self):
        game = Machine()
        game.start(3)
        vault = game.sym["vault"]
        game.put(vault, [2, 1, 3])
        game.put(game.sym["sv"], b"01239")
        game["carry"] = 1
        for remaining in (1, 0, -1):
            # Put a guard in the next cell and let the normal collision
            # handler, death sequence and restart run to completion.
            game.put(game.sym["pp"], cell(5, 19).to_bytes(2, "little"))
            game["pcount"] = 0
            game["pdir"] = UP
            game["tm"] = 0
            game.ram[cell(4, 19)] = 0xC0
            game.step()
            if remaining >= 0:
                game.at("game_pass")
                self.assertEqual(game["lives"], remaining)
                self.assertEqual(game["carry"], 0)
                self.assertEqual(game.position(), cell(1, 19))
                self.assertEqual(list(game.ram[vault : vault + 3]), [2, 1, 3])
                self.assertEqual(game.ram[cell(9, 6)], GOLD)
                self.assertEqual(game.ram[cell(11, 6)], HALF)
            else:
                game.at("front_end")
                text = cell(10, 6)
                self.assertEqual(game.ram[text : text + 9], b"\x07\x01\x0d\x05 \x0f\x16\x05\x12")
        game.ready()
        self.assertEqual(game.ram[cell(21, 20)], ord("3"))
        for column in (5, 13):
            start = cell(3, column)
            self.assertEqual(game.ram[start : start + 5], b"01239")
        game.queue(F1)
        game.at("game_pass")
        self.assertEqual(game["lives"], 2)
        self.assertEqual(game["nguards"], 3)
        self.assertEqual(list(game.ram[vault : vault + 3]), [3, 3, 3])
        self.assertEqual(game.ram[game.sym["sv"] : game.sym["sv"] + 5], b"00000")

    def test_guard_contact(self):
        # The player spans two cells during a step. A guard can hit either
        # half, but can safely enter the trailing cell once it clears.
        for row, direction, phase, lives in ((4, UP, 7, 1), (1, DOWN, 7, 1), (1, DOWN, 2, 2)):
            with self.subTest(row=row, phase=phase):
                game = Machine()
                game.start()
                for _ in range(24):
                    if game.position() == cell(3, 19) and game["pcount"] == phase:
                        break
                    game.tick(DOWN, freeze_guards=True)
                self.assertEqual(game.position(), cell(3, 19))
                self.assertEqual(game["pcount"], phase)
                game.put(game.sym["gpos"], cell(row, 19).to_bytes(2, "little"))
                game["gdir"] = direction
                game.ram[game.sym["tm"] + 1] = 0
                game.tick()
                self.assertEqual(game["lives"], lives)
                self.assertEqual(game.position(), cell(1 if lives == 1 else 3, 19))
                if lives == 2:
                    self.assertEqual(game.cpu.WordAt(game.sym["gpos"]), cell(2, 19))

    def test_score_carry_and_wrap(self):
        for initial, points, expected in [(999, 1, 1000), (99999, 1, 0), (9876, 159, 10035)]:
            with self.subTest(initial=initial):
                game = Machine()
                game.start()
                score = game.sym["sv"]
                game.put(score, f"{initial:05}".encode())
                game["pcount"] = 0
                game["bar"] = points
                game["carry"] = 1
                game["vidx"] = 0
                game.tick()
                self.assertEqual(game.ram[score : score + 5], f"{expected:05}".encode())
                self.assertEqual(game["lives"], 2)
                self.assertEqual(game["vault"], 0)

    def test_sid_clock(self):
        readings = []
        for pal, clock in [(True, 985248), (False, 1022730)]:
            game = Machine(pal)
            game.start()
            game.tick()
            self.assertEqual(game.ram[0xD40B], 0x41)
            readings.append(game.cpu.WordAt(0xD407) * clock / (1 << 24))
        self.assertAlmostEqual(*readings, delta=0.1)

    def test_timeout(self):
        game = Machine()
        game.start()
        game["carry"] = 1
        game["vidx"] = 0
        game["bar"] = 1
        game.tick()
        self.assertEqual(game["bar"], 0)
        self.assertEqual(game["gspeed"], 1)
        self.assertEqual(game["carry"], 1)
        # Reaching the bank after time expires still clears the vault.
        game.tick()
        self.assertEqual(game["gspeed"], 3)
        self.assertEqual(game["carry"], 0)
        self.assertEqual(game["vault"], 0)
        self.assertEqual(game.ram[game.sym["sv"] : game.sym["sv"] + 5], b"00000")

    def test_all_vaults_at_seven_guards(self):
        for layout in (0, 1):
            with self.subTest(layout=layout):
                self.collect_all(layout)

    def collect_all(self, layout):
        game = Machine()
        game.ready()
        game.queue(F1)
        game.at("level_start")
        game["pal"] = layout
        game["nguards"] = 7
        vault = game.sym["vault"]
        game.put(vault, [7, 7, 7])
        game.at("game_pass")
        ram = game.ram

        def route():
            # Only the initial state and the guard timer are set by the test.
            # All pickups, deposits and the maze change must come from movement.
            goals = (
                {cell(0, 19)}
                if game["carry"]
                else {
                    cell(y, x)
                    for y in (9, 11, 13)
                    for x in (4, 5, 6)
                    if ram[cell(y, x)] in (GOLD, HALF)
                }
            )
            counts = list(ram[vault : vault + 3])
            self.assertTrue(goals, f"No gold on screen with {counts} bars left")
            seen = {game.position()}
            queue = deque([(game.position(), None)])
            while queue:
                here, first = queue.popleft()
                for direction, offset in enumerate(STEPS):
                    there = here + offset
                    move = direction if first is None else first
                    if there in goals:
                        return move
                    if ram[there] == SPACE and there not in seen:
                        seen.add(there)
                        queue.append((there, move))
            self.fail(f"No route from {game.position():04x} to {goals}")

        delivered = [0, 0, 0]
        for _ in range(16000):
            carrying = game["carry"]
            before = int(ram[game.sym["sv"] : game.sym["sv"] + 5])
            points = game["bar"]
            move = None if game["pcount"] else route()
            game.tick(move, freeze_guards=True)
            if carrying and not game["carry"]:
                delivered[carrying - 1] += 1
                bonus = 700 if sum(delivered) == 21 else 0
                after = int(ram[game.sym["sv"] : game.sym["sv"] + 5])
                self.assertEqual(after, before + points + bonus)
            if game["pal"] != layout:
                break
        self.assertEqual(delivered, [7, 7, 7])
        self.assertEqual(game["pal"], layout + 1)
        self.assertEqual(game["nguards"], 7)
        self.assertEqual(game["lives"], 2)
        self.assertEqual(list(ram[vault : vault + 3]), [7, 7, 7])
        self.assertEqual(game.sweeps, 21 * 128 + 20 * 129)


if __name__ == "__main__":
    unittest.main(verbosity=2)
