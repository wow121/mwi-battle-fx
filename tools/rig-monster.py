#!/usr/bin/env python3
"""Cuts a monster's idle frame (assets/m/<id>/idle.webp) into rig parts by a Codex PART MAP: the same picture
traced in flat colours, one per part (make-rig-monster-jobs.py, prompt seg). Every part keeps the original pixels;
the map only says which part a pixel belongs to. Joints and the drawing order come from the shapes themselves:
  trunk  red      body and head in one (pivot: the hips)
  head   yellow   a head on a neck, child of the trunk (pivot: where it meets the trunk)
  arms   blue / cyan  the arm on the left / right of the picture (pivot: the shoulder, the top of the arm)
  weapon white    whatever the hands hold, child of the hand that holds it (pivot: that hand)
  legs   green / magenta  (pivot: the hip, the top of the leg)
The arm holding the weapon becomes arm_m (main), the other arm_o; without a weapon arm_m is the forward one (left in
the picture). The trunk under the arms, the weapon and the legs is filled from a second Codex image, the TRUNK
PIECE (the monster with them taken off, prompt trunk), its colours fitted to the original; an arm or weapon lying
inside the piece's outline was drawn over the trunk, one outside it behind.

usage: rig-monster.py <id> <part map png> <trunk png> <out dir>   [--tmpl biped] [--over JSON] [--check check.png] [--src idle.png] [--hi idle.png]
  (--hi: the same frame at a multiple of --src's size; the rig is cut on --src as ever, the part images are taken from this
  one at its size, and rig.json's res tells the engine their pixels per rig pixel)
  (a monster girl: id girl_<monster>, --src <raw>/rig/girl/idle/<monster>.png; her corrections under girl_<monster>)
  corrections for a monster the shapes mislead: tools/rig-monster.json {id: {...}} (or --over), e.g. '{"z":{"arm_o":1},"pivot":{"arm_m":[230,250]},"weapon":"arm_o"}' (idle px)
"""
import argparse
import json
import os

import numpy as np
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("id")
ap.add_argument("seg")
ap.add_argument("trunk")
ap.add_argument("out")
ap.add_argument("--tmpl", default="biped")  # (or "tmpl" in tools/rig-monster.json)
ap.add_argument("--over", default="{}")
ap.add_argument("--check")
ap.add_argument("--src")  # another idle frame than assets/m/<id>/idle.webp (a monster girl: <raw>/rig/girl/idle/<id>.png)
ap.add_argument("--hi")
ap.add_argument("--quality", type=int, default=90)  # the part images' WebP colour quality
ap.add_argument("--assets", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
A = ap.parse_args()
# per-monster corrections: tools/rig-monster.json {id: {...}}, then --over on top
OF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rig-monster.json")
OVER = {**(json.load(open(OF)).get(A.id, {}) if os.path.exists(OF) else {}), **json.loads(A.over)}

src = Image.open(A.src or os.path.join(A.assets, "m", A.id, "idle.webp")).convert("RGBA")
im = np.asarray(src).astype(np.int16)
H, W = im.shape[:2]
alpha = im[..., 3]
fg = alpha > 8
yy, xx = np.mgrid[0:H, 0:W]

# ----- the part map: each pixel to the nearest key colour, black = background -----
KEYS = {
    "bg": (0, 0, 0),
    "trunk": (255, 0, 0),
    "head": (255, 255, 0),
    "arm_l": (0, 0, 255),
    "arm_r": (0, 255, 255),
    "weapon": (255, 255, 255),
    "leg_l": (0, 255, 0),
    "leg_r": (255, 0, 255),
    "float": (255, 128, 0),
}
# a monster girl's map has two more: her wings (violet) and her tails / free-hanging tentacles (brown)
GIRL = A.id.startswith("girl_")
if GIRL:
    KEYS["wing"] = (128, 0, 255)
    KEYS["tail"] = (139, 69, 19)
# a winged beast (rig-monster.json "wings": a dragon on its four legs): its nearer wings (violet) and farther ones (brown),
# each its own part beating on its root
WINGED = bool(OVER.get("wings")) and not GIRL
if WINGED:
    KEYS["wing"] = (128, 0, 255)
    KEYS["tail"] = (139, 69, 19)
names = list(KEYS)
seg = np.asarray(Image.open(A.seg).convert("RGB").resize((W, H), Image.BOX)).astype(np.int32)
pal = np.array([KEYS[n] for n in names])
d = ((seg[:, :, None, :] - pal[None, None]) ** 2).sum(-1)
lab = d.argmin(-1)
# blends between two key colours at part borders are unreliable: only clear matches count
sure = d.min(-1) < 90 * 90
lab[~sure] = -1
lab[lab == 0] = -1


def shift(a, dy, dx, fill):
    o = np.full_like(a, fill)
    ys = slice(max(dy, 0), H + min(dy, 0))
    yd = slice(max(-dy, 0), H + min(-dy, 0))
    xs = slice(max(dx, 0), W + min(dx, 0))
    xd = slice(max(-dx, 0), W + min(-dx, 0))
    o[ys, xs] = a[yd, xd]
    return o


def grow(m, n=1):
    for _ in range(n):
        m = m | shift(m, 1, 0, False) | shift(m, -1, 0, False) | shift(m, 0, 1, False) | shift(m, 0, -1, False)
    return m


def shrink(m, n=1):
    return ~grow(~m, n)


# (violet and brown are also where blue meets red or red meets the black background: only solid areas of them count,
# the thin seams between two other parts are left unsure)
for n in ("wing", "tail"):
    if n in KEYS:
        m = lab == names.index(n)
        lab[m & ~(grow(shrink(m, 2), 2))] = -1
# every visible pixel of the monster gets the label of the nearest sure one (the map's outline may be off a pixel or two)
L = np.where(fg, lab, -1)
L[fg & (L < 0)] = -2
for _ in range(60):
    todo = L == -2
    if not todo.any():
        break
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nb = shift(L, dy, dx, -1)
        take = todo & (nb >= 0) & (L == -2)
        L[take] = nb[take]
L[L == -2] = names.index("trunk")
mask = {n: (L == names.index(n)) for n in names[1:]}
# specks: a part under 0.3% of the monster is the map's noise, given to the trunk
# (not things floating round it: a snowflake is small)
for n in list(mask):
    if n not in ("trunk", "float") and mask[n].sum() < fg.sum() * 0.003:
        mask["trunk"] |= mask[n]
        mask[n][:] = False
# (a correction may merge one part into another: a ribbon wound round the whole body is not held like a weapon)
for k, v in OVER.get("merge", {}).items():
    mask[v] |= mask[k]
    mask[k][:] = False
# a flier (tmpl fly): the map's arm colours are its wings, nearer (blue) and farther (cyan), each wing its own part
# flapping on its root; everything else is one body
FLY = OVER.get("tmpl") == "fly"
wings = {}
if FLY:
    wings = {"wing_n": mask["arm_l"].copy(), "wing_f": mask["arm_r"].copy()}
    mask["arm_l"][:] = mask["arm_r"][:] = False
    for n in ("leg_l", "leg_r", "weapon", "head"):
        mask["trunk"] |= mask[n]
        mask[n][:] = False
# a limbless one (tmpl blob): the map's arm colours are its loose appendages (tentacles, stalks, hands, a flag), in front
# (blue) and behind (cyan), each piece its own part swaying on its root; yellow a top piece of its own (a lid, a cap, a
# head on a neck) turning on where it meets the body, which is drawn without it; the rest one body
# (a fish, tmpl fish, is cut the same way: its fins and tail the appendages; it swims, turning about its middle)
# (an arthropod, tmpl bug, too, with more kinds: its pincers / scythe arms in the arm colours, each walking leg its own
# piece in the leg colours, a scorpion's tail in white; each kind turned by its own action channel)
BLOB = OVER.get("tmpl") in ("blob", "fish", "bug")
FISH = OVER.get("tmpl") == "fish"
BUG = OVER.get("tmpl") == "bug"
limbs = {}
# each kind: the map colour, z of its first piece, the action channel all of them follow, the sway's size (degrees) and
# period (ms / radian), the phase step from one piece to the next
GROUPS = {
    "limb_n": ("arm_l", 6, "limbs", None, None, 0.9),
    "limb_f": ("arm_r", 1, "limbs", None, None, 0.9),
}
if BUG:
    GROUPS = {
        "claw_n": ("arm_l", 6, "claws", 4, 500, 0.6),
        "claw_f": ("arm_r", 1, "claws", 4, 500, 0.6),
        "leg_n": ("leg_l", 5, "legs", 3, 400, 2.0),
        "leg_f": ("leg_r", 0.5, "legs", 3, 400, 2.0),
        "tail": ("weapon", 2, "tail", 5, 600, 0.5),
    }
# a centaur (tmpl centaur): a biped's arms and held weapon on a human upper body (the map's yellow, its torso, turning
# on the horse's back), the horse's body the root (red), each leg its own piece (green nearer, magenta farther), the
# front legs on the legs channel and the hind ones on legs_b
CENT = OVER.get("tmpl") == "centaur"
if CENT:
    GROUPS = {"leg_n": ("leg_l", 3.5, "legs", 2, 500, 2.0), "leg_f": ("leg_r", 0.5, "legs", 2, 500, 2.0)}
    limbs = {pre: mask[g[0]].copy() for pre, g in GROUPS.items()}
    mask["leg_l"][:] = mask["leg_r"][:] = False
if BLOB:
    limbs = {pre: mask[g[0]].copy() for pre, g in GROUPS.items()}
    for g in GROUPS.values():
        mask[g[0]][:] = False
    for n in ("leg_l", "leg_r", "weapon"):
        mask["trunk"] |= mask[n]
        mask[n][:] = False
# a monster girl's wings: each one its own part behind her, beating gently; her tails and free-hanging tentacles: each
# its own part behind her, swaying on its root (on her head when it grows from it)
if GIRL:
    if mask["wing"].any():
        wings["wing_f"] = mask["wing"].copy()
    if mask["tail"].any():
        GROUPS["tail_f"] = ("tail", 1, "tail", 8, 420, 1.1)
        limbs["tail_f"] = mask["tail"].copy()
    mask["wing"][:] = mask["tail"][:] = False
if WINGED:
    wings = {"wing_n": mask["wing"].copy(), "wing_f": mask["tail"].copy()}
    mask["wing"][:] = mask["tail"][:] = False
print("parts", {n: int(m.sum()) for n, m in mask.items() if m.any()})

# ----- roles -----
arms = [n for n in ("arm_l", "arm_r") if mask[n].any()]


def pieces(m):
    """the connected pieces of a mask, largest first"""
    seen = np.zeros_like(m)
    out = []
    for y0, x0 in zip(*np.where(m)):
        if seen[y0, x0]:
            continue
        comp = np.zeros_like(m)
        q = [(y0, x0)]
        seen[y0, x0] = True
        while q:
            y, x = q.pop()
            comp[y, x] = True
            for v, u in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= v < H and 0 <= u < W and m[v, u] and not seen[v, u]:
                    seen[v, u] = True
                    q.append((v, u))
        out.append(comp)
    return sorted(out, key=lambda c: -c.sum())


def grip(m, arm=None):
    """(arm, grip point, tip point, gap) of a held thing: its two ends along its long axis. It is held at the narrower
    end (a hilt, a handle, a haft: the blade, head, flame or fork is wider) by the arm closest to it, when one is near
    it; else at whichever end an arm is closest to. The other end is its tip."""
    ys, xs = np.where(m)
    P = np.stack([xs, ys], 1).astype(float)
    c = P.mean(0)
    v = np.linalg.svd(P - c, full_matrices=False)[2][0]
    t = (P - c) @ v
    u = (P - c) @ np.array([-v[1], v[0]])
    n = max(3, len(t) // 30)
    ends = [P[np.argsort(t)[:n]].mean(0), P[np.argsort(t)[-n:]].mean(0)]
    lo, hi = t.min(), t.max()
    width = [np.ptp(u[t < lo + (hi - lo) * 0.2]), np.ptp(u[t > hi - (hi - lo) * 0.2])]
    near = []
    # (only an arm that touches it can hold it)
    touching = [a for a in arms if (mask[a] & grow(m, 4)).any()] or arms
    for a in touching:
        ay, ax = np.where(mask[a])
        for k, e in enumerate(ends):
            near.append((np.sqrt((ax - e[0]) ** 2 + (ay - e[1]) ** 2).min(), k, a))
    narrow = int(np.argmin(width))
    held = sorted(x for x in near if x[1] == narrow)
    if arm:
        d, k, a = min(x for x in near if x[2] == arm)
    else:
        d, k, a = held[0] if held and held[0][0] < 15 and min(width) < 0.75 * max(width) else min(near)
    return (a, ends[k], ends[1 - k], d)


# the held thing: in one fist, in both (a club, a two-handed sword), or one in each (a pair of sais: two pieces apart,
# each nearest a different fist; a scrap of hilt cut off by a fist stays with its blade)
mask["weapon2"] = np.zeros_like(fg)
hold = other = None
grips = {}
if mask["weapon"].any() and arms:
    ps = [c for c in pieces(mask["weapon"]) if c.sum() > mask["weapon"].sum() * 0.2]
    g1 = grip(mask["weapon"])
    if len(ps) >= 2 and len(arms) == 2:
        a1, a2 = grip(ps[0]), grip(ps[1])
        if a1[0] != a2[0] and a1[3] < 12 and a2[3] < 12:
            mask["weapon2"] = ps[1]
            mask["weapon"] &= ~ps[1]
            g1 = a1
            grips["weapon2"] = a2
    # (a correction may name the holding arm: weapon arm_l / arm_r, the arm on the left / right of the picture; it
    # holds the end nearest it)
    if OVER.get("weapon") and not mask["weapon2"].any():
        g1 = grip(mask["weapon"], OVER["weapon"])
    hold = g1[0]
    grips["weapon"] = g1
    other = ([n for n in arms if n != hold] or [None])[0]
# held in both fists: the other fist (its far end from the shoulder) on the weapon too
two = False
if hold and other and not mask["weapon2"].any():
    # the far half of the other arm (from its shoulder end) lying on the weapon
    oy, ox = np.where(mask[other])
    top = np.array([np.median(ox[oy <= oy.min() + 5]), oy.min()])
    d = np.sqrt((ox - top[0]) ** 2 + (oy - top[1]) ** 2)
    far = np.zeros_like(fg)
    far[oy[d > d.max() * 0.5], ox[d > d.max() * 0.5]] = True
    two = bool((far & grow(mask["weapon"], 4)).sum() > 0.15 * far.sum())
# (a correction may say: a bow held at both ends is still drawn by one hand, two false)
two = OVER.get("two", two)
main = hold or ("arm_l" if "arm_l" in arms else (arms[0] if arms else None))
role = {"trunk": "torso", "head": "head", "leg_l": "leg_f", "leg_r": "leg_b", "weapon": "weapon", "weapon2": "weapon_o"}
for n in arms:
    role[n] = "arm_m" if n == main else "arm_o"
# a four-legged beast (tmpl quad): the map's arm colours are its front legs, nearer (blue) and farther (cyan); its leg
# colours the back legs, nearer (green) and farther (magenta); its head turns on its own (bites), so the trunk is
# drawn without it
QUAD = OVER.get("tmpl") == "quad"
if QUAD:
    role.update({"arm_l": "leg_fn", "arm_r": "leg_ff", "leg_l": "leg_bn", "leg_r": "leg_bf"})

# ----- the trunk completed under what covers it: the Codex trunk piece (the monster with arms, held object and
# legs taken off), its colours matched to the original; the original pixels wherever the trunk shows -----
# (a small scrap of an appendage stays on the body)
if BLOB or CENT:
    for g in limbs.values():
        for c in pieces(g) if g.any() else []:
            if c.sum() < fg.sum() * 0.004:
                g &= ~c
                mask["trunk"] |= c
trunk = mask["trunk"] | (mask["head"] if not (QUAD or BLOB or CENT) else False)
tp = Image.open(A.trunk).convert("RGB").resize((W, H), Image.LANCZOS)
tq = np.asarray(tp).astype(np.float32)
# its background: the key colour of its corners
key = np.median(np.concatenate([tq[:6, :6].reshape(-1, 3), tq[-6:, -6:].reshape(-1, 3), tq[:6, -6:].reshape(-1, 3)]), axis=0)
sil = np.sqrt(((tq - key) ** 2).sum(-1)) > 110
sil = shrink(grow(sil, 1), 1)
# a per-channel linear fit of the piece's colours to the original where both show the trunk (inside, off the edges)
both = shrink(trunk, 3) & shrink(sil, 3) & (alpha > 250)
fit = tq.copy()
coef = []
if both.sum() > 200:
    for c in range(3):
        a_, b_ = np.polyfit(tq[both, c], im[both, c].astype(np.float32), 1)
        fit[..., c] = np.clip(tq[..., c] * a_ + b_, 0, 255)
        coef.append((a_, b_))
# (a correction, reclaim: the map painted part of the held thing as body (a bow's dark lower limb along a centaur's
# hip); trunk pixels next to it that look nothing like the clean trunk piece there go to it)
if OVER.get("reclaim") and mask["weapon"].any():
    off = np.sqrt(((im[..., :3].astype(np.float32) - fit) ** 2).sum(-1)) > 55
    move = trunk & sil & off & grow(mask["weapon"], 15)
    for _ in range(40):
        move |= trunk & sil & off & grow(move, 1)
    print("reclaimed", int(move.sum()))
    mask["weapon"] |= move
    mask["trunk"] &= ~move
    trunk = trunk & ~move
# only what something covered and the piece fills, near the trunk (the piece may be off by a few pixels)
cover = np.zeros_like(fg)
for n in arms + ["weapon", "weapon2", "leg_l", "leg_r", "float"] + (["head"] if QUAD or BLOB else []):
    cover |= mask[n]
for m in [*wings.values(), *limbs.values()]:
    cover |= m
f = sil & ~trunk & (cover | ~fg) & grow(trunk, 40)
# (a centaur's piece fills both its horse and its upper body: each hidden pixel to the nearer of the two)
up_fill = np.zeros_like(fg)
if CENT:
    near_t, near_h = trunk.copy(), mask["head"].copy()
    claim = np.zeros(fg.shape, np.int8)
    for _ in range(40):
        claim[(claim == 0) & near_h & ~near_t] = 2
        claim[(claim == 0) & near_t] = 1
        near_t, near_h = grow(near_t), grow(near_h)
    up_fill = sil & ~trunk & ~mask["head"] & (cover | ~fg) & (claim == 2)
    f &= claim == 1
tr = im.copy()
tr[f | up_fill, :3] = fit[f | up_fill].astype(np.int16)
tr[f | up_fill, 3] = 255
trunk_full = trunk | f
# an arm (or the held object) drawn over the trunk lies inside the piece's outline; one behind it outside
inside = lambda m: (m & shrink(sil, 3)).sum() / max(1, m.sum())

# ----- joints -----
foot_y = int(np.where(fg)[0].max())
fx = np.where(fg & (yy > foot_y - 12))[1]
foot = [int(np.median(fx)), foot_y]
# (rig-monster.json "foot": where the lowest thing is a tail's loop out to one side, not the feet: its height, h, stays)
low_y = foot_y
if OVER.get("foot"):
    foot = [int(v) for v in OVER["foot"]]
    foot_y = foot[1]
ty, tx = np.where(trunk_full)
pivots = {}
# hips: the trunk's bottom centre, a little up (a beast's: above its back legs, so it rears on them)
pivots["trunk"] = [int(np.median(tx)), int(ty.max() - (ty.max() - ty.min()) * 0.12)]
# (a flier's: its middle, it tilts in the air)
if FLY:
    pivots["trunk"] = [int(np.median(tx)), int(np.median(ty))]
if QUAD and (mask["leg_l"] | mask["leg_r"]).any():
    ly, lx = np.where(mask["leg_l"] | mask["leg_r"])
    pivots["trunk"] = [int(np.median(lx)), int(ly.min())]
# (a limbless one's: its bottom middle, it squashes and leans from the ground)
if BLOB:
    pivots["trunk"] = [int(np.median(tx)), int(np.median(ty))] if FISH else [int(np.median(tx)), int(ty.max())]
# (a centaur's horse: on its hindquarters, at the belly, so it rears on its hind legs)
if CENT:
    pivots["trunk"] = [int(np.percentile(tx, 75)), int(ty.max())]
if mask["head"].any():
    b = mask["head"] & grow(trunk, 3)
    hy, hx = np.where(b if b.any() else mask["head"])
    pivots["head"] = [int(np.median(hx)), int(np.median(hy))]
    # (a lid turns on its hinge: the back end of where it meets the body)
    if OVER.get("hinge") == "back" and b.any():
        sel = hx >= hx.max() - 4
        pivots["head"] = [int(hx.max()), int(np.median(hy[sel]))]
for n in arms if not QUAD else []:
    ay, ax = np.where(mask[n])
    top = ay.min() + (ay.max() - ay.min()) * 0.18
    sel = ay <= top
    # the shoulder sits inside the top end, not on its edge
    pivots[n] = [int(np.median(ax[sel])), int(min(ay[sel].mean() + 3, top))]
for n in ("leg_l", "leg_r") + (tuple(arms) if QUAD else ()):
    if mask[n].any():
        ly, lx = np.where(mask[n])
        pivots[n] = [int(np.median(lx[ly <= ly.min() + 4])), int(ly.min())]
for w, arm in (("weapon", hold), ("weapon2", other)):
    if arm and mask[w].any():
        # the fist: the far end of the arm from its shoulder; the tip: the weapon's end farther from the fist
        ay, ax = np.where(mask[arm])
        d = np.sqrt((ax - pivots[arm][0]) ** 2 + (ay - pivots[arm][1]) ** 2)
        sel = d >= d.max() * 0.8
        pivots[w] = [int(np.median(ax[sel])), int(np.median(ay[sel]))]
        # (a hand inside a long sleeve: the sleeve's far end is not on the weapon; the arm's pixels touching it are)
        wy, wx = np.where(mask[w])
        gap = np.sqrt((wx - pivots[w][0]) ** 2 + (wy - pivots[w][1]) ** 2).min()
        if gap > 20 and OVER.get("sleeve", True):
            ty_, tx_ = np.where(mask[arm] & grow(mask[w], 4))
            if len(tx_):
                pivots[w] = [int(np.median(tx_)), int(np.median(ty_))]
        _, e1, e2, _ = grips[w]
        fi = np.array(pivots[w])
        grips[w] = (arm, e1, e1 if np.hypot(*(e1 - fi)) > np.hypot(*(e2 - fi)) else e2, 0)
for k, v in OVER.get("pivot", {}).items():
    inv = {v2: k2 for k2, v2 in role.items()}
    pivots[inv.get(k, k)] = v

# ----- drawing order -----
z = {"leg_r": 0, "leg_l": 1, "trunk": 3, "head": 4}
for n in arms:
    z[n] = 6 if inside(mask[n]) > 0.25 else 2 if n == "arm_l" else 1.5
# a beast's legs come out from under its body (their cut tops hidden by it), the far pair behind the near
if QUAD:
    z.update({"leg_r": 0, "arm_r": 0.5, "leg_l": 1, "arm_l": 1.5})
for w, arm in (("weapon", hold), ("weapon2", other)):
    if not arm or not mask[w].any():
        continue
    # under the fist that holds it; over the trunk if it was drawn over it
    if inside(mask[w]) > 0.15:
        z[w] = z[arm] - 0.5 if z[arm] > 3 else 4.5
    else:
        z[w] = z[arm] - 0.25
for k, v in OVER.get("z", {}).items():
    inv = {v2: k2 for k2, v2 in role.items()}
    z[inv.get(k, k)] = v

# ----- write -----
os.makedirs(A.out, exist_ok=True)
parent = {"head": "trunk", "weapon": hold, "weapon2": other, "arm_l": "trunk", "arm_r": "trunk", "leg_l": "trunk", "leg_r": "trunk"}
if CENT:
    parent.update(arm_l="head", arm_r="head")
    role.update(trunk="horse", head="torso")
# (rig.json h maps onto the stage's unit height: a long low beast by 0.6 of its frame, not its own short height)
pix = {"trunk": (trunk_full, tr)}
for n in arms + ["head", "weapon", "weapon2", "leg_l", "leg_r"]:
    if mask[n].any() and n in pivots:
        pix[n] = (mask[n], im)
if CENT:
    pix["head"] = (mask["head"] | up_fill, tr)
# a flier's wings: each piece its own part (wing_n1 … nearer, drawn over the body; wing_f1 … behind it), turning on
# its root (where it meets the body), flapping in the engine (rig.json wing = its phase)
for pre, group in wings.items():
    for k, c in enumerate(c for c in pieces(group) if c.sum() >= fg.sum() * 0.004):
        n = f"{pre}{k + 1}"
        root = c & grow(trunk, 3)
        if root.any():
            ry, rx = np.where(root)
            pivots[n] = [int(np.median(rx)), int(np.median(ry))]
        else:
            cy, cx = np.where(c)
            j = np.argmin((cx - pivots["trunk"][0]) ** 2 + (cy - pivots["trunk"][1]) ** 2)
            pivots[n] = [int(cx[j]), int(cy[j])]
        role[n] = n
        # (a winged beast's nearer wing over its body and under its head, the farther ones behind all of it)
        z[n] = (3.5 if WINGED else 6) + k * 0.1 if pre == "wing_n" else (-1 if WINGED else 1) + k * 0.1
        parent[n] = "trunk"
        pix[n] = (c, im)
# a limbless one's appendages: each piece its own part on its root (limb_n*, in front of the body; limb_f*, behind),
# swaying in the engine (rig.json sway = its phase); sign: + swings its tip toward the foe, hanging or standing up
limb_meta = {}
for pre, group in limbs.items():
    _, z0, ch, amp, per, step = GROUPS[pre]
    for k, c in enumerate(pieces(group) if group.any() else []):
        n = f"{pre}{k + 1}"
        root = c & grow(trunk | mask["head"], 3)
        cy, cx = np.where(c)
        if root.any():
            ry, rx = np.where(root)
            pivots[n] = [int(np.median(rx)), int(np.median(ry))]
        else:
            j = np.argmin((cx - pivots["trunk"][0]) ** 2 + (cy - pivots["trunk"][1]) ** 2)
            pivots[n] = [int(cx[j]), int(cy[j])]
        role[n] = n
        z[n] = z0 + k * 0.1
        # (one growing from the top piece moves with it)
        parent[n] = "head" if mask["head"].any() and (c & grow(mask["head"], 3)).sum() > (c & grow(trunk, 3)).sum() else "trunk"
        pix[n] = (c, im)
        # (the far ones on the other beat)
        meta = {"sign": 1 if cy.mean() > pivots[n][1] else -1, "sway": round((k + 1) * step + (2.2 if pre.endswith("_f") else 0), 2)}
        # (a claw: - raises it up past the front, + brings it down on the foe, whichever way it points: by its tip)
        if ch == "claws":
            j = np.argmax((cx - pivots[n][0]) ** 2 + (cy - pivots[n][1]) ** 2)
            meta["sign"] = -1 if cx[j] < pivots[n][0] else 1
            # (a claw held up and back, a crab's, cocks back with - and slams forward: clawsign -1)
            meta["sign"] = OVER.get("clawsign", meta["sign"])
        if ch != "limbs":
            meta.update(ch=ch, amp=amp, per=per)
        # (stiff big ones, a dragon's wings: "sway": [degrees, ms a radian])
        elif OVER.get("sway"):
            meta.update(ch=ch, amp=OVER["sway"][0], per=OVER["sway"][1])
        # (a centaur's hind legs: behind the middle of its horse)
        if CENT and pre.startswith("leg") and pivots[n][0] > np.median(tx):
            meta["ch"] = "legs_b"
        limb_meta[n] = meta
# (a correction to a wing's or an appendage's root, by its part name: wing_n1, limb_n2 …)
pivots.update({k: v for k, v in OVER.get("pivot", {}).items() if k in limb_meta or k.startswith("wing")})
# things floating round it: each piece its own part (float1, float2 …), bobbing on its own (rig.json float = its phase)
# (a floating thing stands apart from the monster in the original, mostly empty round it; anything else marked so is
# the map's blend of two parts, red and yellow anti-alias to orange, and goes to the part it borders most)
floats = []
for c in pieces(mask["float"]) if mask["float"].any() else []:
    ring = grow(c, 3) & ~grow(c, 1)
    near = {n: int((mask[n] & ring).sum()) for n in mask if n not in ("float", "weapon2") and mask[n].any()}
    edge = grow(c, 1) & ~c
    if c.sum() >= 12 and (ring & fg & ~mask["float"]).sum() < ring.sum() * 0.3 and (edge & fg & ~mask["float"]).sum() < edge.sum() * 0.1:
        floats.append(c)
    else:
        to = max(near, key=near.get) if any(near.values()) else "trunk"
        if to in pix:
            pix[to] = (pix[to][0] | c, pix[to][1])
for k, c in enumerate(floats):
    n = f"float{k + 1}"
    fy, fx = np.where(c)
    pivots[n] = [int(fx.mean()), int(fy.mean())]
    role[n] = n
    z[n] = 7
    pix[n] = (c, im)
# (its height leaves out what floats above it)
rig = {"foot": foot, "h": int(low_y - np.where(fg & ~mask["float"])[0].min()) if not QUAD else int(max(low_y - np.where(fg)[0].min(), 0.6 * H)), "tmpl": OVER.get("tmpl", A.tmpl), "crumble": bool(OVER.get("crumble", False)), "parts": {}}
if two:
    rig["two"] = True
# a flier hangs this far (in heights) above the ground
if FLY:
    rig["hover"] = OVER.get("hover", 0.35)
if FISH:
    rig["hover"] = 0.15
if OVER.get("hover"):
    rig["hover"] = OVER["hover"]
# (a stiff top piece turns only this share of the way: a rook's tower)
# (an action channel turned only this share of the way: {"claws": 0.5} for a claw already raised high)
if OVER.get("chk"):
    rig["chk"] = OVER["chk"]
if OVER.get("headk") is not None:
    rig["headk"] = OVER["headk"]
# fallen on its back (the torso turned 86 degrees back about its pivot, everything on it along): how far it would
# sink below its feet' line, in heights; the engine lifts it by that much to lie on the ground (rig.json lie)
if not QUAD and not CENT and (not BLOB or FISH or BUG):
    # (a bug by its body alone: its thin legs and claws bend, the tip of one does not hold it up)
    by, bx = np.where(trunk_full if BUG else fg & ~mask["float"])
    px, py = pivots["trunk"]
    # (a flier falls belly up)
    # (and a fish, and a bug on its back, legs up)
    t = np.radians(170 if FLY or FISH or BUG else 86)
    low = (py + (bx - px) * np.sin(t) + (by - py) * np.cos(t)).max()
    rig["lie"] = round(float(low - foot_y) / rig["h"], 3)
# a beast's legs as a share of its height (lying down it sinks by about that much)
if QUAD or CENT:
    tops = [pivots[n][1] for n in (("arm_l", "arm_r", "leg_l", "leg_r") if QUAD else [k for k in pivots if k.startswith("leg_")]) if n in pivots]
    if tops:
        rig["legs"] = round((foot_y - float(np.mean(tops))) / rig["h"], 3)


def aim(piv, m):
    """the direction from a joint to the farthest pixel of a part: 0 = straight down, 90 = at the foe (left), 180 = up"""
    ys, xs = np.where(m)
    k = np.argmax((xs - piv[0]) ** 2 + (ys - piv[1]) ** 2)
    return round(float(np.degrees(np.arctan2(-(xs[k] - piv[0]), ys[k] - piv[1]))))


def toward(a, b):
    return round(float(np.degrees(np.arctan2(-(b[0] - a[0]), b[1] - a[1]))))


# rest directions (the actions give directions; the engine turns them into turns from these): an arm from its shoulder
# to its fist, a weapon from its grip to its tip
held = {hold: "weapon", other: "weapon2" if mask["weapon2"].any() else None}
aims = {}
for n in arms:
    w = held.get(n)
    aims[n] = toward(pivots[n], pivots[w]) if w else aim(pivots[n], mask[n])
for w in ("weapon", "weapon2"):
    if w in grips and mask[w].any():
        aims[w] = toward(pivots[w], grips[w][2])
# one weapon in each fist: the main one is whichever points more at the foe (it leads the attacks)
if mask["weapon2"].any() and abs(aims["weapon2"] - 90) < abs(aims["weapon"] - 90):
    role.update({hold: "arm_o", other: "arm_m", "weapon": "weapon_o", "weapon2": "weapon"})
# (--hi: the frame and the trunk layer again at K times the size, the trunk piece's fill fitted with the same colours)
K = 1
if A.hi:
    imH = np.asarray(Image.open(A.hi).convert("RGBA")).astype(np.int16)
    K = imH.shape[1] // W
    assert imH.shape[:2] == (H * K, W * K), "--hi must be a whole multiple of --src"
    up = lambda m: np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((W * K, H * K), Image.BILINEAR)) > 127
    fitH = np.asarray(Image.open(A.trunk).convert("RGB").resize((W * K, H * K), Image.LANCZOS)).astype(np.float32)
    for c, (a_, b_) in enumerate(coef):
        fitH[..., c] = np.clip(fitH[..., c] * a_ + b_, 0, 255)
    trH, fillH = imH.copy(), up(f | up_fill)
    trH[fillH, :3] = fitH[fillH].astype(np.int16)
    trH[fillH, 3] = 255
    rig["res"] = K
for n, (m, src_im) in pix.items():
    ys, xs = np.where(m)
    x0, y0, x1, y1 = max(0, xs.min() - 2), max(0, ys.min() - 2), min(W, xs.max() + 3), min(H, ys.max() + 3)
    # soft edges: the original alpha, a pixel of overlap into neighbouring parts so no seam shows
    mm = m if n == "trunk" else grow(m, 1) & fg
    if K > 1:
        src_im, mm = (trH if src_im is tr else imH), up(mm) & (True if n == "trunk" else imH[..., 3] > 8)
    layer = np.zeros_like(src_im)
    layer[mm] = src_im[mm]
    nm = role[n]
    # (lossy colour, exact alpha: flat art looks the same at a third of the size; jsDelivr serves a repo of 50 MB at most)
    Image.fromarray(layer[y0 * K : y1 * K, x0 * K : x1 * K].astype(np.uint8)).save(f"{A.out}/{nm}.webp", quality=A.quality, alpha_quality=100, method=6)
    piv = pivots[n]
    q = {"img": nm + ".webp", "pivot": [int(piv[0] - x0), int(piv[1] - y0)], "at": [int(piv[0]), int(piv[1])], "z": z[n]}
    if parent.get(n):
        q["parent"] = role[parent[n]]
    if n in aims:
        q["aim"] = aims[n]
    # every limb turns forward the same way (the engine's guess from the piece's shape fails for a raised arm)
    if n != "trunk" and n != "head" and not n.startswith("float"):
        q["sign"] = 1
    # the trunk stands on its pivot: + leans it forward (the engine's guess from the piece fails when a long tail or coat
    # puts the pivot in its upper half)
    if n == "trunk":
        q["sign"] = -1
    # a beast's head nods down with +
    if (QUAD or BLOB or CENT) and n == "head":
        q["sign"] = -1
    if n.startswith("wing"):
        q["wing"] = 0 if n.startswith("wing_n") else 0.7
        # (a girl's wings beat slower and narrower than a flier's, an insect girl's as fast: rig-monster.json "flap")
        if GIRL or "flap" in OVER:
            q["wamp"], q["wper"] = OVER.get("flap", [14, 110])
    # (each appendage a little behind the one before it: a wave along a row of tentacles, legs stepping in turn)
    if n in limb_meta:
        q.update(limb_meta[n])
    if n.startswith("float"):
        q["float"] = round(float(np.random.default_rng(len(rig["parts"])).uniform(0, 6.28)), 2)
    rig["parts"][nm] = q
# (wings standing high over it: its height for the stage is this share of its picture's, so the body is not drawn small)
if OVER.get("tall"):
    rig["h"] = int(rig["h"] * OVER["tall"])
    for k in ("lie", "legs"):
        if k in rig:
            rig[k] = round(rig[k] / OVER["tall"], 3)
# (where a breath leaves it, in idle-frame pixels: rig-monster.json "mouths": [[part, x, y], …])
if OVER.get("mouths"):
    rig["mouths"] = OVER["mouths"]
json.dump(rig, open(f"{A.out}/rig.json", "w"), indent=1)
print(json.dumps({k: (v["at"], v["z"], v.get("parent")) for k, v in rig["parts"].items()}))

if A.check:
    # check sheet: original | part colours with joints | each part alone (trunk shows its fill)
    from PIL import ImageDraw

    S = Image.new("RGBA", (W * 3, H), (70, 70, 80, 255))
    S.alpha_composite(src, (0, 0))
    colors = {"trunk": (230, 60, 60), "head": (230, 220, 60), "arm_l": (60, 90, 240), "arm_r": (60, 220, 230), "weapon": (240, 240, 240), "weapon2": (200, 200, 120), "leg_l": (60, 200, 80), "leg_r": (220, 70, 220)}
    cm = np.zeros((H, W, 4), np.uint8)
    for n, c in colors.items():
        cm[mask[n]] = (*c, 255)
    cm[f] = (140, 30, 30, 255)
    S.alpha_composite(Image.fromarray(cm), (W, 0))
    tri = np.zeros((H, W, 4), np.uint8)
    tri[trunk_full] = tr[trunk_full].astype(np.uint8)
    S.alpha_composite(Image.fromarray(tri), (2 * W, 0))
    dr = ImageDraw.Draw(S)
    for n, p in pivots.items():
        x, y = p[0] + W, p[1]
        dr.ellipse((x - 4, y - 4, x + 4, y + 4), outline=(0, 0, 0), fill=(255, 255, 255))
        dr.text((x + 6, y - 6), f"{role[n]} z{z.get(n)}", fill=(255, 255, 255))
    S.convert("RGB").save(A.check)
