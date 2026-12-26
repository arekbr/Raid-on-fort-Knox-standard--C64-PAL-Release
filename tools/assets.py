"""Import the game data and build the C64 animation and sound tables."""

import argparse
import hashlib
from pathlib import Path
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "fort-knox.dat"
HEADER = ROOT / "build" / "tables.h"
# C64 program data stays at fixed addresses so a release can rebuild itself.
MEDIA = 0x2700
CHARSET = 0x3000
VIC20_PRG_SHA = "04492c7640886785ac6ec472e22bb67aabc8259d427651131772fb29b7e6b281"
DATA_SHA = "1b1cfe7e10623cb6484370987c9f97250bc879d6bef8241264c63e392328f6f3"

# VIC-20 addresses and lengths, in the order used by the data file.
BLOCKS = (
    ("charset", 0x2B5B, 2048),
    ("splash", 0x335C, 506),
    ("title", 0x2559, 506),
    ("map0", 0x275A, 506),
    ("map1", 0x295A, 506),
    ("special", 0x2387, 4),
    ("animbase", 0x238B, 4),
    ("ganim", 0x2397, 66),
    ("turn", 0x23E1, 8),
    ("reverse", 0x23E9, 4),
    ("panim", 0x23ED, 66),
    ("deathanim", 0x242F, 16),
    ("guardinit", 0x243F, 32),
    ("barparts", 0x2551, 8),
    ("text_bonus", 0x245F, 26),
    ("text_over", 0x2479, 26),
)


def read_data(path):
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            with archive.open("raid-on-fort-knox-c64.prg") as program:
                raw = program.read(65538)
    else:
        raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() == VIC20_PRG_SHA:
        base = int.from_bytes(raw[:2], "little") - 2
        raw = b"".join(raw[start - base : start - base + size] for _, start, size in BLOCKS)
    elif raw[:2] == b"\x01\x08":
        base = 0x0801 - 2
        size = sum(size for _, _, size in BLOCKS[1:])
        raw = raw[CHARSET - base : CHARSET - base + 2048] + raw[MEDIA - base : MEDIA - base + size]
    if hashlib.sha256(raw).hexdigest() != DATA_SHA:
        raise ValueError(f"{path.name} does not match the supported PRG or data file")
    return raw


def array(values, width=12):
    return ",\n".join(
        "    " + ", ".join(map(str, values[i : i + width])) for i in range(0, len(values), width)
    )


def sid_tables(clock, suffix):
    # The VIC-20 clock sets the pitch. Scale the SID phase increment for
    # the host clock. A divider of zero wraps to 128 on the VIC.
    vic = 1108405
    dividers = [(127 - n) or 128 for n in range(128)]

    def phase(divisor, bits):
        return min(65535, round(vic * (1 << bits) / (divisor * clock)))

    yield f"static const unsigned vicfreq{suffix}[3][128] = {{"
    for shift in (4, 3, 2):
        tones = [phase(d * (1 << shift) * 16, 24) for d in dividers]
        yield "{\n" + array(tones) + "\n},"
    yield "};"
    # The SID noise register advances on a rising edge of oscillator bit 19.
    yield f"static const unsigned noisefreq{suffix}[128] = {{"
    yield array([phase(2 * d, 20) for d in dividers])
    yield "};"


def credit_tables(splash):
    # The game still uses the original character set. Add just the lowercase
    # letters in Oscar64 to a second character set for the opening page.
    letters = {
        "a": "000038043c443c00",
        "c": "0000384040443800",
        "r": "0000586440404000",
        "s": "00003c4038047800",
    }
    first = 104
    codes = {c: first + i for i, c in enumerate(letters)}
    codes.update({chr(64 + i): i for i in range(1, 27)})

    def line(text):
        if len(text) > 22:
            raise ValueError(f"Credits line too long: {text}")
        return bytes(codes[c] if c.isalpha() else ord(c) for c in text.center(22))

    page = bytearray(b" " * (22 * 23))
    page[22 : 12 * 22] = splash[4 * 22 : 15 * 22]
    for row, text in (
        (13, "ORIGINAL VIC-20 GAME"),
        (14, "BY JOHN MOYNIHAN"),
        (15, "(C) COMMODORE 1982"),
        (20, "BUILT WITH Oscar64"),
    ):
        page[row * 22 : (row + 1) * 22] = line(text)

    yield f"#define CREDIT_FIRST {first}"
    for name, data, width in (
        ("credit_letters", bytes.fromhex("".join(letters.values())), 8),
        ("credit_page", page, 22),
        ("credit_hint", line("HOLD C FOR CREDITS"), 22),
    ):
        yield f"static const unsigned char {name}[{len(data)}] = {{"
        yield array(data, width)
        yield "};"


def tables(raw):
    data = {}
    offset = 0
    for name, _, size in BLOCKS:
        data[name] = raw[offset : offset + size]
        offset += size

    # Keep one copy of the input tables in the PRG. The layout is all bytes.
    yield "struct GameData {"
    for name, _, size in BLOCKS[1:]:
        yield f"    unsigned char {name}[{size}];"
    yield "};"
    yield "#pragma data(media)"
    yield "const struct GameData game_data = {"
    offset = BLOCKS[0][2]
    for _, _, size in BLOCKS[1:]:
        yield f'{{\n#embed {size} {offset} "../assets/fort-knox.dat"\n}},'
        offset += size
    yield "};"
    yield "#pragma data(data)"

    yield from credit_tables(data["splash"])

    guards = data["guardinit"]
    positions = [(guards[i] | guards[8 + i] << 8) - 0x1000 for i in range(8)]
    data["guard_row"] = [p // 22 for p in positions]
    data["guard_col"] = [p % 22 for p in positions]

    # The two messages are stored backwards with PETSCII cursor controls.
    for name in ("text_bonus", "text_over"):
        message = data[name][::-1]
        text = [c for c in message if c not in (0x93, 0x13, 0x11, 0x1D)]
        data[name] = [c - 64 if 65 <= c <= 90 else c for c in text]
        yield f"#define {name.upper()}_ROW {message.count(0x11)}"
        yield f"#define {name.upper()}_COL {message.count(0x1D)}"
        yield f"#define {name.upper()}_LEN {len(text)}"

    for name in ("guard_row", "guard_col", "text_bonus", "text_over"):
        values = data[name]
        yield f"static const unsigned char {name}[{len(values)}] = {{"
        yield array(values)
        yield "};"
    yield from sid_tables(985248, "")
    yield from sid_tables(1022730, "_ntsc")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        type=Path,
        help="Player ZIP, C64 PRG, VIC-20 PRG or fort-knox.dat to import",
    )
    args = parser.parse_args()
    try:
        raw = read_data(args.source or ASSETS)
        if args.source:
            ASSETS.parent.mkdir(exist_ok=True)
            if ASSETS.exists() and ASSETS.read_bytes() != raw:
                raise ValueError("Move the existing assets/fort-knox.dat before importing")
            if not ASSETS.exists():
                ASSETS.write_bytes(raw)
            print(f"Verified {len(raw)} bytes in assets/fort-knox.dat")
        else:
            HEADER.parent.mkdir(exist_ok=True)
            HEADER.write_bytes(("\n".join(tables(raw)) + "\n").encode("ascii"))
    except (BadZipFile, KeyError, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
