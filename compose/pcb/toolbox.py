"""
The KiCad toolbox every board is built with: a new board with the fab's rules, nets, pads, footprints,
outlines, polygons and keep-outs, then autoroute (Freerouting) -> DRC (KiCad) -> Gerbers + drill zipped for
JLCPCB, SVG previews. Needs KiCad 7 (pcbnew) and java + tools/freerouting.jar. It knows no layout and no
switch: the half boards' switch footprint is compose.pcb.switch_kicad.

The boards themselves are built elsewhere: the rev 2 half boards in
compose.pcb.rev2_half, the controller rev 2 in compose.controller.rev2.
A caller that writes somewhere else sets PCB_OUT here before it builds.
"""
from compose import must
import pathlib
import os
import random
import re
import sys
import json
import math
import time
import shutil
import zipfile
import subprocess
import pcbnew
from types import SimpleNamespace
from compose import REPO_ROOT
from compose import params as PR

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "out")
PCB_OUT = os.path.join(OUT, "pcb")
FREEROUTING = os.environ.get("FREEROUTING", os.path.join(REPO_ROOT, "..", "tools", "freerouting.jar"))
FPLIB = os.environ.get("KICAD_FOOTPRINTS", "/usr/share/kicad/footprints")
MM = pcbnew.FromMM
V = lambda x, y: pcbnew.VECTOR2I(MM(x), MM(y))
DEG = lambda d: pcbnew.EDA_ANGLE(d, pcbnew.DEGREES_T)
OX, OY = 40.0, 60.0            # half board: plate-local (x, y) -> KiCad (x + OX, OY - y)
JOB_TIMEOUT_MIN = 8            # Freerouting job limit per attempt (minutes)
STALL_PASSES = 40              # stop the router when its best unrouted count hasn't improved for this many passes
ROUTER_JOBS = int(os.environ.get("ROUTER_JOBS", max(1, (os.cpu_count() or 2) // 2)))   # parallel router runs
ROUTER = "2.1.0"               # the Freerouting version every board is routed with unless its layout names another
ROUTERS = {                    # the versions a board can be routed with: the Java each needs, its extra arguments,
    #                            and how many runs go side by side (None: ROUTER_JOBS)
    #                            and whether it routes the same job the same way every time (seeds)
    "2.1.0": dict(java=21, args=[], jobs=None, seeds=False),      # randomized: several runs, and attempts until one
    #                                                               is clean
    "2.5.0": dict(java=25, jobs=1, seeds=True,           # routes the same way every time: one run says it all
                  #                                         (its optimizer can then finish that routing in more
                  #                                         than one way: .github/ci/sameboard.py tells the two apart).
                  args=["--router.fanout.enabled=false",          #   Its fan-out stage lays 0.19 mm tracks at the
                        "--router.optimizer.max_threads=1"]),     #   connector pads, under the 0.2 mm minimum
}


def K(p, ox=OX, oy=OY):
    return (p[0] + ox, oy - p[1])


# ---------------------------------------------------------------- board helpers
def new_board():
    b = pcbnew.BOARD()
    ds = b.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    nc = ds.m_NetSettings.m_DefaultNetClass
    nc.SetClearance(MM(PR.CLEARANCE))
    nc.SetTrackWidth(MM(PR.TRACE_W))
    nc.SetViaDiameter(MM(PR.VIA_D))
    nc.SetViaDrill(MM(PR.VIA_DRILL))
    ds.m_TrackMinWidth = MM(0.2)
    ds.m_ViasMinSize = MM(0.5)
    ds.m_MinThroughDrill = MM(0.3)
    ds.m_HoleClearance = MM(0.25)
    ds.m_CopperEdgeClearance = MM(0.4)
    return b


class Nets:
    def __init__(self, board):
        self.b, self.n = board, {}

    def __call__(self, name):
        if name is None:
            return None
        if name not in self.n:
            ni = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(ni)
            self.n[name] = ni
        return self.n[name]


def outline(board, poly, ox, oy):
    """Edge.Cuts from a shapely polygon (its holes become board cutouts); returns the segments."""
    segs = []
    rings = [list(poly.exterior.coords)] + [list(r.coords) for r in poly.interiors]
    for a, c in ((a, c) for pts in rings for a, c in zip(pts[:-1], pts[1:], strict=True)):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(V(*K(a, ox, oy)))
        s.SetEnd(V(*K(c, ox, oy)))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(MM(0.1))
        board.Add(s)
        segs.append(s)
    return segs


def set_outline(board, poly, ox, oy):
    for d in list(board.GetDrawings()):
        if d.GetLayer() == pcbnew.Edge_Cuts:
            board.Remove(d)
    outline(board, poly, ox, oy)


def text(board, msg, p, layer, size=1.2, mirror=False, angle=0.0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(msg)
    t.SetPosition(V(*p))
    t.SetLayer(layer)
    t.SetTextSize(V(size, size))
    t.SetTextThickness(MM(size * 0.15))
    t.SetMirrored(mirror)
    t.SetTextAngle(DEG(angle))
    board.Add(t)


def _layers(*ids):
    ls = pcbnew.LSET()
    for i in ids:
        ls.AddLayer(i)
    return ls


def add_pad(fp, num, kind, shape, pos, size, drill=None, layers=None, angle=0.0, net=None):
    p = pcbnew.PAD(fp)
    p.SetNumber(num)
    p.SetAttribute({"pth": pcbnew.PAD_ATTRIB_PTH, "npth": pcbnew.PAD_ATTRIB_NPTH, "smd": pcbnew.PAD_ATTRIB_SMD}[kind])
    p.SetShape({"circle": pcbnew.PAD_SHAPE_CIRCLE, "rect": pcbnew.PAD_SHAPE_RECT, "oval": pcbnew.PAD_SHAPE_OVAL,
                "roundrect": pcbnew.PAD_SHAPE_ROUNDRECT}[shape])
    p.SetSize(V(*size))
    if drill is not None:
        p.SetDrillSize(V(*drill))
        if drill[0] != drill[1]:
            p.SetDrillShape(pcbnew.PAD_DRILL_SHAPE_OBLONG)
    if layers is None:
        layers = {"pth": p.PTHMask(), "npth": p.UnplatedHoleMask(), "smd": p.SMDMask()}[kind]
    p.SetLayerSet(layers)
    p.SetPos0(V(*pos))                 # footprint-relative (the footprint sits at the origin while built)
    p.SetPosition(V(*pos))
    p.SetOrientation(DEG(angle))
    if net is not None:
        p.SetNet(net)
    fp.Add(p)
    return p


def silk_poly(fp, pts, layer, w=0.12):
    """Closed polyline of footprint graphics (footprint at origin, orientation 0)."""
    for a, c in zip(pts, pts[1:] + pts[:1], strict=True):
        s = pcbnew.FP_SHAPE(fp, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart0(V(*a))
        s.SetEnd0(V(*c))
        s.SetLayer(layer)
        s.SetWidth(MM(w))
        s.SetDrawCoord()
        fp.Add(s)


def courtyard(fp, x0, y0, x1, y1, layer):
    silk_poly(fp, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layer, 0.05)


# ---------------------------------------------------------------- footprints
def lib_fp(board, lib, name):
    fp = pcbnew.FootprintLoad(os.path.join(FPLIB, lib + ".pretty"), name)
    fp.SetParent(board)
    return fp


def pad_pos(fp, num):
    for p in fp.Pads():
        if p.GetNumber() == num:
            q = p.GetPosition()
            return (pcbnew.ToMM(q.x), pcbnew.ToMM(q.y))
    raise KeyError(num)


def place_by_pads(fp, na, pa, nb, pb):
    """Rotate/translate fp so pad na lands on pa and pad nb on the pb side
    (KiCad coords)."""
    fp.SetPosition(V(0, 0))
    qa, qb = pad_pos(fp, na), pad_pos(fp, nb)
    now = math.atan2(qb[1] - qa[1], qb[0] - qa[0])
    want = math.atan2(pb[1] - pa[1], pb[0] - pa[0])
    fp.Rotate(V(0, 0), DEG(-math.degrees(want - now)))      # KiCad: +angle = CCW on screen (y down)
    qa = pad_pos(fp, na)
    fp.Move(V(pa[0] - qa[0], pa[1] - qa[1]))
    qa, qb = pad_pos(fp, na), pad_pos(fp, nb)
    must(math.dist(qa, pa) < 1e-3 and abs(math.atan2(qb[1] - qa[1], qb[0] - qa[0]) - want) < 1e-4, "placement")


def hole_fp(board, ref, pos, d):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetFPID(pcbnew.LIB_ID("kb2", f"Hole_{d:.1f}"))
    fp.SetReference(ref)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    add_pad(fp, "", "npth", "circle", (0, 0), (d, d), (d, d))
    courtyard(fp, -d / 2 - 0.5, -d / 2 - 0.5, d / 2 + 0.5, d / 2 + 0.5, pcbnew.F_CrtYd)
    fp.SetPosition(V(*pos))
    board.Add(fp)


# ---------------------------------------------------------------- art helpers
def add_poly(board, geom, layer, ox, oy):
    """Filled polygon(s) from shapely (holes allowed) on a layer."""
    for p in getattr(geom, "geoms", [geom]):
        if p.is_empty or p.geom_type != "Polygon":
            continue
        sps = pcbnew.SHAPE_POLY_SET()
        sps.NewOutline()
        for x, y in list(p.exterior.coords)[:-1]:
            X, Y = K((x, y), ox, oy)
            sps.Append(MM(X), MM(Y))
        for ring in p.interiors:
            h = sps.NewHole()
            for x, y in list(ring.coords)[:-1]:
                X, Y = K((x, y), ox, oy)
                sps.Append(MM(X), MM(Y), 0, h)
        sps.Fracture(pcbnew.SHAPE_POLY_SET.PM_FAST)
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_POLY)
        s.SetPolyShape(sps)
        s.SetFilled(True)
        s.SetWidth(0)
        s.SetLayer(layer)
        board.Add(s)


def add_keepout(board, poly, ox, oy):
    """Rule area on both copper layers: no tracks, no vias (the router honours it)."""
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowCopperPour(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetLayerSet(_layers(pcbnew.F_Cu, pcbnew.B_Cu))
    ol = z.Outline()
    ol.NewOutline()
    for x, y in list(poly.exterior.coords)[:-1]:
        X, Y = K((x, y), ox, oy)
        ol.Append(MM(X), MM(Y))
    board.Add(z)


def add_art_half(b, art, ox, oy):
    face = {"F": (pcbnew.F_Cu, pcbnew.F_Mask, pcbnew.F_SilkS), "B": (pcbnew.B_Cu, pcbnew.B_Mask, pcbnew.B_SilkS)}
    add_keepout(b, art.keepout, ox, oy)
    for f, (cu, mask, silk) in face.items():
        for g in art.copper[f]:
            add_poly(b, g, cu, ox, oy)                         # bare copper...
            add_poly(b, g.buffer(0.05), mask, ox, oy)          # ...with the mask opened over it (HASL finish)
        for g in art.silk[f]:
            add_poly(b, g, silk, ox, oy)
        for ln in art.lines:
            pts = list(ln.coords)
            for a_, c_ in zip(pts[:-1], pts[1:], strict=True):
                s = pcbnew.PCB_SHAPE(b)
                s.SetShape(pcbnew.SHAPE_T_SEGMENT)
                s.SetStart(V(*K(a_, ox, oy)))
                s.SetEnd(V(*K(c_, ox, oy)))
                s.SetLayer(silk)
                s.SetWidth(MM(PR.ART_LINE_W))
                b.Add(s)


# ---------------------------------------------------------------- routing
def _sexp(s):
    toks = re.findall(r'\(|\)|"[^"]*"|[^\s()]+', s)
    stack = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")":
            x = stack.pop()
            stack[-1].append(x)
        else:
            stack[-1].append(t.strip('"'))
    return stack[0][0]


def _find(node, key):
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            yield x


def _router_stats(log):
    """The statistics Freerouting prints for the board it finished with (last JSON block of its log)."""
    try:
        t = pathlib.Path(log).read_text()
        i = t.rfind("\n{\n")
        return json.loads(t[i + 1:t.index("\n}\n", i) + 2]) if i >= 0 else None
    except (OSError, ValueError):
        return None


_ROUTER = {}


def _java_major(exe):
    """(major version, first line of its banner) of a `java` executable; (0, why) if it can't be run."""
    try:
        r = subprocess.run([exe, "-version"], capture_output=True, text=True, check=False)
    except OSError:
        return 0, f"`{exe}` can't be run"
    out = (r.stderr + r.stdout).strip()
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    major = int(m.group(1)) if m else 0
    major = int(m.group(2)) if major == 1 and m.group(2) else major          # "1.8" -> 8
    return major, out.splitlines()[0] if out else "?"


def router(version=None):
    """(java, jar, extra arguments, runs side by side) for a Freerouting version, looked up once.
    The default version's jar is FREEROUTING and its Java the `java` on PATH; without them nothing routes, so
    that fails here with the reason (an older `java` exits at once without writing a .ses, which would look
    like a board that never routes). Another version's jar is FREEROUTING_<version, dots as underscores> or
    freerouting-<version>.jar beside the default one, and its Java is JAVA<major>, a JAVA_HOME_<major>_<arch>
    (GitHub's runners set those) or the `java` on PATH; if either is missing this returns None, and the board
    is routed with the default instead."""
    version = version or ROUTER
    if version not in _ROUTER:
        spec = ROUTERS[version]
        if version == ROUTER:
            jar, javas = FREEROUTING, ["java"]
        else:
            jar = os.environ.get("FREEROUTING_" + version.replace(".", "_"),
                                 os.path.join(os.path.dirname(FREEROUTING), f"freerouting-{version}.jar"))
            javas = [os.environ.get(f"JAVA{spec['java']}")]
            javas += [os.path.join(v, "bin", "java") for k, v in sorted(os.environ.items())
                      if re.fullmatch(rf"JAVA_HOME_{spec['java']}_\w+", k)]
            javas = [j for j in javas if j] + ["java"]
        seen = [(j,) + _java_major(j) for j in javas]
        java = next((j for j, major, _ in seen if major >= spec["java"]), None)
        why = None
        if java is None:
            why = f"Freerouting {version} needs Java {spec['java']}+, but found: " + "; ".join(f"{j}: {b}" for j, _, b in seen)
        elif not os.path.exists(jar):
            why = f"Freerouting {version}: no jar at {jar}" + (": set FREEROUTING" if version == ROUTER else "")
        if why and version == ROUTER:
            raise RuntimeError(why)
        if why:
            print(f"  {why}. Routing with Freerouting {ROUTER} instead")
        _ROUTER[version] = None if why else (java, jar, spec["args"], spec["jobs"])
    return _ROUTER[version]


_ROUTED = {}                   # board name -> (version, seed) of its last route()


def _reorder_nets(dsn, seed):
    """List the nets of a Specctra file in another order (the same nets, the same pins)."""
    t = pathlib.Path(dsn).read_text()
    i = t.index("(network")
    j = t.index("(class", i)
    pat = r"\(net \S+\s*\(pins[^)]*\)\s*\)"
    blocks = re.findall(pat, t[i:j])
    random.Random(seed).shuffle(blocks)
    it = iter(blocks)
    pathlib.Path(dsn).write_text(t[:i] + re.sub(pat, lambda m: next(it), t[i:j]) + t[j:])


def route(board, name, passes=40, attempt=1):
    """Route the board with the Freerouting version its layout names for it (board.kb2_router: a version, or
    (version, seed)), else with ROUTER.
    A version that gives the same board every time is no use asked twice, so each attempt puts the job to it
    another way: attempt n gets seed + n - 1, and a seed other than 0 lists the nets in another order and moves
    the routing outline in by a micrometre per seed. Neither changes the board that is asked for; both change
    the board the router comes back with, the same way on every machine."""
    named = getattr(board, "kb2_router", None) or ROUTER
    version, seed = named if isinstance(named, (tuple, list)) else (named, 0)
    if version != ROUTER and router(version) is None:
        version = ROUTER
    java, jar, extra, n_jobs = router(version)
    n_jobs = n_jobs or ROUTER_JOBS
    seed = seed + attempt - 1 if ROUTERS[version]["seeds"] else 0
    _ROUTED[name] = (version, seed)
    if version != ROUTER:
        print(f"  {name}: routing with Freerouting {version}" + (f", seed {seed}" if seed else ""))
    dsn = os.path.join(PCB_OUT, name + ".dsn")
    ses = os.path.join(PCB_OUT, name + ".ses")
    poly, ox, oy = board.kb2_outline
    edge = getattr(board, "kb2_route_edge", PR.CLEARANCE + 0.25)   # route inside the real edge by the edge clearance
    edge += 0.001 * seed
    set_outline(board, poly.buffer(-edge, join_style="mitre"), ox, oy)
    # KiCad applies the edge clearance to unplated holes too; the router only knows
    # the copper clearance, so grow those holes by the difference while exporting
    g = 2 * (board.GetDesignSettings().m_CopperEdgeClearance / 1e6 - PR.CLEARANCE + 0.05)
    saved = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                sz = pcbnew.VECTOR2I(p.GetSize().x, p.GetSize().y)      # copy: GetSize() is a live reference
                saved.append((p, sz))
                p.SetSize(pcbnew.VECTOR2I(sz.x + MM(g), sz.y + MM(g)))
    view = getattr(board, "kb2_route_view", None)      # the board's own changes for the router's eyes; returns the undo
    undo = view(board) if view else None
    must(pcbnew.ExportSpecctraDSN(board, dsn), "DSN export failed")
    if seed:
        _reorder_nets(dsn, seed)
    for p, sz in saved:
        p.SetSize(sz)
    if undo:
        undo()
    set_outline(board, poly, ox, oy)
    if os.path.exists(ses):
        os.remove(ses)
    fixed = len(re.findall(r"\(via [^\n]*\(type fix\)", pathlib.Path(dsn).read_text()))     # pre-placed, not in the .ses
    base = os.path.splitext(ses)[0]
    jobs = []
    for i in range(n_jobs):             # independent router runs side by side; the first good one wins
        out = ses if n_jobs == 1 else f"{base}_job{i + 1}.ses"
        logf = (base if n_jobs == 1 else f"{base}_job{i + 1}") + "_freerouting.log"
        for f in (out, logf):
            if os.path.exists(f):
                os.remove(f)
        cmd = [java, "-Djava.awt.headless=true", "-jar", jar, "-de", dsn, "-do", out, "-mp", str(passes),
               "--gui.enabled=false", "--router.optimizer.max_passes=5",
               "--router.automatic_neckdown=false",       # no tracks below the 0.2 mm minimum
               f"--router.job_timeout={JOB_TIMEOUT_MIN // 60:02d}:{JOB_TIMEOUT_MIN % 60:02d}:00",
               "--usage_and_diagnostic_data.disable_analytics=true"] + extra
        log = open(logf, "w")          # the router writes to it while it runs: closed when its job is taken in
        # how the router is called, at the head of its log: the same .dsn put to it another way is another job
        # (.github/ci/sameboard.py reads it)
        log.write(f"compose: Freerouting {version} " + " ".join(cmd[cmd.index("-mp"):]) + "\n")
        log.flush()
        jobs.append(SimpleNamespace(ses=out, logf=logf, log=log, best=None, best_pass=0, done=False,
                                    proc=subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)))

    def verdict(j):
        """(ok, unrouted) for a finished job: ok = its .ses is the board the router finished with."""
        if not os.path.exists(j.ses):
            return False, None
        stats = _router_stats(j.logf)
        nv = pathlib.Path(j.ses).read_text().count("(via ")
        if stats is None:                                # no statistics block (other Freerouting versions)
            return True, None
        if stats["items"]["via_count"] - fixed != nv:
            # Freerouting 2.1 can "restore an earlier board" mid-run, keep routing, then write the
            # restored board to the .ses instead of the one it finished with: reject that output
            return False, stats["connections"]["incomplete_count"]
        return True, stats["connections"]["incomplete_count"]
    t0, winner, rejected, silent = time.time(), None, 0, 0
    while any(not j.done for j in jobs) and winner is None:
        time.sleep(2)
        for j in jobs:
            if j.done:
                continue
            if j.proc.poll() is not None:
                j.done = True
                ok, inc = verdict(j)
                if ok and inc == 0:
                    winner = j
                    break
                silent += not os.path.exists(j.ses)
                rejected += not ok and os.path.exists(j.ses)
                continue
            if time.time() - t0 > JOB_TIMEOUT_MIN * 60 + 240:
                j.proc.kill()
                continue
            seen = [(int(p_), int(u)) for p_, u in
                    re.findall(r"Auto-rout(?:er|ing) pass #(\d+) .*?\((\d+) unrouted", pathlib.Path(j.logf).read_text())]
            if seen:
                p_, u = min(seen, key=lambda pu: (pu[1], pu[0]))
                if j.best is None or u < j.best:
                    j.best, j.best_pass = u, p_
                if seen[-1][0] - j.best_pass >= STALL_PASSES:          # congested: more passes won't help
                    j.proc.kill()
    for j in jobs:
        if j.proc.poll() is None:
            j.proc.kill()
        j.proc.wait()
        j.log.close()
    if winner is None:                  # none fully routed: take a sound one with the fewest open connections
        sound = [(v[1] if v[1] is not None else 10 ** 6, k) for k, j in enumerate(jobs) for v in [verdict(j)] if v[0]]
        if not sound:
            print(f"  {name}: no usable router output ({rejected} of {len(jobs)} wrote an earlier board, "
                  f"{silent} wrote nothing: see {jobs[0].logf})")
            return None
        winner = jobs[min(sound)[1]]
    if winner.ses != ses:
        shutil.copy(winner.ses, ses)
        shutil.copy(winner.logf, base + "_freerouting.log")
    txt = pathlib.Path(ses).read_text()
    tree = _sexp(txt)
    routes = next(_find(tree, "routes"))
    res = next(_find(routes, "resolution"))
    unit = {"um": 1e-3, "mm": 1.0, "mil": 0.0254, "inch": 25.4}[res[1]] / float(res[2])
    layer = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}
    nets = board.GetNetsByName()
    netout = next(_find(routes, "network_out"))
    n_tracks = n_vias = 0
    for nn in _find(netout, "net"):
        if nn[1] in ("GNDFIX", "PREROUTED"):        # fixed copper (rev 2: the GND fanout, pre-routed nets): already
            continue                                #   on the board
        ni = nets[nn[1]]
        for w in _find(nn, "wire"):
            for pth in _find(w, "path"):
                lay, width = layer[pth[1]], float(pth[2]) * unit
                xy = [float(v) * unit for v in pth[3:]]
                pts = [(xy[i], -xy[i + 1]) for i in range(0, len(xy), 2)]
                for a, c in zip(pts[:-1], pts[1:], strict=True):
                    t = pcbnew.PCB_TRACK(board)
                    t.SetStart(V(*a))
                    t.SetEnd(V(*c))
                    t.SetWidth(MM(width))
                    t.SetLayer(lay)
                    t.SetNet(ni)
                    board.Add(t)
                    n_tracks += 1
        for v in _find(nn, "via"):
            x, y = float(v[2]) * unit, -float(v[3]) * unit
            via = pcbnew.PCB_VIA(board)
            via.SetPosition(V(x, y))
            # the size the router placed and spaced it at: KiCad names a via padstack "Via[0-1]_800:400_um", and a
            # net class with its own via (controller rev 2's Power class) gets its own padstack
            m = re.search(r"_(\d+):(\d+)_um", v[1])
            dia, drill = (int(m.group(1)) / 1000, int(m.group(2)) / 1000) if m else (PR.VIA_D, PR.VIA_DRILL)
            via.SetWidth(MM(dia))
            via.SetDrill(MM(drill))
            via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            via.SetNet(ni)
            board.Add(via)
            n_vias += 1
    return n_tracks, n_vias - remove_dangling(board)


def _on_centreline(seg, p, tol=MM(0.005)):
    """True if point p = (x, y) lies on segment seg = (ax, ay, cx, cy) within tol.
    Not HitTest: that counts the track's whole width, so in a chain of short
    collinear stubs each free end sits inside its neighbour's copper and the
    chain never gets removed. Plain tuples: calling GetStart()/GetEnd() inside
    the inner loop makes KiCad 7's SWIG start returning bare pointers."""
    ax, ay, cx, cy = seg
    dx, dy = cx - ax, cy - ay
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(ax + u * dx - p[0], ay + u * dy - p[1]) <= tol


def remove_dangling(board):
    """Delete router leftovers: a track end that touches no pad, via or other
    track of its net (an end on another segment's centreline, T-junctions
    included, counts as touching), repeated until stable; then vias joined to
    fewer than two tracks. Returns the number of vias removed."""
    removed_v = 0
    # boards poured with GND after routing (rev 2 RGB): their GND copper is pre-placed fanout, joined by the pour
    # ... and nets laid out before routing (compose.pcb.preroute) were checked as laid: none of it is the router's
    fixed = {board.GetNetsByName()[n].GetNetCode() for n in getattr(board, "kb2_prerouted", ())}
    if getattr(board, "kb2_gnd_pour", False):
        fixed.add(board.GetNetsByName()["GND"].GetNetCode())
    while True:
        tracks = [t for t in board.GetTracks() if t.GetClass() != "PCB_VIA" and t.GetNetCode() not in fixed]
        vias = [t for t in board.GetTracks() if t.GetClass() == "PCB_VIA" and t.GetNetCode() not in fixed]
        pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
        by_net, seg = {}, {}
        for i, t in enumerate(tracks):
            by_net.setdefault((t.GetNetCode(), t.GetLayer()), []).append(i)
            a, c = t.GetStart(), t.GetEnd()
            seg[i] = (a.x, a.y, c.x, c.y)
        dead = []
        for i, t in enumerate(tracks):
            same = by_net[(t.GetNetCode(), t.GetLayer())]
            ax, ay, cx, cy = seg[i]
            for e, xy in ((t.GetStart(), (ax, ay)), (t.GetEnd(), (cx, cy))):
                if any(j != i and _on_centreline(seg[j], xy) for j in same):
                    continue
                if any(v.GetNetCode() == t.GetNetCode() and v.HitTest(e, 1) for v in vias):
                    continue
                if any(p.GetNetCode() == t.GetNetCode() and p.IsOnLayer(t.GetLayer()) and p.HitTest(e) for p in pads):
                    continue
                dead.append(t)
                break
        for v in vias:
            n = sum(1 for t in tracks if t.GetNetCode() == v.GetNetCode() and t not in dead
                    and any(v.HitTest(e, 1) for e in (t.GetStart(), t.GetEnd())))
            if n < 2:
                dead.append(v)
                removed_v += 1
        if not dead:
            return removed_v
        for t in set(dead):              # Delete, not Remove: a removed item is freed by Python's GC,
            board.Delete(t)              #   which leaves KiCad 7's SWIG handing back bare pointers


# ---------------------------------------------------------------- DRC + exports
def drc_counts(rep):
    """(errors, warnings, unconnected) in a DRC report that drc() wrote."""
    txt = pathlib.Path(rep).read_text()
    errors = len(re.findall(r"Severity: error", txt))
    # library-path notes only exist because the boards are generated outside a KiCad project
    warnings = len(re.findall(r"Severity: warning", txt)) - len(re.findall(r"\[lib_footprint_issues\]", txt))
    unc = int(re.search(r"\*\* Found (\d+) unconnected pads", txt).group(1))
    return errors, warnings, unc


def drc_placed(rep):
    """How many of a DRC report's errors no other route can clear: a pad, not a track, too near a board edge or an
    unplated hole."""
    blocks = re.split(r"\n(?=\[)", pathlib.Path(rep).read_text())
    return sum(1 for b in blocks if b.startswith("[copper_edge_clearance]") and re.search(r"\): [^\n]*\b[Pp]ad\b", b)
               and not re.search(r"\): (Track|Via|Zone)\b", b))


def drc(board, name):
    rep = os.path.join(PCB_OUT, name + "_drc.txt")
    pcbnew.WriteDRCReport(board, rep, pcbnew.EDA_UNITS_MILLIMETRES, True)
    return (*drc_counts(rep), rep)


def export(board_path, name, layers=None, drill=True, rename=None):
    """Gerbers (+ drill files) zipped for JLCPCB, and front/back SVG previews. A single-sided flex passes its own
    `layers` and drill=False; `rename` maps a Gerber's file-name suffix to a clearer one in the zip."""
    gdir = os.path.join(PCB_OUT, name + "_gerbers")
    shutil.rmtree(gdir, ignore_errors=True)
    os.makedirs(gdir)
    layers = layers or "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"
    subprocess.run(["kicad-cli", "pcb", "export", "gerbers", "--layers", layers, "--subtract-soldermask",
                    "--no-x2", "-o", gdir + "/", board_path], check=True, capture_output=True)
    if drill:
        subprocess.run(["kicad-cli", "pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th",
                        "--generate-map", "--map-format", "gerberx2", "-o", gdir + "/", board_path], check=True, capture_output=True)
    for old, new in (rename or {}).items():
        for f in os.listdir(gdir):
            if f.endswith(old):
                os.rename(os.path.join(gdir, f), os.path.join(gdir, f[:-len(old)] + new))
            elif f.endswith(".gbrjob"):                  # it lists the old file names
                os.remove(os.path.join(gdir, f))
    z = os.path.join(PCB_OUT, f"{name}_JLCPCB.zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(os.listdir(gdir)):
            zf.write(os.path.join(gdir, f), f)
    for side, lay in (("front", "F.Cu,F.SilkS,F.Mask,Edge.Cuts"), ("back", "B.Cu,B.SilkS,B.Mask,Edge.Cuts")):
        subprocess.run(["kicad-cli", "pcb", "export", "svg", "--layers", lay, "--exclude-drawing-sheet",
                        "--page-size-mode", "2", "-o", os.path.join(PCB_OUT, f"{name}_{side}.svg"), board_path]
                       + (["--mirror"] if side == "back" else []), check=True, capture_output=True)
        try:                                            # PNG preview if cairosvg is around
            import cairosvg
            cairosvg.svg2png(url=os.path.join(PCB_OUT, f"{name}_{side}.svg"), write_to=os.path.join(PCB_OUT, f"{name}_{side}.png"),
                             output_width=1600, background_color="white")
        except ImportError:
            pass
    return z


def make(name, builder, passes=60, attempts=10):
    """Route from a fresh board until DRC is clean. Freerouting 2.1 is randomized, so every attempt differs; a
    version that isn't gets another seed each attempt (see route()). The attempt that came closest is kept in
    PCB_OUT/failed/ (board, DRC report, router job and session), and its DRC report's problems are printed when no
    attempt is clean: they say which nets the router couldn't finish."""
    keep = os.path.join(PCB_OUT, "failed")
    best = None
    for attempt in range(1, attempts + 1):
        err, unc = _make_once(name, builder(), passes, attempt)
        if err is None:                                 # the router gave no board: nothing to check, keep, or print
            print(f"  {name}: attempt {attempt} gave no routed board, rerouting")
            continue
        if err == 0 and unc == 0:
            rep = os.path.join(PCB_OUT, name + "_drc.txt")
            if drc_counts(rep)[1]:
                print(f"  {name}: clean, with warnings:")
                _print_drc(rep)
            for f in pathlib.Path(keep).glob(name + "[._]*"):
                f.unlink()
            version, seed = _ROUTED.get(name, (ROUTER, 0))
            if attempt > 1 and ROUTERS[version]["seeds"]:
                print(f"  {name}: clean with seed {seed}. Name it for this board in the layout's ROUTER "
                      f"(({version!r}, {seed})) and it routes in one attempt")
            return err, unc
        if best is None or err + unc < best[0]:
            best = (err + unc, attempt, _ROUTED.get(name, (ROUTER, 0)))
            os.makedirs(keep, exist_ok=True)
            for ext in (".kicad_pcb", "_drc.txt", ".dsn", ".ses", ".kicad_dru"):
                if os.path.exists(os.path.join(PCB_OUT, name + ext)):
                    shutil.copy(os.path.join(PCB_OUT, name + ext), os.path.join(keep, name + ext))
            print(f"  {name}: closest yet, attempt {attempt} ({best[2][0]}, seed {best[2][1]}); kept in failed/. Its DRC:")
            _print_drc(os.path.join(keep, name + "_drc.txt"))
        print(f"  {name}: attempt {attempt} not clean, rerouting")
    raise RuntimeError(f"{name}: no clean route after {attempts} attempts")


def _print_drc(rep):
    """Print what a DRC report found (not the library-path notes), one line per problem with the items it names:
    after an unclean route, the nets it left unfinished."""
    for b in re.split(r"\n(?=\[)", pathlib.Path(rep).read_text()):
        if not b.startswith("[") or b.startswith("[lib_footprint_issues]"):
            continue
        items = re.findall(r"@\(([\d.]+) mm, ([\d.]+) mm\): ([^\n]*)", b)
        print(f"    {b.split(']')[0][1:]}: " + " | ".join(f"({x}, {y}) {d}" for x, y, d in items))


def _make_once(name, board, passes, attempt=1):
    rules = os.path.join(PCB_OUT, name + ".kicad_dru")      # the board's own DRC rules (board.kb2_drc_rules, KiCad's
    if getattr(board, "kb2_drc_rules", None):                #   custom-rule text): KiCad reads them from beside the
        with open(rules, "w") as f:                          #   board file when it loads the board and when it runs DRC
            f.write("(version 1)\n" + board.kb2_drc_rules)
    elif os.path.exists(rules):
        os.remove(rules)
    r = route(board, name, passes, attempt)
    if r is None:
        print(f"  {name}: router gave no result")
        return None, None
    t, v = r
    path = os.path.join(PCB_OUT, name + ".kicad_pcb")
    if hasattr(board, "kb2_after_route"):           # e.g. copper pours + stitching vias (rev 2 RGB half boards)
        # on a reloaded board: one made with pcbnew.BOARD() has no project, and KiCad 7's ZONE_FILLER
        # segfaults on it; the kb2_* attributes are Python-side, so carry them across
        extra = {k: x for k, x in vars(board).items() if k.startswith("kb2_")}
        pcbnew.SaveBoard(path, board)
        board = pcbnew.LoadBoard(path)
        for k, x in extra.items():
            setattr(board, k, x)
        board.kb2_after_route(board)
    pcbnew.SaveBoard(path, board)
    board = pcbnew.LoadBoard(path)
    err, warn, unc, rep = drc(board, name)
    for _ in range(3):                          # strip stubs KiCad itself reports as dangling
        txt = pathlib.Path(rep).read_text()
        stubs = [(float(x), float(y), lay, float(ln)) for x, y, lay, ln in re.findall(
            r"\[track_dangling\][^\n]*\n[^\n]*\n\s+@\(([\d.]+) mm, ([\d.]+) mm\): Track \[[^\]]*\] on ([FB])\.Cu, length ([\d.]+) mm", txt)]
        if not stubs:
            break
        for trk in list(board.GetTracks()):
            if trk.GetClass() == "PCB_VIA":
                continue
            lay = "F" if trk.GetLayer() == pcbnew.F_Cu else "B"
            ln = pcbnew.ToMM(trk.GetLength())
            ends = [(pcbnew.ToMM(e.x), pcbnew.ToMM(e.y)) for e in (trk.GetStart(), trk.GetEnd())]
            if any(lay == sl and abs(ln - sln) < 2e-3 and any(math.dist(e, (sx, sy)) < 2e-3 for e in ends)
                   for sx, sy, sl, sln in stubs):
                board.Delete(trk)
        pcbnew.SaveBoard(path, board)
        board = pcbnew.LoadBoard(path)
        err, warn, unc, rep = drc(board, name)
    placed = drc_placed(rep)
    if placed:
        raise RuntimeError(f"{name}: {placed} pads too near a board edge (see {os.path.basename(rep)}): the parts' "
                           f"places or the board's DRC rules are wrong, and no other route clears that")
    z = export(path, name)
    print(f"{name}: {t} track segments, {v} vias | DRC {err} errors, {warn} warnings, {unc} unconnected | {os.path.basename(z)}")
    return err, unc
