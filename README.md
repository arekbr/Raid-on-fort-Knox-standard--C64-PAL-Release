# Raid on Fort Knox

**Standard Edition 1.0 for the Commodore 64 · PAL and NTSC · One player**

[**Download the game**](release/raid-on-fort-knox-c64-1.0.zip?raw=1) · [Player guide](PLAY.txt) · [SHA-256](release/SHA256SUMS)

Three vaults, three lives and one way out. Carry the gold back to the dollar
sign, one bar at a time. The guards get faster as soon as you pick up a bar.
Empty all three vaults to earn a bonus and move on to the next maze.

The C64 port keeps the two mazes and the 60 Hz game clock of the VIC-20
game. The playfield is 22 characters wide and 23 rows high. The game selects
the PAL or NTSC pitch tables for the SID at startup.

<p>
  <img src="docs/title.png" width="49%" alt="Title screen, controls and level selection">
  <img src="docs/maze.png" width="49%" alt="Returning with a gold bar while a guard patrols the first maze">
</p>

## Play

Unpack the player ZIP and autostart the PRG or D64 in VICE. On a C64 with
a disk drive, insert the game disk in drive 8 and enter these commands,
pressing Return after each line.

```text
LOAD"FORT KNOX",8,1
RUN
```

| Action | Joystick in port 2 | C64 keyboard |
| --- | --- | --- |
| Choose a starting level from 1 to 4 | | Space |
| Start | Fire | F1 |
| Read credits | | Hold C on the title screen |
| Move | Stick | P up, L left, semicolon right, period down |

Start by heading down the shaft on the right. Hold a direction as you approach
a junction to take the turn. See [the player guide](PLAY.txt) for scoring,
the timer and screen adjustment.

## Build

Use GNU Make, Python 3.10 or later and [Oscar64 revision 4a19987](https://github.com/drmortalwombat/oscar64/tree/4a19987a3cf788f2b5ce98464396f944e795867e)
with the headers from the same revision. The game is written in C with a
6502 interrupt handler in [src/main.c](src/main.c).

Run `make` from the repository root. The first build reads the character set,
maps and animation data from the PRG in the [player ZIP](release/raid-on-fort-knox-c64-1.0.zip).
The importer checks their SHA-256 digest and saves them in `assets/fort-knox.dat`.

```sh
make
```

The program is written to `build/raid-on-fort-knox-c64.prg`. Run `make disk`
to create the D64 with VICE's `c1541`. Use `make clean` to remove build
products and keep the imported data.

## Test and package

`make check` runs the compiled game in a 6502 test harness. It covers controls,
collisions, scoring and all 21 deliveries in each maze at maximum difficulty
with the guards held still. The only Python dependency for these tests is py65.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install py65==1.2.0
make check
```

`make smoke` boots the PRG and D64 in VICE on both PAL and NTSC and checks
the credits, start controls and all four directions. Use VICE 3.10 with
`x64sc`, the C64 and 1541 ROMs and binary monitor support.

`make release` runs both test suites, reads the program back from the disk
image and writes the player ZIP and `SHA256SUMS` to `build/`. Set `OSCAR64`,
`PYTHON`, `C1541` or `X64SC` on the Make command line to override a tool path.

The digest of the 1.0 download is in [release/SHA256SUMS](release/SHA256SUMS).

## Credits

**John Moynihan** developed the original *Raid on Fort Knox* for the VIC-20.
The *VIC-20 Contract Report - ROM Cartridge Software* dated May 5, 1982
lists Moynihan as the developer of cartridge VIC 1913 and identifies
*Bank Robber* as the game's earlier title.

Original VIC-20 game (C) Commodore 1982.

[Oscar64](https://github.com/drmortalwombat/oscar64) by **drmortalwombat and contributors** compiles the game.
The [license supplied with Oscar64](licenses/GPL-3.0.txt) is included in the player ZIP.

Hold **C** on the title screen to read the [credits](docs/credits.png).
Release it to return to the same level selection.

## License

Our own code in this repository is available under the [MIT License](LICENSE). That covers the source, tools, tests and build files.

The license does not cover the Raid on Fort Knox name, graphics, sound or maze data, including the copies in the player ZIP and the screenshots. Rights in the original game belong to their owners. Original game (C) Commodore 1982. This is a free fan-made port, not affiliated with or endorsed by Commodore.

Oscar64 keeps its own license: [licenses/GPL-3.0.txt](licenses/GPL-3.0.txt).
