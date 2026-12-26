OSCAR64 ?= oscar64
PYTHON ?= python3
C1541 ?= c1541
X64SC ?= x64sc

NAME := raid-on-fort-knox-c64
VERSION := 1.0
BASE := build/$(NAME)
PRG := $(BASE).prg
D64 := $(BASE).d64
ZIP := $(BASE)-$(VERSION).zip
DATA := assets/fort-knox.dat

.DELETE_ON_ERROR:
.PHONY: all disk check smoke release clean

all: $(PRG)

$(DATA):
	$(PYTHON) tools/assets.py release/$(NAME)-$(VERSION).zip

build/tables.h: $(DATA) tools/assets.py
	$(PYTHON) tools/assets.py

# Oscar64 writes the program and the symbol table in one pass.
ifeq ($(wildcard $(BASE).lbl),)
.PHONY: symbols
$(PRG): symbols
endif

$(PRG): src/main.c build/tables.h $(DATA) Makefile
	"$(OSCAR64)" -n -O2 -g -tf=prg -tm=c64 -o=$@ src/main.c

disk: $(D64)

$(D64): $(PRG)
	"$(C1541)" -format "fort knox,64" d64 $@ -write $< "fort knox"

check: $(PRG)
	$(PYTHON) tests/test_game.py

smoke: $(D64)
	X64SC="$(X64SC)" $(PYTHON) tests/vice.py

release: check smoke
	$(PYTHON) tools/release.py --c1541 "$(C1541)" "$(ZIP)"

clean:
	$(RM) $(PRG) $(D64) $(ZIP) build/SHA256SUMS build/tables.h
	$(RM) $(addprefix $(BASE).,asm dbj int lbl map)
