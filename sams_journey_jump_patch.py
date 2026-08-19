#!/usr/bin/env python3
"""
Sam's Journey (C64, GMod2 cartridge) - control remap / vine-climb patcher
=========================================================================

By default Sam's Journey jumps when you push the joystick UP, has no pause on a
button, and only lets you climb/leave vines with awkward inputs. This patcher
rebuilds the controls around a *separate jump button* read from a POT line of the
control port - POTX/pin5 by default (--pot x), or POTY/pin9 (--pot y) - useful
with 2-button joysticks or USB->C64 adapters that expose extra buttons there.

It patches EITHER the raw flash image (sams-journey-gmod2-flash.bin, what VICE
loads via -cartgmod2) OR the .crt cartridge container. Every patch site is located
by byte signature (not fixed offsets), so it works on both file types and refuses
to run on a file it doesn't recognise. Fully reversible with --revert.

WHAT IT CHANGES
---------------
Jump remap (3 sites):
  1. POT mux init ($DC00 $7F->$BF): read the paddle mux from control port 2 (the
     port the joystick is in) so POT_Y/POT_X comes from the adapter there.
  2. Joystick reader (RAM $1AA5): replace the port-1 digital-fire read with a POT
     read -> the game's spare "2nd button" bit (bit5). --pot / --polarity tune it.
  3. Jump trigger ($588E): test bit5 (the new button) instead of UP; consume bit5.

Feel + vine control (extra sites + injected hooks in spare bank-3 ROM):
  4. Variable jump height ($5969): the hold-to-jump-higher sustain now reads the
     jump button (bit5) instead of UP, so holding jump gives a higher jump.
  5. Pause -> FIRE3 ($4906): pause reads POTY/$D41A bit6 instead of a paused flag.
  6. Vine climb on UP: a detour on the standing handler ($57A8 -> hook) lets UP
     grab an adjacent vine and climb.
  7. Jump-into-vine gate ($58A6 -> hook): jumping past a vine only grabs it if UP
     is held (otherwise you jump straight past, SMW-style).
  8. Mid-air grab ($5934 -> hook): while airborne, holding UP grabs an adjacent
     vine (edge taps of up/down/fire still grab too). Airborne-only.
  9. Vine jump-off ($5B34 -> hook): press the jump button on a vine to leap off
     from anywhere on it (with variable height).
 10. No up-jump at vine top ($5BF3): pressing UP at the top dismounts instead of
     launching a jump.
 11. Grace latch (hook + spare RAM $7C30): jumping off a vine with UP held won't
     instantly re-grab it; releasing UP re-enables grabbing.
 12. Ninja wall-jump ($631C): the leap off a wall now triggers on the jump button
     (FIRE2) instead of FIRE1 - hold UP + the away direction and press jump.
     Grabbing onto the wall still uses FIRE1 (a separate action, unchanged).
 13. Swim jump-out ($5B06): leaping out of the water at the surface now triggers on
     the jump button (FIRE2) instead of UP; hold jump for a higher leap. Swimming
     itself still uses FIRE1.

All the injected hook code lives in previously-unused $FF padding at bank-3
$7B98-$7C7F (crt file offset = that +$80). Climb / door entry still uses the held
UP bit and is otherwise untouched.

Default polarity is 'low' because a button that charges the POT line when pressed
makes the SID read a LOW value. If your adapter drives it the other way, use
--polarity high.
"""

import argparse
import os
import sys

WILD = -1  # wildcard byte in a signature
POLARITY = {"high": 0x00, "low": 0xFF}


# ============================================================================
#  Site kinds
# ============================================================================
class Site:
    """A patch whose changing bytes are wildcarded in a single locator, so the
    same locator matches whether the file is original or already patched."""

    def __init__(self, name, locator, edits_orig, edits_patch):
        self.name = name
        self.locator = locator
        self.edits_orig = edits_orig
        self.edits_patch = edits_patch

    def find(self, data):
        n = len(self.locator)
        hits = []
        for i in range(len(data) - n + 1):
            for j, b in enumerate(self.locator):
                if b != WILD and data[i + j] != b:
                    break
            else:
                hits.append(i)
        if len(hits) != 1:
            raise RuntimeError(
                "%s: signature matched %d times (expected 1)" % (self.name, len(hits))
            )
        return hits[0]

    def write(self, data, edits, polarity):
        off = self.find(data)
        for idx, val in edits.items():
            data[off + idx] = val(polarity) if callable(val) else val
        return off


class DualSite:
    """A patch whose opcodes change, so it can't be wildcarded cheaply. We carry
    the full original and patched byte sequences (same length, incl. context) and
    locate by whichever form is present. Exactly one form must appear, exactly
    once - otherwise it's the wrong file (or ambiguous) and we refuse."""

    def __init__(self, name, orig, patch):
        assert len(orig) == len(patch), name
        self.name = name
        self.orig = list(orig)
        self.patch = list(patch)

    @staticmethod
    def _hits(data, sig):
        n = len(sig)
        return [
            i for i in range(len(data) - n + 1)
            if all(data[i + j] == b for j, b in enumerate(sig))
        ]

    def find(self, data):
        ho = self._hits(data, self.orig)
        hp = self._hits(data, self.patch)
        if len(ho) == 1 and len(hp) == 0:
            return ho[0], "orig"
        if len(hp) == 1 and len(ho) == 0:
            return hp[0], "patched"
        raise RuntimeError(
            "%s: found original x%d, patched x%d (expected exactly one form once)"
            % (self.name, len(ho), len(hp))
        )

    def apply(self, data, revert):
        off, _ = self.find(data)
        want = self.orig if revert else self.patch
        data[off:off + len(want)] = bytes(want)
        return off


# ============================================================================
#  Jump remap (original three sites)
# ============================================================================
# Site 1: POT mux init  A9 7F 8D 00 DC  ->  A9 BF 8D 00 DC
MUX = Site("mux", [0xA9, WILD, 0x8D, 0x00, 0xDC],
           edits_orig={1: 0x7F}, edits_patch={1: 0xBF})

# Site 2: Joystick reader (opcodes change; locate by orig OR patched form).
# Patched: LDA $D41x / EOR #PP / AND #$40 / LSR / STA $1AC2
JOY_ORIG = [0xAD, 0x01, 0xDC, 0x29, 0x10, 0x49, 0x10, 0x0A, 0x8D, 0xC2, 0x1A]
JOY_PATCH_LOC = [0xAD, WILD, 0xD4, 0x49, WILD, 0x29, 0x40, 0x4A, 0x8D, 0xC2, 0x1A]
JOY_POT_INDEX = 1
JOY_POL_INDEX = 4
POT = {"x": 0x19, "y": 0x1A}  # x -> FIRE2 (POTX/$D419), y -> FIRE3 (POTY/$D41A)

# Site 3: Jump trigger  AD 25 51 29 ?? F0 2B AD 25 51 29 ??
JMP = Site("jump",
           [0xAD, 0x25, 0x51, 0x29, WILD, 0xF0, 0x2B, 0xAD, 0x25, 0x51, 0x29, WILD],
           edits_orig={4: 0x01, 11: 0xFE}, edits_patch={4: 0x20, 11: 0xDF})


def _find_joy(data):
    for sig, state in ((JOY_ORIG, "orig"), (JOY_PATCH_LOC, "patched")):
        n = len(sig)
        hits = [
            i for i in range(len(data) - n + 1)
            if all(b == WILD or data[i + j] == b for j, b in enumerate(sig))
        ]
        if len(hits) == 1:
            return hits[0], state
        if len(hits) > 1:
            raise RuntimeError("joystick: signature matched %d times" % len(hits))
    raise RuntimeError("joystick reader signature not found")


# ============================================================================
#  Feel + vine control sites
# ============================================================================
DUAL_SITES = [
    # 4. Variable jump-height sustain: A9 01 (test UP held) -> A9 20 (test jump bit5)
    DualSite("jump-height",
             [0xCE, 0x4A, 0x51, 0xF0, 0x15, 0xA9, 0x01, 0xAC, 0x3E, 0x51],
             [0xCE, 0x4A, 0x51, 0xF0, 0x15, 0xA9, 0x20, 0xAC, 0x3E, 0x51]),
    # 5. Pause: LDA $1A84/AND #$20/BEQ  ->  LDA $D41A/AND #$40/BNE  (FIRE3 = POTY)
    DualSite("pause",
             [0xAD, 0x84, 0x1A, 0x29, 0x20, 0xF0, 0x08],
             [0xAD, 0x1A, 0xD4, 0x29, 0x40, 0xD0, 0x08]),
    # 6. Vine climb on UP: standing handler $57A8 LDA $513C -> JMP $7B98 (hook)
    DualSite("vine-climb",
             [0xAD, 0x3C, 0x51, 0xF0, 0x1B, 0xAD, 0x2D, 0x51],
             [0x4C, 0x98, 0x7B, 0xF0, 0x1B, 0xAD, 0x2D, 0x51]),
    # 7. Jump-into-vine gate: $58A6 JSR $61C9 -> JSR $7C20 (hook)
    DualSite("jump-grab-gate",
             [0xAD, 0x2D, 0x51, 0xD0, 0x05, 0x20, 0xC9, 0x61, 0x90, 0x0F],
             [0xAD, 0x2D, 0x51, 0xD0, 0x05, 0x20, 0x20, 0x7C, 0x90, 0x0F]),
    # 8. Mid-air grab: $5934 LDA $5125/AND #$13 -> JSR $7C40 + NOP NOP (hook)
    DualSite("midair-grab",
             [0xAD, 0x3C, 0x51, 0xD0, 0x1C, 0xAD, 0x25, 0x51, 0x29, 0x13, 0xF0, 0x15],
             [0xAD, 0x3C, 0x51, 0xD0, 0x1C, 0x20, 0x40, 0x7C, 0xEA, 0xEA, 0xF0, 0x15]),
    # 9. Vine jump-off: $5B34 LDA $5124 -> JMP $7C60 (hook)
    DualSite("vine-jump-off",
             [0x20, 0xD1, 0x60, 0x60, 0xAD, 0x24, 0x51, 0x29, 0x10, 0xF0, 0x24],
             [0x20, 0xD1, 0x60, 0x60, 0x4C, 0x60, 0x7C, 0x29, 0x10, 0xF0, 0x24]),
    # 10. No up-jump at vine top: $5BF3 LDA #$0D/JSR $5272 -> JMP $5BD7 (dismount)
    DualSite("no-up-jump-top",
             [0xAD, 0x25, 0x51, 0x29, 0xFE, 0x8D, 0x25, 0x51, 0xA9, 0x0D, 0x20, 0x72, 0x52],
             [0xAD, 0x25, 0x51, 0x29, 0xFE, 0x8D, 0x25, 0x51, 0x4C, 0xD7, 0x5B, 0x72, 0x52]),
    # 12. Ninja wall-jump: state-6 handler $631C leap trigger FIRE1 edge (#$10)
    #     -> jump button / FIRE2 edge (#$20). Grab-onto-wall (FIRE1) is a separate
    #     path, left as-is; only the leap-off trigger moves to the jump button.
    DualSite("ninja-walljump",
             [0xAD, 0x25, 0x51, 0x29, 0x10, 0xF0, 0x3E, 0xA9, 0x00, 0x8D, 0x25, 0x51],
             [0xAD, 0x25, 0x51, 0x29, 0x20, 0xF0, 0x3E, 0xA9, 0x00, 0x8D, 0x25, 0x51]),
    # 13. Swim jump-out ($5B06, airborne handler water branch $513C!=0): leaving the
    #     water near the surface triggered on UP edge (#$01) and consumed UP (#$FE).
    #     Move the trigger to the jump button / FIRE2 edge (#$20) and consume it
    #     (#$DF). Height sustain is already FIRE2 (site 4), so tap = small hop out,
    #     hold = big leap out. The surface tile-checks in between are unchanged.
    DualSite("swim-jump-out",
             [0xAD, 0x3C, 0x51, 0xF0, 0x28, 0xAD, 0x25, 0x51, 0x29, 0x01, 0xF0, 0x21,
              0xA0, 0x08, 0xA9, 0x06, 0x20, 0x9A, 0x3C, 0x29, 0x88, 0xD0, 0x16,
              0xA0, 0x09, 0xA9, 0x06, 0x20, 0x9A, 0x3C, 0x29, 0x88, 0xD0, 0x0B,
              0xAD, 0x25, 0x51, 0x29, 0xFE, 0x8D, 0x25, 0x51, 0x20, 0xD1, 0x60],
             [0xAD, 0x3C, 0x51, 0xF0, 0x28, 0xAD, 0x25, 0x51, 0x29, 0x20, 0xF0, 0x21,
              0xA0, 0x08, 0xA9, 0x06, 0x20, 0x9A, 0x3C, 0x29, 0x88, 0xD0, 0x16,
              0xA0, 0x09, 0xA9, 0x06, 0x20, 0x9A, 0x3C, 0x29, 0x88, 0xD0, 0x0B,
              0xAD, 0x25, 0x51, 0x29, 0xDF, 0x8D, 0x25, 0x51, 0x20, 0xD1, 0x60]),
]


# ============================================================================
#  Injected hook code (bank-3 padding $7B98-$7C7F). Located via a nearby unique
#  bank-3 anchor so the same RAM->file mapping works for .bin and .crt alike.
# ============================================================================
HOOK_RAM = 0x7B98
ANCHOR_RAM = 0x6106
ANCHOR = [0xA9, 0xFF, 0x20, 0x5D, 0x3B, 0x20, 0x81, 0x3C, 0xA9, 0xF5, 0xD0, 0x0E]

# 232 bytes: vine-climb routine, jump-grab gate, mid-air grab, vine jump-off and
# grace-latch stub, with the untouched $FF gaps between them. (latch var = $7C30.)
HOOK_BLOB = bytes.fromhex(
    "ad25512901f011ad255129fe8d2551a2"
    "0020c961b0029006ad3c514cab57a008"
    "a907209a3c2980f0034c107ca009a907"
    "209a3c2980f0034c107ca008a908209a"
    "3c2980f0034c107ca009a908209a3c29"
    "80f0034c107ca008a909209a3c2980f0"
    "034c107ca009a909209a3c2980f0034c"
    "107cad3c514cab574c1e61ffffffffff"
    "ffffffffffffffff20c961b009ad2451"
    "2901f00218603860ffffffffffffffff"
    "ffffffffffffffffad25512913d00ead"
    "24512901f00aad307cc901f008a90160"
    "a9008d307ca90060ad25512920f00bad"
    "255129df8d25514c787cad24514c375b"
    "a9018d307c4c995b"
)
HOOK_LEN = len(HOOK_BLOB)
HOOK_FF = b"\xff" * HOOK_LEN


def _find_unique(data, sig):
    n = len(sig)
    hits = [
        i for i in range(len(data) - n + 1)
        if all(b == WILD or data[i + j] == b for j, b in enumerate(sig))
    ]
    if len(hits) != 1:
        raise RuntimeError("anchor $6106: matched %d times (expected 1)" % len(hits))
    return hits[0]


def _hook_offset(data):
    return _find_unique(data, ANCHOR) - ANCHOR_RAM + HOOK_RAM


def _hook_apply(data, revert):
    off = _hook_offset(data)
    region = bytes(data[off:off + HOOK_LEN])
    if region not in (HOOK_BLOB, HOOK_FF):
        raise RuntimeError("hook region ($7B98) has unexpected content")
    data[off:off + HOOK_LEN] = HOOK_FF if revert else HOOK_BLOB
    return off


# ============================================================================
#  Orchestration
# ============================================================================
def detect_all(data):
    """Raise if any site/anchor is missing (i.e. wrong file)."""
    MUX.find(data)
    _find_joy(data)
    JMP.find(data)
    for s in DUAL_SITES:
        s.find(data)
    _hook_offset(data)


def transform(data, revert, polarity, pot):
    detect_all(data)
    before = bytes(data)

    MUX.write(data, MUX.edits_orig if revert else MUX.edits_patch, polarity)
    JMP.write(data, JMP.edits_orig if revert else JMP.edits_patch, polarity)

    joy_off, _ = _find_joy(data)
    if revert:
        for k, b in enumerate(JOY_ORIG):
            data[joy_off + k] = b
    else:
        for k, b in enumerate(JOY_PATCH_LOC):
            if k == JOY_POL_INDEX:
                b = POLARITY[polarity]
            elif k == JOY_POT_INDEX:
                b = POT[pot]
            data[joy_off + k] = b

    for s in DUAL_SITES:
        s.apply(data, revert)

    _hook_apply(data, revert)

    return bytes(data) != before


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Sam's Journey (C64) control remap: jump on a POT button, "
                    "plus pause-on-FIRE3 and full vine climb/grab/jump-off.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Works on sams-journey-gmod2-flash.bin OR sams-journey-gmod2.crt.",
    )
    p.add_argument("file", help="the .bin flash image or .crt cartridge to patch")
    p.add_argument(
        "--pot", choices=["x", "y"], default="x",
        help="which POT line carries the jump button: 'x' = POTX/pin5 (FIRE2 on "
        "the USBtoC64 adapter, default), 'y' = POTY/pin9 (FIRE3).",
    )
    p.add_argument(
        "--polarity", choices=["high", "low"], default="low",
        help="does the button read HIGH or LOW when pressed? (default: low, "
        "correct for an adapter that charges the POT line on press). Flip if "
        "jump fires on release / fires constantly.",
    )
    p.add_argument("--revert", action="store_true", help="restore the original unpatched code")
    p.add_argument("--no-backup", action="store_true", help="do not write a .bak backup")
    p.add_argument("-o", "--output", help="write to this file instead of patching in place")
    args = p.parse_args(argv)

    if not os.path.isfile(args.file):
        p.error("no such file: %s" % args.file)

    with open(args.file, "rb") as f:
        data = bytearray(f.read())

    try:
        changed = transform(data, args.revert, args.polarity, args.pot)
    except RuntimeError as e:
        print("ERROR: %s\n       is this the correct GMod2 flash (.bin) or .crt image?"
              % e, file=sys.stderr)
        return 2

    if not changed and not args.output:
        state = "original (unpatched)" if args.revert else \
            "patched (polarity=%s)" % args.polarity
        print("Nothing to do - file is already %s." % state)
        return 0

    out = args.output or args.file
    if not args.output and not args.no_backup:
        bak = args.file + ".bak"
        if not os.path.exists(bak):
            with open(bak, "wb") as f:
                f.write(open(args.file, "rb").read())
            print("Backup written: %s" % bak)
        else:
            print("Backup already exists: %s (left untouched)" % bak)

    with open(out, "wb") as f:
        f.write(data)

    if args.revert:
        print("Reverted to the original game.")
    else:
        potname = {"x": "POTX/pin5 (FIRE2)", "y": "POTY/pin9 (FIRE3)"}[args.pot]
        print("Patched: JUMP on %s (polarity=%s, pot mux -> port 2), pause on FIRE3,"
              % (potname, args.polarity))
        print("         variable jump height, and full vine climb/grab/jump-off.")
    print("  wrote: %s" % out)
    if not args.revert:
        print(
            "\nRequires the adapter to output your jump button on %s of the\n"
            "control port the game uses (port 2). If jump fires on release or\n"
            "fires constantly, re-run with --polarity high."
            % ("POTX (pin 5)" if args.pot == "x" else "POTY (pin 9)")
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
