# Sam's Journey (C64) — Jump-Button & Control Remap

An **unofficial control patch** for the Commodore 64 GMod2 cartridge release of
*Sam's Journey* (by Knights of Bytes / Protovision). It moves **jump onto a real
fire button** instead of joystick UP, adds a **pause button**, and gives vines and
the ninja wall-jump modern, intuitive controls.

This is a **patch for a cartridge you already own** — no game code or ROM is
included or distributed here. You apply it to your own dump.

---

## Why

Out of the box, Sam's Journey jumps when you push the joystick **UP**. That's fine
on a one-button C64 stick, but it fights with climbing, doorways, and (especially)
aiming jumps. If you have a controller/adapter that can present extra fire buttons
on the C64 control-port **POT lines** (e.g. the open-source **USBtoC64** adapter),
this patch frees UP for climbing and puts jump where it belongs — on a button.

---

## New control scheme (default build)

| Input | Action |
|-------|--------|
| **FIRE 2** (POTX, pin 5) | **Jump** — tap for a hop, **hold for a higher jump** |
| **UP** | Climb vines, enter doors, look up (no longer jumps) |
| **FIRE 1** (pin 6) | Abilities / attack (unchanged); also **grab onto a wall** as ninja, and **swim** |
| **FIRE 3** (POTY, pin 9) | **Pause** |
| Left / Right / Down | Move / crouch / climb down (unchanged) |

### Vines
- Press **UP** next to a vine to grab and climb it.
- Jumping *past* a vine only grabs it if you're **holding UP** (so you can leap
  across without sticking).
- While airborne, **holding UP** into a vine grabs it (no frame-perfect tap needed).
- Press **JUMP (FIRE 2)** to leap off a vine from anywhere on it.
- Jumping off with UP held won't instantly re-grab; release UP to grab again.
- At the **top** of a vine, UP dismounts onto the ledge instead of launching a jump.

### Ninja wall-jump
- Jump at a wall and press **FIRE 1** to grab on (unchanged).
- Then hold **UP + the direction away from the wall** and press **JUMP (FIRE 2)**
  to leap off diagonally. (Vanilla used FIRE 1 for the leap; it's now the jump button.)

### Swimming
- Press **FIRE 1** to swim (unchanged).
- At the surface, press **JUMP (FIRE 2)** to leap out of the water — **hold** it for
  a higher leap. (Vanilla jumped out on UP; it's now the jump button.)

---

## How to apply

You need your own dump of the cartridge, either the **GMod2 flash image**
(`sams-journey-gmod2-flash.bin`, 512 KiB) or the **`.crt`** container
(`sams-journey-gmod2.crt`).

### Option A — Python patcher (recommended)

`sams_journey_jump_patch.py` finds each patch site by byte-signature (not fixed
offsets), so it works on the `.bin` or the `.crt`, is tolerant of minor layout
differences, refuses the wrong file, and can be reverted.

```
python sams_journey_jump_patch.py sams-journey-gmod2.crt
```

Options:
- `--pot x|y` — which POT line carries **jump**. `x` = POTX/pin 5 (**FIRE 2**,
  default). `y` = POTY/pin 9 (FIRE 3) — note this then shares a line with pause,
  so only use it if you don't need the pause button.
- `--polarity low|high` — does your button read **low** or **high** when pressed?
  Default `low` (correct for an adapter that charges the POT line on press). If
  jump fires on release or fires constantly, re-run with `--polarity high`.
- `--revert` — restore the original, unpatched game.
- `-o FILE` — write to a different file instead of patching in place.
- A `.bak` backup is written automatically (disable with `--no-backup`).

Requires Python 3.

### Option B — IPS patch (default build only)

If you don't want to run Python, apply the matching IPS with any IPS tool
(Floating IPS / "Flips", Lunar IPS, or an online applier):

- `sams-journey-gmod2.crt.ips`        → apply to your `.crt`
- `sams-journey-gmod2-flash.bin.ips`  → apply to your `.bin`

The IPS files encode the **default build** (jump on FIRE 2 / POTX, polarity low,
pause on FIRE 3). For any other combination, use the Python patcher.

**Your original file must match**, or the IPS will corrupt it. Verify first:

| File | Size (bytes) | CRC32 (original) | CRC32 (after patch) |
|------|--------------|------------------|---------------------|
| `.crt` | 527440 | `83AB353A` | `68AAF954` |
| `.bin` | 524288 | `5C49088E` | `C35C7D18` |

If your original's CRC32 doesn't match, your dump is a different build — use the
Python patcher (Option A), which locates the sites by signature instead.

---

## Hardware notes

- The patch also switches the game's **POT multiplexer to control port 2**, which
  is the port the game reads directions from, so the adapter's POT buttons are seen.
- Designed for the **USBtoC64** adapter routing **FIRE 2 → POTX (pin 5)** and
  **FIRE 3 → POTY (pin 9)**, driving the line on press. Any adapter that can put a
  button on a POT line works; pick `--polarity` to match how it drives the line.

---

## What's changed (summary)

Jump remap (mux → port 2, POT-line reader, jump trigger), variable jump height,
pause on FIRE 3, vine climb on UP, jump-into-vine grab gate, mid-air grab, vine
jump-off on the jump button, no-up-jump at vine top, a grace latch so jumping off a
vine doesn't instantly re-grab, the ninja wall-jump on the jump button, and the
swim jump-out on the jump button. All injected hook code lives in previously-unused
padding inside the cartridge; nothing grows the image.

## Credits & legal

*Sam's Journey* © Knights of Bytes, published by Protovision. This is an unofficial,
fan-made **control remap** and is not affiliated with or endorsed by them. It
contains **no game code** — only a patch you apply to a copy you legally own. Please
support the developers by buying the game.
