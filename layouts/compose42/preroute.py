"""
Compose42 rev 2 half boards: the copper laid out by hand before the autorouter runs (compose/pcb/preroute.py).
Optional: delete this file, or set COMPOSE_PREROUTE=0, and the autorouter routes everything, as on a new layout.

  ROW3   the thumb row, on all four boards: the net Freerouting 2.5 can't finish on a rev 2 half board (Compose58's
         ROW4). From its connector slot it runs under the connector's cable side, down the inner edge past the
         inner column, and along the front of the thumb keys on the back copper, with a short spur up to each diode.
  +5V    the LED rail, on both RGB boards, as on Compose58: a 0.5 mm trunk along every key row, in the gap between
         each switch's centre hole and its LED cutout, with a spur to each LED and capacitor (a via where the pad is
         on the back). Under a key the trunk is on the front copper; it crosses each column gap on the back. The
         three key rows are tied at both ends: a 1 mm spine down the outer edge, and at the inner edge slot 10 into
         the top row, slot 19 into the middle one and a 0.8 mm spine on from it, past the inner column, into the
         bottom row and the thumb row. The thumb row's outer end joins the bottom row too: fed from both ends.
  D1..   on the hotswap RGB board, every key's D net: its socket pad on each face to its diode, laid as on Compose58
         (the way the router lays them on a board it finishes), which leaves it the columns, the rows and the LED data.
  RGB_IN on the solder RGB board, the LED data input: from slot 11 on the back copper down past the inner column
         to the first LED's row, then across that row's keys above their switch pins to the first LED (its back
         copy direct, its front one through a via). Routed, it ran across the top of the board beside the columns
         leaving the connector there (0.84 to 0.88 V of crosstalk on COL1 in sim-half-rev2, limit 0.7); along this
         lane the columns only cross it.
  D21    the Space key's D net, on the other boards too (on a solder board its switch pin to its diode): its diode
         stands at the edge of the key's cell, and with the thumb row beside it the router couldn't reach its anode.

Everything is placed from the plan (key frames, the connector's slots, the diodes), and every stretch between two
such points goes through Field.route, which steps round whatever the plan put in the way.

  ROUTER  the boards routed with Freerouting 2.5.0 instead of the default 2.1.0. It gives the same board on every
          run. A change to a board's plan or to the copper laid here can need another seed: the build goes on to
          the next seeds by itself and says which one was clean.
"""
import math
import numpy as np
from compose import params as PR
from compose.pcb import rev2_half as H

ROUTER = {"half_rev2_hotswap": "2.5.0", "half_rev2_solder": ("2.5.0", 1), "half_rev2_solder_rgb": "2.5.0",
          "half_rev2_hotswap_rgb": ("2.5.0", 2)}      # seeds: the first that came out clean

ROW_W = 0.25                 # signal width
ROW_FY = 10.5                # the thumb-row track under each thumb key: footprint y (in front of its LED and its
                             #   GND vias), as on Compose58
RAIL = "+5V"
TRUNK_W = 0.5
TRUNK_FY = 2.725             # row trunk: footprint y, midway between the centre hole and the LED cutout
TRUNK_X = 6.6                # ... from -TRUNK_X to +TRUNK_X in each key, joined across the column gaps
CAP_VIA_X = 7.3              # ... or to here on a key with capacitors, so the vias at its ends stand clear of their pads
SPUR_W = 0.4                 # trunk to an LED or capacitor pad; connector pad to its via (the pads are 0.4 wide)
SPINE_OUT_W = 1.0            # the spine down the outer edge
SPINE_IN_W = 0.8             # the spine down the inner edge
D_W = 0.25                   # a hotswap key's D net: its two socket pads to its diode
TOP_FY = -7.2                # ... over the top of the switch: footprint y, clear of the socket's slots
D_SIDE_X, D_DOWN_X, D_OUT_X = 6.6, 4.1, 6.9   # ... a diode in the row gap: down the side of the switch outside its peg
                             #   hole, then between the LED's pads and the capacitor's, or outside the capacitor
LANE = 1.45                  # a connector pad's via: this far from the pad's centre, on the board side of the row
UNDER = 1.3                  # ... or under the connector, on the cable side
DATA = "RGB_IN"              # the LED data input: slot 11 to the chain's first LED
DATA_W = 0.25
LANE_FY = -7.5               # ... across its row's keys at this footprint y: above the switch pins, below the key's top


def _fp(k, p):
    """Plate-local point -> key k's footprint coordinates (x right, y down)."""
    a = math.radians(k.rot)
    dx, dy = p[0] - k.x, p[1] - k.y
    return (dx * math.cos(a) + dy * math.sin(a), dx * math.sin(a) - dy * math.cos(a))


def half_rev2(f, s):
    """f: the board's Field (compose.pcb.rev2_half.field), s: its plan."""
    slot = {v: np.array(k) for k, v in H.slot_of_pad_xy(s).items()}
    # each key's stretch of rail first (the D nets step round it), then the D nets, the rail's links and the thumb
    # row last: it steps round them all. The Space key's D net is laid on every board: its diode stands at the
    # edge of the key's cell, and with the thumb row beside it the router can't reach its anode
    space = max((ks for ks in s.keys if not ks.k.grid), key=lambda ks: ks.k.x)
    end = rail_keys(f, s) if s.rgb else None
    if s.variant == "hotswap":
        for ks in (s.keys if s.rgb else [space]):
            dnet(f, ks)
    else:
        dnet_solder(f, space)
    if s.rgb:
        rail_links(f, s, slot, end)
        if s.variant == "solder":
            data_in(f, s, slot)
    thumb_row(f, s, slot)


def thumb_row(f, s, slot):
    L = H.fp2local
    n = np.array(s.conn.n)
    thumbs = sorted((ks for ks in s.keys if not ks.k.grid), key=lambda ks: -ks.k.x)     # inner one first
    row = thumbs[0].row
    net = f"ROW{row}"
    inner = max((ks for ks in s.keys if ks.k.grid), key=lambda ks: (ks.k.x, -ks.k.y))   # the inner column's front key
    # connector: its pin to a via under the body on the cable side, then down the back face past the inner column
    p = slot[12 + row]
    via = tuple(p + n * UNDER)
    f.via(net, via)
    f.track(net, "F", [p, via], ROW_W)
    f.track(net, "B", [p, via], ROW_W)
    below = (via[0], inner.k.y - 13.0)                               # past the inner column's front key
    f.route(net, "B", via, below, ROW_W)
    at = below
    for i, ks in enumerate(thumbs):                                  # along the front of each thumb key
        k = ks.k
        cx, cy = _fp(k, ks.cathode)
        foot = L(k, cx, ROW_FY)                                      # in front of this key's diode
        if i == 0:                                                   # the inner one: down the diode's far side, as
            f.through(net, "B", [at, L(k, cx + 1.4, -8.0), L(k, cx + 1.4, cy), ks.cathode], ROW_W)   # on Compose58:
        else:                                                        #   the switch side stays free for the key's
            f.route(net, "B", at, foot, ROW_W)                       #   own link to its diode's anode
        f.track(net, "B", [ks.cathode, foot], ROW_W)
        at = foot


def dnet_solder(f, ks):
    """A solder board key's D net: its switch pins (one for either face the switch is fitted on: the board is
    reversible) to its diode's anode, on the back: the nearer pin to the anode, the other to that one."""
    from shapely.geometry import Point
    net = f"D{ks.i + 1}"
    pins = sorted((sh.centroid.coords[0] for sh, fc, n, _ in f.pads
                   if n == net and sh.centroid.distance(Point(ks.anode)) > 1.0), key=lambda p: Point(p).distance(Point(ks.anode)))
    pins = list(dict.fromkeys(pins))                              # a through-hole pin is listed once per face
    f.route(net, "B", pins[0], ks.anode, D_W)
    for p in pins[1:]:
        f.route(net, "B", p, pins[0], D_W)


def dnet(f, ks):
    """A key's D net on a hotswap board: its socket pad on each face to its diode's anode, as on Compose58. The
    pad beside the diode goes straight to the anode on its own face, and on over the top of the switch, still on
    that face, to a via above the other pad."""
    L = H.fp2local
    px, py = PR.HS_PAD1[0]                                        # the B pad; the F pad is at -px
    k, net = ks.k, f"D{ks.i + 1}"
    ax, ay = _fp(k, ks.anode)
    upright = abs(ax) > 8.0                                   # the diode stands in the column gap on that side
    sg = (1 if ax > 0 else -1) if upright else 1
    near, far = ("B", "F") if sg > 0 else ("F", "B")          # the faces of the pads at +sg and -sg
    pad = L(k, sg * px, py)
    if upright:
        f.route(net, near, pad, ks.anode, D_W)
    else:                                                     # a diode lying in the row gap in front of the key
        side = [pad, L(k, D_SIDE_X, -3.0), L(k, D_SIDE_X, 0.0)]
        down = [L(k, D_DOWN_X, 3.2), L(k, D_DOWN_X, ay - 1.5), ks.anode]
        if not f.can_track(net, near, side + down, D_W):
            down = [L(k, D_OUT_X, 1.5), L(k, D_OUT_X, ay - 1.9), ks.anode]
        f.through(net, near, side + down, D_W)
    via = next((v for v in (L(k, -sg * px, TOP_FY), L(k, -sg * px, TOP_FY + 0.2)) if f.can_via(net, v)), None)
    if via is None:
        raise RuntimeError(f"pre-route: no room for the via of {net}")
    f.via(net, via)
    f.track(net, far, [via, L(k, -sg * px, py)], D_W)
    f.through(net, near, [pad, L(k, sg * px, TOP_FY), L(k, -sg * (px - 1.0), TOP_FY), via], D_W)


def rail_keys(f, s):
    """Every key's stretch of the 5 V trunk and its spurs to the LED and capacitor. Returns end(ks, sg), where a
    key's trunk ends on its side sg."""
    L = H.fp2local
    px, py = H.LED_PAD_X, H.LED_AT[1] - H.LED_PAD_Y               # the LEDs' 5 V pads: +px on F, -px on B
    capx, capy = H.CAP_AT[0], H.CAP_AT[1] - 1.475                 # the capacitors' 5 V pads: +capx on B, -capx on F
    cap = lambda ks: ks.i in s.caps
    xe = lambda ks: CAP_VIA_X if cap(ks) else TRUNK_X
    end = lambda ks, sg: L(ks.k, sg * xe(ks), TRUNK_FY)
    vias = set()

    def via(p):
        if p not in vias:
            vias.add(p)
            f.via(RAIL, p)
    for ks in s.keys:
        k = ks.k
        f.track(RAIL, "F", [end(ks, -1), end(ks, 1)], TRUNK_W)
        f.track(RAIL, "F", [L(k, px, TRUNK_FY), L(k, px, py)], SPUR_W)
        via(L(k, -px, TRUNK_FY))
        f.track(RAIL, "B", [L(k, -px, TRUNK_FY), L(k, -px, py)], SPUR_W)
        if cap(ks):
            f.track(RAIL, "F", [L(k, -capx, TRUNK_FY), L(k, -capx, capy)], SPUR_W)
            via(end(ks, 1))
            f.track(RAIL, "B", [end(ks, 1), L(k, capx, capy)], SPUR_W)
    end.vias = vias
    return end


def rail_links(f, s, slot, end):
    """The rail's links: along each row across the column gaps, the outer spine, the connector's two 5 V slots and
    the inner spine."""
    n, u = np.array(s.conn.n), np.array(s.conn.u)
    vias = end.vias

    def via(p):
        if p not in vias:
            vias.add(p)
            f.via(RAIL, p)
    nrow = max(ks.row for ks in s.keys)                           # the thumb row
    rows = {r: sorted((ks for ks in s.keys if ks.row == r), key=lambda ks: ks.k.x) for r in range(nrow + 1)}
    for r in rows:                                                # along each row, across the column gaps: on the
        for a, b in zip(rows[r][:-1], rows[r][1:], strict=True):  #   back, or on the front where a diode standing in
            try:                                                  #   the gap with its D net on the back leaves no way
                f.route(RAIL, "B", end(a, 1), end(b, -1), TRUNK_W)
            except RuntimeError:
                f.route(RAIL, "F", end(a, 1), end(b, -1), TRUNK_W)
                continue
            via(end(a, 1))
            via(end(b, -1))
    # the outer edge: a spine joining the key rows' outer ends
    xo = s.outline.bounds[0] + 2.9
    tops = [end(rows[r][0], -1) for r in range(nrow)]
    for (x, y) in tops:
        f.route(RAIL, "F", (x, y), (xo, y), TRUNK_W)
    f.track(RAIL, "F", [(xo, y) for _, y in tops], SPINE_OUT_W)
    # the connector: slot 19 into the middle row, a via beside its pad joining the two faces' pads; slot 10 into the
    # top row up the connector's cable side and round its back end, clear of the columns leaving slots 2-8 inboard
    p = slot[19]
    v = tuple(p - n * LANE)
    f.route(RAIL, "F", end(rows[1][-1], 1), v, TRUNK_W)
    f.via(RAIL, v)
    f.track(RAIL, "F", [v, p], SPUR_W)
    f.track(RAIL, "B", [v, p], SPUR_W)
    p = slot[10]
    under = tuple(p + n * UNDER)
    back = tuple(np.array(under) + u * (float(np.dot(np.array(s.conn.c) - np.array(under), u)) + H.PB_L / 2 + 1.2))
    f.via(RAIL, under)                                            # joins the two faces' pads
    f.track(RAIL, "F", [p, under], SPUR_W)
    f.track(RAIL, "B", [p, under], SPUR_W)
    f.through(RAIL, "F", [under, back], TRUNK_W)
    f.route(RAIL, "F", back, end(rows[0][-1], 1), TRUNK_W)
    # the inner edge: from slot 19 under the connector's cable side, down past the inner column into the bottom
    # row's inner end, and on to the thumb row's inner end
    p = slot[19]
    under = tuple(p + n * UNDER)
    f.track(RAIL, "F", [p, under], SPUR_W)
    j2 = (under[0], end(rows[nrow - 1][-1], 1)[1])                # level with the bottom row's inner end
    f.through(RAIL, "F", [under, j2], SPINE_IN_W)
    f.route(RAIL, "F", j2, end(rows[nrow - 1][-1], 1), TRUNK_W)
    f.route(RAIL, "F", j2, end(rows[nrow][-1], 1), SPINE_IN_W)
    # the thumb row's outer end up to the bottom row, so the thumb row is fed from both ends: a mesh, as on Compose58
    outer = rows[nrow][0]
    above = min(rows[nrow - 1], key=lambda ks: (abs(ks.k.x - outer.k.x), ks.k.x))
    f.route(RAIL, "F", end(outer, -1), end(above, 1), TRUNK_W)


def data_in(f, s, slot):
    """The LED data input, slot 11 to the chain's first LED, along a lane no matrix net runs along."""
    from shapely.geometry import Point
    L = H.fp2local
    first = s.keys[s.led_order[0]]
    lane = sorted((ks for ks in s.keys if ks.k.grid and ks.row == first.row), key=lambda ks: -ks.k.x)   # inner first
    pts = []
    for ks in lane:
        pts.append(L(ks.k, 0.0, LANE_FY))                         # between keys the route steps round the plate posts
        if ks is first:
            break
    f.route(DATA, "B", tuple(slot[11]), pts[0], DATA_W)
    f.through(DATA, "B", pts, DATA_W)
    pads = {fc: sh.centroid.coords[0] for sh, fc, n, _ in f.pads if n == DATA and Point(sh.centroid).distance(Point(first.k.x, first.k.y)) < 15
            for fc in [fc if isinstance(fc, str) else "".join(sorted(fc))]}
    back = next(p for fc, p in pads.items() if fc == "B")
    front = next(p for fc, p in pads.items() if fc == "F")
    f.route(DATA, "B", pts[-1], back, DATA_W)
    # the front copy: a via right beside its pad, joined to the back copy's pad on the back
    import math as _m
    near = [(front[0] + r * _m.cos(a), front[1] + r * _m.sin(a)) for r in (1.2, 1.5, 1.8, 2.2) for a in
            [i * _m.pi / 8 for i in range(16)]]
    v = next((v for v in near if f.can_via(DATA, v) and f.can_track(DATA, "F", [v, front], DATA_W)), None)
    if v is None:
        raise RuntimeError("pre-route: no room for the via of RGB_IN beside the first LED's front pad")
    f.via(DATA, v)
    f.track(DATA, "F", [v, front], DATA_W)
    f.route(DATA, "B", back, v, DATA_W)
