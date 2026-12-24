#!/usr/bin/env python3
"""Writes Codex jobs for the monster-girl look (cfg.monGirl): a new idle frame per monster, drawn as a monster girl in
the pose of its own idle frame, then cut into a rig like any monster (make-rig-monster-jobs.py --girl, rig-monster.py --src).
Three references per monster:
  1  assets/m/<id>/idle.webp on a flat background, 2x: pose, framing, facing, what it holds and in which hand
  2  <raw>/rig/girl/lao/<id>.png: the design (hair, ears, horns, outfit, colours), from the userscript 娘化怪物换皮
     (greasyfork 538533 by LaoTY, MIT); the pictures stay in the raw folder, never in the repo
  3  the player chibi base (<raw>/rig/pl2/sheets/base_a.png), mirrored to face left: proportions and art style
A monster without a design in lao/ (the ones added on 2026-12-23) is designed by its note in hints.tsv instead, reference 2
then being one of our own finished girls (STYLE), for the art style only.
phase idle -> <raw>/rig/girl/sheets/<id>_idle.png; tools/rig-girl-idle.py keys and frames it into <raw>/rig/girl/idle/<id>.png
usage: make-rig-girl-jobs.py <raw_dir> <id> ...
A monster Codex keeps getting wrong takes a note of its own from <raw_dir>/rig/girl/hints.tsv (id, phase, note).
"""
import json
import os
import sys

from PIL import Image, ImageOps

RAW, IDS = sys.argv[1], sys.argv[2:]
GIRL = os.path.join(RAW, "rig", "girl")
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
PROMPT = (
    "Use your image generation tool to create ONE image, then reply with the absolute path of the saved PNG and nothing else.\n\n"
    "Reference image 1 is a monster from a 2D battle game (flat vector art, soft cel shading, no black outlines), standing in 3/4 view "
    "facing LEFT. Reference image 2 is a fan design of the same monster as a cute monster girl (a pixel-art portrait). Reference image 3 "
    "is the body type our game uses for its chibi characters (big round head, small body), also facing LEFT.\n"
    "Task: draw that monster girl as a game sprite: the girl of image 2 (her face, hair colour and style, ears, horns, antennae, tail, "
    "wings, outfit and its colours, and the monster's features she keeps) with the chibi proportions of image 3, in the art style of "
    "image 1 (flat colours, soft cel shading, smooth clean shapes, no pixel art, no black outlines).\n"
    "{pose}"
    "Both arms clearly apart from the body with a gap between arm and body, both legs apart and both feet visible, like image 3.\n"
    "She is fully clothed in the outfit of image 2 (a modest dress, tunic or armour covering the body), a friendly cute game character.\n"
    "Background: perfectly flat {bg} everywhere outside her. No text, no shadow, no floor, no frame. Do not use {bg} on her.\n"
    "Output: square, same framing as image 1.\n"
)
OWN = (
    "Use your image generation tool to create ONE image, then reply with the absolute path of the saved PNG and nothing else.\n\n"
    "Reference image 1 is a monster from a 2D battle game (flat vector art, soft cel shading, no black outlines) facing LEFT. "
    "Reference image 2 is a FINISHED monster girl of the same game, made from ANOTHER monster: it shows the art style, the face style, the "
    "chibi proportions, the size and the finish to match exactly, NOT the design. Reference image 3 is the game's chibi body type, facing LEFT.\n"
    "Task: design and draw the monster of image 1 as a monster girl in the style of image 2: a grown-up adult woman in the game's chibi "
    "proportions, who is at once recognised as the monster of image 1 by its colours and features (the design is given below).\n"
    "{pose}"
    "Both arms clearly apart from the body with a gap between arm and body, both legs apart and both feet visible, like image 3.\n"
    "She is fully clothed in a modest, dignified outfit covering chest, belly and hips, with sleeves or armour and leggings, tights or tall "
    "boots; nothing revealing. A friendly heroic game character.\n"
    "Everything of her, with horns, wings and tail, lies inside the picture with a margin; wings and tail are drawn clear of the arms.\n"
    "Background: perfectly flat {bg} everywhere outside her. No text, no shadow, no floor, no frame. Do not use {bg} on her.\n"
    "Output: square, same framing as image 1.\n"
)
STYLE = {"copy": "pyre_hunter", "stand": "griffin"}
# a monster standing on two legs (its rig a biped, robed or centaur) gives her its pose and what it holds; a beast, a flier,
# a blob, a fish or a bug gives only its features, she stands like the player chibi
POSE = {
    "copy": "Pose: EXACTLY the pose of image 1: same position and size in the picture, feet on the same ground line, standing in 3/4 "
    "view facing LEFT, and holding the SAME object as image 1 (same weapon, same size) in the SAME hand at the same place; if image 1 "
    "holds nothing, the hands are empty fists.\n",
    "stand": "Pose: the fighting stance of image 3: standing on two legs in 3/4 view facing LEFT, empty fists, about as tall in the "
    "picture as image 1's monster is wide or tall, feet near the bottom of the picture. She keeps the monster's features of images 1 "
    "and 2 on her body (its ears, horns, antennae, wings, shell, tail, fins, spots or fur as a hood, cape or accessories), but she has "
    "a girl's arms and legs and holds nothing.\n",
}
COPY = {"biped", "robed", "centaur"}
BGS = {"green #00FF00": (0, 255, 0), "magenta #FF00FF": (255, 0, 255), "blue #0000FF": (0, 0, 255)}


def background(*ims):
    # the key colour farthest from every colour of the monster and of the design
    px = [p[:3] for im in ims for p in im.convert("RGBA").resize((160, 160)).get_flattened_data() if p[3] > 200][::5]
    far = lambda c: min(sum((a - b) ** 2 for a, b in zip(p, c)) for p in px)
    return max(BGS, key=lambda k: far(BGS[k]))


HP = os.path.join(GIRL, "hints.tsv")
HINTS = [l.rstrip("\n").split("\t", 2) for l in open(HP) if l.count("\t") >= 2] if os.path.exists(HP) else []
for d in ("ref", "prompts"):
    os.makedirs(os.path.join(GIRL, d), exist_ok=True)
base = ImageOps.mirror(Image.open(os.path.join(RAW, "rig", "pl2", "sheets", "base_a.png")).convert("RGB"))
style = os.path.join(GIRL, "ref", "base_left.png")
if not os.path.exists(style):
    base.resize((800, 800), Image.LANCZOS).save(style)
rows = []
for mid in IDS:
    im = Image.open(os.path.join(ASSETS, "m", mid, "idle.webp")).convert("RGBA")
    rp = os.path.join(ASSETS, "rig", mid, "rig.json")
    kind = "copy" if not os.path.exists(rp) or json.load(open(rp)).get("tmpl", "biped") in COPY else "stand"
    lp = os.path.join(GIRL, "lao", mid + ".png")
    own = not os.path.exists(lp)
    lao = Image.open(os.path.join(GIRL, "idle800", STYLE[kind] + ".png") if own else lp).convert("RGBA")
    bg = background(im) if own else background(im, lao)
    ref = os.path.join(GIRL, "ref", f"{mid}_idle.png")
    flat = Image.new("RGBA", im.size, BGS[bg] + (255,))
    flat.alpha_composite(im)
    flat.convert("RGB").resize((im.width * 2, im.height * 2), Image.LANCZOS).save(ref)
    # the design on white, at most 800 px
    des = os.path.join(GIRL, "ref", f"{mid}_{'style' if own else 'lao'}.png")
    w = Image.new("RGBA", lao.size, (255, 255, 255, 255))
    w.alpha_composite(lao)
    w = w.convert("RGB")
    w.thumbnail((800, 800))
    w.save(des)
    prompt = os.path.join(GIRL, "prompts", f"{mid}_idle.txt")
    note = "".join(f"Important for this monster: {t}\n" for i, ph, t in HINTS if i == mid and ph == "idle")
    if own and not note:
        sys.exit(f"{mid}: no design in lao/ and no idle note in hints.tsv")
    pose = POSE[kind].replace("images 1 and 2", "image 1") if own else POSE[kind]
    open(prompt, "w").write((OWN if own else PROMPT).replace("{pose}", pose).replace("{bg}", bg) + note)
    rows.append(f"{mid}_idle\t{prompt}\t{ref},{des},{style}")
    print(mid, bg)
open(os.path.join(GIRL, "jobs-idle.tsv"), "w").write("\n".join(rows) + "\n")
