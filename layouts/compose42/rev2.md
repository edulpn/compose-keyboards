# Compose42 rev 2

[Compose42](README.md) › rev 2 · **Status: in progress.** The case, cover, controller and half boards are designed and checked; nothing is built yet.

![rev 2](images/rev2_hero.png)

| | rev 2 |
|---|---|
| **Case** | one-piece tub, gasket-mounted plates, bevelled frames, lift-off middle cover |
| **Controller** | the shared [controller rev 2](../../docs/controller-rev2.md) (socketed Pico, an 8-pin and a 12-pin PicoBlade cable per half) |
| **Half boards** | one reversible board for both halves, in four variants: hotswap or solder, with or without per-key RGB |
| **Cables** | ready-made PicoBlade (MX1.25) cables, an 8-pin and a 12-pin per half, 150 mm |
| **Angles** | splay 14°, tent 6°, tilt 0° |
| **Hardware** | M3 screws and heat-set inserts; M2 for board to plate |

**How rev 2 works** is on the platform's pages: [rev 2](../../docs/rev2.md) · [the gasket-mount case](../../docs/gasket-case.md) · [controller rev 2](../../docs/controller-rev2.md) · [half boards](../../docs/half-boards-rev2.md) · [building from source](../../docs/building.md). This page is what Compose42 gets from them: its sizes, its parts and what its checks returned.

**On this page:** [The case](#the-case) · [The half boards](#the-half-boards) · [Firmware](#firmware)

## The case

How it works: [the gasket-mount case](../../docs/gasket-case.md).

| | |
|---|---|
| tub | one print, 341 × 143 mm |
| bridge | set 10 mm further back than the keys alone would put it (`bridge_back` in `layout.py`): the Corne's inner thumb key crosses the bridge's line before the bridge would end. Each half grows a shoulder up to it, and the inner edge stays straight along the whole centre section. |
| pads | 18 pairs per half: 16 found along the plate edge, 2 at the ends of the inner (bridge) edge |
| frame screws | six M3 per frame |
| cover | 65 × 62 mm |

The thumb fan meets the keys in a tight inside corner. There the tub's ledge chamfer is made as a staircase of 0.17 mm steps, one per 0.3 mm of height, which a slicer prints as the same smooth 60° slope ([the gasket-mount case](../../docs/gasket-case.md#parts)). At the bridge the frames' bevel carries on into the cover's, as on Compose58.

### Checked (`gasket-checks`: 153 checks, all passing)

| check | result |
|---|---|
| layout | 21 keys per half, keycaps at least 0.5 mm apart; the inner edge straight along the whole centre section |
| overlaps | none between parts that mustn't touch: tub, plates, frames, cover, controller board and the parts on both its faces, Pico stack, standoffs, the real underside parts of every half-board variant, the mated cable plugs, pads |
| clearances | plate–tub 0.6 mm, plate–frame 0.6 mm, cover–frames 0.3 mm, board–tub 0.46 mm, Pico–cover 0.7 mm |
| pad gap | 2.10 mm at every pad, top and bottom, measured on the solids along the plate normal |
| frames and cover | one surface across the seams: along the bridge and at its back and front ends, no step over 0.15 mm (0.00 mm at the worst point) |
| assembly paths | plates and frames drop in along the plate normal; the controller and the cover drop straight down |
| hardware | cover screws 2.95 mm into the standoffs, standoff threads 4.4 mm into the inserts; Pico gap 0.96 mm, header plugs under the cover |
| cables | room for each mated plug and its cable's first bend at both ends: at the controller 0.62 mm from the half boards and 1.73 mm from the case, under the halves 2.73 mm from the case |
| printability | every part sliced at 0.2 mm in print orientation; each layer rests on the one below within 45°, with no step wider than one 0.45 mm extrusion line. The exceptions are short bridges over hole ceilings and the 12 frame-screw seats, as on [Compose58](../compose58/rev2.md#the-case). |

### Hardware (case)

| part | qty |
|---|---|
| M3 × 6 button-head screws (12 for the frames, driven up from under the case through the bosses; 4 for the cover) | 16 |
| M3 × 5 × 4 heat-set inserts (12 in the frames, 4 in the controller posts) | 16 |
| M3 × 12 male–female hex standoffs, 5 or 5.5 mm across flats (controller) | 4 |
| foam weatherstrip tape, closed-cell EPDM/neoprene, self-adhesive, 1/8″ × 3/8″ (3 × 10 mm), ~0.35 m | 1 roll |
| rubber bumpons, 10 mm | 8 |

## The half boards

How they work: [rev 2 half boards](../../docs/half-boards-rev2.md).

| boards in the case (plates off) | underside, case off: half boards on their plates, the controller between them |
|---|---|
| ![half boards and controller in the case, plates and switches off](images/rev2_boards_in_case.png) | ![underside of the assembly with the case removed](images/rev2_assembly_underside.png) |

*Renders from `gasket-render`: the boards wear their own Gerbers, and every part sits where its footprint is on the routed board.*

![rev 2 half board, hotswap RGB, bottom face](images/rev2_half_hotswap_rgb_bottom.png)

| | |
|---|---|
| keys | 21 per half: the three key rows on ROW0–ROW2, the thumb fan on ROW3 (COL3–COL5, as on the Corne). COL6, ROW4 and ROW5 of the connectors are spare. |
| LEDs, capacitors (RGB boards) | 21 and 7 per half; about 0.1 A per half at the brightness cap, about 0.75 A without it |
| routing | Freerouting 2.5.0 on all four boards, one attempt each: the plain solder board with seed 1, the hotswap RGB board with seed 2 ([Routing](../../docs/building.md#routing)) |
| diode joints, hotswap boards | 0.46 mm from a socket's pad at the nearest; 23 joint-and-pad pairs within 1.5 mm, counting both faces. Keep those joints small and look at each one before the switches go in. None within 1.5 mm on the solder boards. |

### Laid out by hand

What [`preroute.py`](preroute.py) lays before the autorouter runs:

| | |
|---|---|
| ROW3, all four boards | the thumb row: the net Freerouting 2.5.0 can't finish on a rev 2 half board (Compose58's ROW4). From its connector slot it runs under the connector's cable side, down the inner edge past the inner column, and along the front of the thumb keys on the back copper, with a short spur up to each diode. |
| 5 V rail, RGB boards | as on Compose58: a 0.5 mm trunk along every key row, between each switch's centre hole and its LED cutout, with a spur to each LED and capacitor (a via where the pad is on the back). Under a key the trunk is on the front copper; it crosses each column gap on the back, or on the front where a column-4 diode stands in the gap. The three key rows are tied at both ends: a 1 mm spine down the outer edge, and at the inner edge slot 10 into the top row, slot 19 into the middle one and a 0.8 mm spine on from it, past the inner column, into the bottom row and the thumb row. The thumb row's outer end joins the bottom row too, so it is fed from both ends. `sim-half-rev2` reads from the connector to the farthest LED 79 mΩ as the left half and 76 mΩ as the right, on both RGB boards; the return through the GND pour 19 mΩ on the hotswap RGB board and 8 mΩ on the solder RGB board. The worst rail and the worst return together are held to 150 mΩ; the most is 98 mΩ (hotswap RGB, left half). All of these figures include 20 % for temperature and plating tolerance. |
| D nets, hotswap RGB board | each key's socket pad on either face to its diode, laid as on [Compose58](../compose58/rev2.md#laid-out-by-hand): the way the router lays them on a board it finishes. That leaves the router the columns, the rows and the LED data. |
| LED data input, solder RGB board | from slot 11 on the back copper down past the inner column to the first LED's row, then across that row's keys above their switch pins to the first LED (its back copy direct, its front one through a via). Routed, it ran across the top of the board beside the columns leaving the connector, and put 0.84 to 0.88 V of crosstalk on COL1 (limit 0.7 V). Along this lane the columns only cross it: 0.18 to 0.22 V. |
| Space key's D net, the other three boards | its switch's pad to its diode (on a solder board both switch pins). Its diode stands at the edge of the key's cell, and with the thumb row beside it the router couldn't reach its anode. |

The order matters: each key's stretch of rail first, then the D nets, then the rail's links between rows, and the thumb row last, so each one routes round what is already laid.

### Checked

| check | result |
|---|---|
| DRC, all four boards | 0 errors, 0 warnings, 0 unconnected (the unconnected count also proves the GND pour reaches every GND pad) |
| `sim-half-rev2`, all four boards | passing |
| LED data crosstalk, RGB boards | the worst column or row moves 0.64 V (left half) and 0.59 V (right) on the hotswap RGB board, 0.18 and 0.22 V on the solder RGB board; limit 0.7 V |
| LED data run, RGB boards | slot 11 to the first LED 175 mm (hotswap RGB) and 154 mm (solder RGB), within the 200 mm the controller's circuit simulation sweeps |
| case checks | the real underside parts of every variant at once, and the mated cable plugs |
| connector gap | the cable connectors' pins ≥ 0.6 mm from every other part's pads on their face, both halves (2.46 mm at the nearest) |
| plate | its M2 inserts and diode pockets come from the shared placement, so one plate fits all four boards |

What `sim-half-rev2` checks, and how: [the half boards page](../../docs/half-boards-rev2.md#what-sim-half-rev2-checks).

### Parts (per half)

| part | qty |
|---|---|
| half board (one of the four above) | 1 |
| Kailh MX hotswap sockets (hotswap boards) | 21 |
| 1N4148 diodes, DO-35 | 21 |
| Molex PicoBlade 53047-0810 (8 pos, vertical) and 53047-1210 (12 pos, vertical) | 1 + 1 |
| PicoBlade (MX1.25) cables, 150 mm, ready-made, female at both ends: 8-pin and 12-pin | 1 + 1 |
| M2 × 4 screws + M2 heat-set inserts (board to plate; 2.4 mm of thread in the insert) | 4 + 4 |
| *RGB boards:* SK6812 MINI-E | 21 |
| *RGB boards:* 100 nF 1206 capacitors | 7 |

## Firmware

`python3 -m compose --layout compose42 firmware-rev2` writes `firmware/keyboard.json` for the plain boards and `firmware/rgb/keyboard.json` for the RGB boards: 42 keys, and on the RGB boards 42 LEDs with the brightness capped at 32. What the cap covers and how to build with it: [firmware](../../docs/half-boards-rev2.md#firmware).
