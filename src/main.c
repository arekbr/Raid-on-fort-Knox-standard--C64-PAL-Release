// Raid on Fort Knox for the Commodore 64
// Original VIC-20 game developed by John Moynihan.
// (C) Commodore 1982.
// Built with Oscar64 by drmortalwombat and contributors.
//
// The central 22 x 23 character window doubles as the collision map.
// Four countdowns follow the KERNAL clock independently of the raster.

#include <c64/vic.h>
#include <c64/sid.h>

#pragma stacksize(512)
#pragma heapsize(0)
#pragma region(main, 0x0880, 0x2700, , , { code, data, bss, heap, stack })
#pragma section(media, 0)
#pragma region(media, 0x2700, 0x3000, , , { media })
#pragma section(charset, 0)
#pragma region(charset, 0x3000, 0x3800, , , { charset })

#pragma data(charset)
const char charset_rom[2048] = {
#embed 2048 0 "../assets/fort-knox.dat"
};
#pragma data(data)

#include "../build/tables.h"

#define SCREEN ((char *)0x0400)
#define CREDIT_FONT ((char *)0x3800)
#define SCREEN_FONT(font) (0x10 | (((unsigned)(font) >> 10) & 0x0e))
#define COLOR_OFS 0xd400u
#define COLOR_AT(p) ((char *)((unsigned)(p) + COLOR_OFS))
#define WIN_X 9
#define WIN_Y 1
#define CELL(r, c) (SCREEN + (unsigned)((r) + WIN_Y) * 40 + (c) + WIN_X)

#define VIDEO_PAL (*(volatile char *)0x02a6)
#define KEY_COUNT (*(volatile char *)0xc6)
#define JIFFY (*(volatile char *)0xa2)
#define KEYCODE (*(volatile char *)0xcb)
#define SHFLOCK (*(volatile char *)0x0291)
#define JOY2 (*(volatile char *)0xdc00)
#define TA_LO (*(volatile char *)0xdd04)
#define TA_HI (*(volatile char *)0xdd05)
#define T_ICR (*(volatile char *)0xdd0d)
#define T_CRA (*(volatile char *)0xdd0e)

#define TILE_SPACE 0x20
#define TILE_WALL 0x5c
#define TILE_HALF 0x57
#define TILE_GOLD 0x51
#define TILE_LIFE 0x80

#define BLACK 0
#define COL_TEXT 2
#define COL_PLAYER 6
#define COL_CARRY 5
#define COL_GOLD 7
#define COL_KERNAL_TEXT 6

#define LONG_DELAY_JIFFIES 18

#define SWEEP_PAL 1028
#define SWEEP_NTSC 1074

static char ntsc;
static unsigned sweep_cycles;

// Direction order for input, movement and animation is up, left, right, down.
static const signed char dirofs[4] = {-40, -1, 1, 40};
static const signed char backofs[4] = {40, 1, -1, -40};

// C64 matrix codes for P, L, semicolon and period.
static const char keytab[4] = {41, 42, 50, 44};

// Player, guards, siren and bonus bar. The IRQ decrements each active timer.
volatile char tm[4];

char *pp;            // Player cell in screen RAM
char pcolor;
char *gpos[8];
char gdir[8];
char gphase[8];
char carry;          // Zero when empty, otherwise vault index plus one
char pcount;
char pdir;
signed char lives;
char pal;            // Maze colour index, with bit 0 selecting the layout
char vidx;
char vault[3];
char sirenlen;
char sirenpos;

char bar;
char level;
char gspeed;
char barperiod;
char nguards;

// The units digit overlaps the blank at the start of the title score line.
// Both counters show four zeros and a space only on the first cold start.
char sv[26];
#define SCORE sv
#define LINE (sv + 4)
#define LASTS (sv + 8)
#define HISCORE (sv + 16)

static char xshift, yshift = 3;
static char getin_result;

enum { F_NONE, F_DEATH, F_NEXT };
static char flow;

__asm irq_tick
{
		ldx #3
l1:		lda tm, x
		beq l2
		dec tm, x
l2:		dex
		bpl l1
		jmp $ea31
}

// The third SID voice switches from a pulse wave to noise during effects.
static void snd_tone(char v, char val)
{
	if (val & 0x80)
	{
		char index = val & 0x7f;
		sid.voices[v].freq = ntsc ? vicfreq_ntsc[v][index] : vicfreq[v][index];
		sid.voices[v].ctrl = SID_CTRL_RECT | SID_CTRL_GATE;
	}
	else
		sid.voices[v].ctrl = SID_CTRL_RECT;
}

static void snd_noise(char val)
{
	if (val & 0x80)
	{
		char index = val & 0x7f;
		sid.voices[2].freq = ntsc ? noisefreq_ntsc[index] : noisefreq[index];
		sid.voices[2].ctrl = SID_CTRL_NOISE | SID_CTRL_GATE;
	}
	else
		sid.voices[2].ctrl = SID_CTRL_NOISE;
}

static inline void snd_vol(char v)
{
	sid.fmodevol = v & 15;
}

static void snd_init(void)
{
	ntsc = !VIDEO_PAL;
	sweep_cycles = ntsc ? SWEEP_NTSC : SWEEP_PAL;
	for (char i = 0; i < 3; i++)
	{
		sid.voices[i].ctrl = 0;
		sid.voices[i].pwm = 0x0800;
		sid.voices[i].attdec = 0x00;
		sid.voices[i].susrel = 0xf0;
	}
	sid.resfilt = 0;
	sid.fmodevol = 0;
}

__noinline void long_delay(void)
{
	for (char n = LONG_DELAY_JIFFIES; n; n--)
	{
		char j = JIFFY;
		while (JIFFY == j)
			;
	}
}

__noinline void sweep_delay(void)
{
	TA_LO = sweep_cycles & 0xff;
	TA_HI = sweep_cycles >> 8;
	T_CRA = 0x19;

	// RESTORE can consume the CIA interrupt flag. Poll the one-shot start bit.
	while (T_CRA & 1)
		;
}

static void set_colors(char border, char back)
{
	vic.color_border = border;
	vic.color_back = back;

	char *s = SCREEN;
	for (char y = 0; y < 25; y++)
	{
		char *c = COLOR_AT(s);
		for (char x = 0; x < 40; x++)
		{
			if (y < WIN_Y || y >= WIN_Y + 23 || x < WIN_X || x >= WIN_X + 22)
			{
				s[x] = TILE_WALL;
				c[x] = border;
			}
		}
		s += 40;
	}
}

static void draw_screen(const char *src, char color)
{
	char *d = CELL(0, 0);
	for (char y = 0; y < 23; y++)
	{
		char *c = COLOR_AT(d);
		for (char x = 0; x < 22; x++)
		{
			d[x] = src[x];
			c[x] = color;
		}
		d += 40;
		src += 22;
	}
}

static void clear_window(void)
{
	char *d = CELL(0, 0);
	for (char y = 0; y < 23; y++)
	{
		char *c = COLOR_AT(d);
		for (char x = 0; x < 22; x++)
		{
			d[x] = TILE_SPACE;
			c[x] = COL_KERNAL_TEXT;
		}
		d += 40;
	}
}

static void draw_lives(void)
{
	char *d = CELL(0, 0);
	for (signed char x = lives; x >= 0; x--)
	{
		d[x] = TILE_LIFE;
		COLOR_AT(d)[x] = BLACK;
	}
}

// Fill each vault from right to left, with two bars per full cell.
static void draw_vaults(void)
{
	vidx = 0;
	do
	{
		char *p = CELL(9 + 2 * vidx, 6);
		char x = vault[vidx];
		for (char j = 0; j < 3; j++)
		{
			char t;
			if (x == 0)
				t = TILE_SPACE;
			else if (x == 1)
			{
				t = TILE_HALF;
				x = 0;
			}
			else
			{
				t = TILE_GOLD;
				x -= 2;
			}
			*p-- = t;
		}
		vidx++;
	} while (vidx < 3);
}

static void draw_bar(void)
{
	char n = bar >> 3;
	char *b = CELL(21, 0);
	for (char x = n; x; x--)
	{
		b[x] = TILE_WALL;
		COLOR_AT(b)[x] = BLACK;
	}
	b[n + 1] = game_data.barparts[bar & 7];
	COLOR_AT(b)[n + 1] = BLACK;
}

static void draw_score(void)
{
	char *d = CELL(0, 12);
	for (signed char x = 4; x >= 0; x--)
		d[x] = SCORE[x];
}

static void put_text(const char *t, char len, char row, char col)
{
	char *d = CELL(row, col);
	for (char i = 0; i < len; i++)
	{
		d[i] = t[i];
		COLOR_AT(d)[i] = COL_KERNAL_TEXT;
	}
}

static void score_inc(signed char x)
{
	for (;;)
	{
		SCORE[x]++;
		if (SCORE[x] != 0x3a)
			return;
		SCORE[x] = 0x30;
		x--;
		if (x < 0)
			return;
	}
}

static void player_anim(char phase)
{
	char idx = (char)(phase << 1) + game_data.animbase[pdir];
	char first = game_data.panim[idx];
	char second = game_data.panim[(char)(idx + 1)];
	*pp = first;
	*COLOR_AT(pp) = pcolor;
	char *b = pp + backofs[pdir];
	*COLOR_AT(b) = pcolor;
	*b = second;
	if (!(pcount & 3))
	{
		snd_vol(15);
		snd_tone(0, 0x80);
	}
	else
		snd_tone(0, 0x00);
	pcount--;
}

static void sweep_setup(void)
{
	snd_vol(15);
	snd_tone(0, 0x0f);
	snd_tone(1, 0x0f);
	snd_tone(2, 0x0f);
}

static void pickup_sound(void)
{
	sweep_setup();
	char x = 0x80;
	do
	{
		snd_noise(x);
		sweep_delay();
		x++;
	} while (x & 0x80);
	snd_noise(x);
}

static void deposit_sound(void)
{
	sweep_setup();

	snd_noise(0);
	sweep_delay();
	// The first silent step plus 128 descending noise periods.
	for (char x = 0xff; x >= 0x80; x--)
	{
		snd_noise(x);
		sweep_delay();
	}
	snd_noise(0);
}

static void vaults_reset(void)
{
	vault[0] = vault[1] = vault[2] = nguards;
}

static inline void player_start_step(void)
{
	pcount = 8;
	player_anim(8);
}

static inline void player_step_back(void)
{
	pp += backofs[pdir];
}

static void take_gold(void)
{
	if (carry)
	{
		player_step_back();
		return;
	}
	char x;
	if (pp >= CELL(13, 0))
		x = 2;
	else if (pp >= CELL(11, 0))
		x = 1;
	else
		x = 0;
	vidx = x;
	carry = x + 1;
	pcolor = COL_CARRY;
	gspeed = 2;
	bar = 0x9f;
	if (*pp == TILE_HALF)
	{
		pickup_sound();
		player_start_step();
	}
	else
	{
		*pp = TILE_HALF;
		pickup_sound();
		player_step_back();
	}
}

static void deposit(void)
{
	if (!carry)
	{
		player_step_back();
		return;
	}
	pcolor = COL_PLAYER;
	gspeed = 3;
	carry = 0;
	if (bar)
	{
		__asm volatile { sei }
		do
		{
			score_inc(4);
			bar--;
			draw_bar();
		} while (bar);
		bar = 0x9f;
		draw_bar();
		*CELL(21, 20) = TILE_WALL;
		bar = 0;
		__asm volatile { cli }
	}
	vault[vidx]--;
	// Three cells hold six bars. Reveal the seventh when only the last
	// pair is due. A redraw after a death may already show both bars.
	if (vault[vidx] == 2)
	{
		char *last = CELL(9 + 2 * vidx, 6);
		if (*last == TILE_HALF)
			*last = TILE_GOLD;
	}
	if (vault[0] + vault[1] + vault[2])
	{
		deposit_sound();
		player_step_back();
		return;
	}

	for (char y = nguards; y; y--)
		score_inc(2);
	clear_window();
	put_text(text_bonus, TEXT_BONUS_LEN, TEXT_BONUS_ROW, TEXT_BONUS_COL);
	if (nguards != 7)
		nguards++;
	pal = (pal + 1) & 3;
	vaults_reset();
	snd_vol(0);
	snd_tone(2, 0);
	long_delay();
	long_delay();
	long_delay();
	long_delay();
	flow = F_NEXT;
}

static void player_tick(void)
{
	if (tm[0])
		return;
	tm[0] = 1;
	if (pcount)
	{
		player_anim(pcount);
		return;
	}

	char j = JOY2;
	signed char want = -1;
	if (!(j & 1))
		want = 0;
	else if (!(j & 2))
		want = 3;
	else if (!(j & 4))
		want = 1;
	else if (!(j & 8))
		want = 2;
	else
	{
		char k = KEYCODE;
		if (k != 64)
			for (signed char x = 3; x >= 0; x--)
				if (k == keytab[x])
				{
					want = x;
					break;
				}
	}
	if (want >= 0 && pp[dirofs[want]] == TILE_SPACE)
		pdir = want;

	pp += dirofs[pdir];
	char t = *pp;
	if (t == TILE_SPACE)
	{
		player_start_step();
		return;
	}
	signed char x = 3;
	while (x >= 0 && t != game_data.special[x])
		x--;
	switch (x)
	{
	case 0:
		player_step_back();
		break;
	case 1:
	case 2:
		take_gold();
		break;
	case 3:
		deposit();
		break;
	default:
		player_anim(pcount);
		bar = 0;
		player_anim(1);
		flow = F_DEATH;
		break;
	}
}

static void guard_turn(char g, char *cur)
{
	char d2 = (char)(gdir[g] << 1);
	char k = JIFFY & 1;
	char x = game_data.turn[d2 + k];
	if (cur[dirofs[x]] == TILE_WALL)
	{
		k = (k + 1) & 1;
		x = game_data.turn[d2 + k];
	}
	gdir[g] = x;
}

static void guard_first(char g, char *p)
{
	*p = game_data.ganim[(char)(game_data.animbase[gdir[g]] + (char)(gphase[g] << 1))];
}

static void guards_tick(void)
{
	if (tm[1])
		return;
	tm[1] = gspeed;
	for (char g = 0; g != nguards; g++)
	{
		char *p = gpos[g];
		char d = gdir[g];
		if (!gphase[g])
		{
			char *n = p + dirofs[d];
			char t = *n;
			if (t == TILE_WALL)
			{
				guard_turn(g, p);
				continue;
			}
			if (t != TILE_SPACE)
			{
				// Odd indices denote the trailing half of the player.
				signed char x = 0x3f;
				while (x >= 0 && t != game_data.panim[(char)(x + 2)])
					x--;
				if (x < 0)
				{
					gdir[g] = game_data.reverse[d];
					continue;
				}
				if (x & 1)
				{
					player_anim(1);
					gphase[g] = 1;
					guard_first(g, n);
					*COLOR_AT(n) = BLACK;
					n[backofs[d]] = TILE_SPACE;
				}
				else
					player_anim(1);
				flow = F_DEATH;
				return;
			}
			p = n;
			gphase[g] = 8;
			gpos[g] = p;
		}
		char idx = (char)(game_data.animbase[d] + (char)(gphase[g] << 1));
		*p = game_data.ganim[idx];
		*COLOR_AT(p) = BLACK;
		char *b = p + backofs[d];
		*COLOR_AT(b) = BLACK;
		*b = game_data.ganim[(char)(idx + 1)];
		gphase[g]--;
	}
}

static void siren_tick(void)
{
	if (tm[2])
		return;
	tm[2] = 1;
	snd_vol(4);
	sirenlen = vault[0] + vault[1] + vault[2] + 5;
	sirenpos++;

	if (sirenpos >= sirenlen)
		sirenpos = 0;
	char v = (char)((char)((char)(nguards + (char)(nguards << 1)) - sirenlen) << 1) + 0xd0 - sirenpos;
	snd_tone(1, v);
	snd_tone(2, v);
}

static void bar_tick(void)
{
	if (tm[3])
		return;
	tm[3] = barperiod;
	if (!bar)
		return;
	bar--;
	if (bar)
	{
		draw_bar();
		return;
	}
	char *b = CELL(21, 0);
	for (char y = 20; y; y--)
	{
		b[y] = TILE_WALL;
		COLOR_AT(b)[y] = (pal + 2) & 7;
	}
	gspeed = 1;
}

__noinline void game_pass(void)
{
	player_tick();
	if (flow)
		return;
	guards_tick();
	if (flow)
		return;
	draw_score();
	siren_tick();
	bar_tick();
}

static void kgetin(void)
{
	__asm volatile {
		jsr $ffe4
		sta getin_result
	}
}

static char get_key(void)
{
	for (;;)
	{
		// Respect the order of queued keys, including SPACE followed by F1.
		kgetin();
		if (getin_result)
			return getin_result;
		if (!(JOY2 & 0x10))
			return 0x85;
	}
}

static void level_apply(void)
{
	if (level > 4)
		level = 1;
	*CELL(21, 20) = 0x30 + level;
	nguards = level;
	pal = level;
	barperiod = 9 - level;
}

static void prepare_credits(void)
{
	// Use the last 2 KB of VIC bank zero. The game tiles remain untouched.
	for (unsigned i = 0; i < sizeof(charset_rom); i++)
		CREDIT_FONT[i] = charset_rom[i];
	for (char i = 0; i < sizeof(credit_letters); i++)
		CREDIT_FONT[CREDIT_FIRST * 8 + i] = credit_letters[i];
}

static void draw_credits(void)
{
	vic.ctrl1 = 0;
	vic.memptr = SCREEN_FONT(CREDIT_FONT);
	draw_screen(credit_page, BLACK);
	set_colors(VCOL_YELLOW, VCOL_ORANGE);
	vic.ctrl1 = VIC_CTRL1_DEN | yshift;
}

static void draw_title(void)
{
	vic.ctrl1 = 0;
	vic.memptr = SCREEN_FONT(charset_rom);
	set_colors(VCOL_CYAN, VCOL_WHITE);
	draw_screen(game_data.title, COL_TEXT);

	*CELL(4, 0) = LINE[21];
	char *row3 = CELL(3, 1);
	for (char i = 20; i; i--)
		row3[i] = LINE[i];
	level_apply();
	for (char i = 0; i < 22; i++)
		CELL(17, 0)[i] = credit_hint[i];
	vic.ctrl1 = VIC_CTRL1_DEN | yshift;
}

__noinline void front_end(void)
{
	lives = 2;
	draw_credits();
	long_delay();
	long_delay();
	long_delay();
	long_delay();

	for (signed char x = 4; x >= 0; x--)
	{
		LASTS[x] = SCORE[x];
		SCORE[x] = 0x30;
	}

	// Compare all five digits before replacing the record.
	char x = 0;
	while (x < 5 && LASTS[x] == HISCORE[x])
		x++;
	if (x < 5 && LASTS[x] > HISCORE[x])
	{
		for (; x < 5; x++)
			HISCORE[x] = LASTS[x];
	}

	// Drop input from the previous game before the title becomes visible.
	KEY_COUNT = 0;
	draw_title();

	for (;;)
	{
		char k = get_key();
		if (k == 0x1d)
		{
			xshift = (xshift + 1) & 7;
			vic.ctrl2 = xshift;
		}
		else if (k == 0x85)
			break;
		else if (k == 0x43)
		{
			draw_credits();
			// Matrix code 20 is C. Leave the next key in the KERNAL queue.
			char fire = 0;
			while (KEYCODE == 20 && !KEY_COUNT)
			{
				if (!(JOY2 & 0x10))
				{
					fire = 1;
					break;
				}
			}
			draw_title();
			if (fire)
				break;
		}
		else if (k == 0x11)
		{
			yshift = (yshift + 1) & 7;
			vic.ctrl1 = VIC_CTRL1_DEN | yshift;
		}
		else if (k == 0x20)
		{
			level++;
			level_apply();
		}
	}
	vaults_reset();
}

static void level_start(void)
{
	const char *m = (pal & 1) ? game_data.map1 : game_data.map0;
	char wall = pal + 2;
	char *d = CELL(0, 0);
	for (char y = 0; y < 23; y++)
	{
		char *c = COLOR_AT(d);
		for (char x = 0; x < 22; x++)
		{
			char t = m[x];
			d[x] = t;
			c[x] = t == TILE_GOLD ? COL_GOLD : wall;
		}
		d += 40;
		m += 22;
	}
	draw_vaults();
	pp = CELL(1, 19);
	pcolor = COL_PLAYER;
	gspeed = 3;
	carry = 0;
	pcount = 1;
	pdir = 0;
	for (char i = 0; i < 8; i++)
	{
		gpos[i] = CELL(guard_row[i], guard_col[i]);
		gdir[i] = game_data.guardinit[16 + i];
		gphase[i] = game_data.guardinit[24 + i];
	}
	draw_lives();
	tm[0] = tm[1] = tm[2] = tm[3] = 0;
	flow = F_NONE;
}

static char death_sequence(void)
{
	snd_noise(0x80);
	bar = 0;
	snd_tone(0, 0);
	snd_tone(1, 0);
	for (signed char x = 15; x >= 0; x--)
	{
		*pp = game_data.deathanim[x];
		snd_vol(x);
		long_delay();
	}
	snd_noise(0);
	if (lives == 0)
		put_text(text_over, TEXT_OVER_LEN, TEXT_OVER_ROW, TEXT_OVER_COL);
	for (char i = 0; i < 5; i++)
		long_delay();
	lives--;
	return lives < 0;
}

int main(void)
{
	// Disable the blinking KERNAL cursor when launched directly by SYS.
	*(volatile char *)0xcc = 1;

	__asm volatile { sei }
	*(void **)0x0314 = irq_tick;
	__asm volatile { cli }

	level = 1;
	nguards = 1;
	pal = 1;
	bar = 0;
	carry = 0;
	for (char x = 0; x < 5; x++)
		SCORE[x] = 0x30;
	for (char x = 0; x < 22; x++)
		LINE[x] = game_data.title[3 * 22 + x];
	HISCORE[4] = SCORE[4];

	// Disable CIA 2 timer interrupts and select VIC bank zero.
	T_ICR = 0x7f;
	*(volatile char *)0xdd02 |= 3;
	*(volatile char *)0xdd00 |= 3;

	SHFLOCK = 0x80;
	vic.ctrl1 = 0;
	vic.spr_enable = 0;
	// Screen at $0400, character set at $3000. Use the wider borders
	// to keep the outer cells covered at every fine scroll position.
	prepare_credits();
	vic.ctrl2 = 0;
	snd_init();

	for (;;)
	{
		front_end();
		for (;;)
		{
			level_start();
			while (!flow)
				game_pass();
			if (flow == F_DEATH && death_sequence())
				break;
		}
	}
	return 0;
}
