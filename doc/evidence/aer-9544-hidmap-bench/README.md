# AER-9544 (HIDMAP1): a virtual HID panel turns pyEfis's knob

**Virtual device only.** The device here is a Linux `uhid` panel made by
`tools/hidmap_virtual_panel.py` (1209:0001: a dial, two buttons and a
three-position selector). No real USB controller was used.

## The bench run (Beelink, 2026-12-31 16:07 UTC)

fix-gateway was staged on `aer-9544/hidmap1` (6d9759a0) with
`bench-deploy.sh --ref`, and pyEfis was on `dev` (277dc792); see `run2/heads.txt`.
`run.sh` turned `HIDMAP` on and `KNOBSTER` off, so the virtual panel was the
only writer of ENC3 and BTN3. It installed `extras/udev/70-hidmap.rules.example`
and restarted fixgw and pyEfis. Afterwards it put all of that back
(`run2/restored.txt`), and `bench-deploy.sh --restore=fix-gateway` returned
the bench to `dev`.

`run2/probe.log`: RESULT PASS, 17 checks, read over netfix from the live gateway:

- With no device present the plugin waits (`Connected` false), and it connects
  when the panel is created. The gateway runs as `pyefis`, so the udev rule
  gave it the root-only hidraw node.
- The BARO focus binding (`TSBTN136`) gives pyEfis's knob to the baro setting,
  and five dial steps raise BARO from 29.92 to 29.97.
- The selector writes ANLG1 0.5, 1.0 and 0.0 at positions 2, 3 and 1.
- Button 2 is held (BTN4 True), then the panel is unplugged: BTN4 goes False,
  and the plugin shows disconnected with `Input/output error` as the last
  error.
- The panel is created again. The plugin reconnects (`Connections` 2) with no
  restart and BTN4 stays False. After the focus press, five steps down put
  BARO back to 29.92.
- Button 1 writes BTN3 True and then False.
- A 3-byte report (one byte too long) is dropped and counted:
  `Dropped reports` 1, with last drop `report 0 is 3 bytes, the profile says 2`.

`baro-box-strip.png`: the PFD's baro box, cropped from the 1920x1080 frames at
x 995-1135, y 605-655 and scaled 3x nearest-neighbour. From left to right:
before, focused (cyan ring), turned (29.97), unplugged (still 29.97, nothing
moved), after the replug and five steps down (29.92). `run2/frame-turned.png`
and `run2/frame-after_replug.png` are two of the full frames. The red X's are
the air-data tapes: X-Plane was not running, so there was no air data. That
is expected and has nothing to do with this plugin.

`run2/gateway-hidmap.log` holds the gateway's journal lines for the plugin.
The journal keeps only warnings, so it shows the two `HID device lost`
lines: the unplug, and the panel's exit at the end. `run2/panel.log` is the
virtual panel's own record of each command it acted on.

### A short report never reaches the plugin

In a rehearsal before this run, a 1-byte report from the panel did not reach
hidraw. The Beelink's kernel (7.0.0-30) logged `Event data for report 0 was
too short (2 vs 1)` and dropped it. A report that is too long does reach the
plugin. So the bench shows the plugin's drop on a long report, and the unit
tests cover the short one.

## Commands

As `pyefis` on the Beelink, with the branch staged by `bench-deploy.sh --ref
fix-gateway=aer-9544/hidmap1 --owner AVIONICS --issue AER-9544`:

    cd ~/bench-scratch/aer9544
    flock -w 300 /tmp/pyefis-bench.lock sh aer-9544-hidmap-bench/run.sh run2

The strip, from this directory:

    python3 - <<'PY'
    from PIL import Image, ImageDraw
    names = ("before", "focused", "turned", "unplugged", "after_replug")
    box = (995, 605, 1135, 655); S = 3
    w = (box[2] - box[0]) * S; h = (box[3] - box[1]) * S
    out = Image.new("RGB", (w * len(names) + 10 * (len(names) - 1), h + 40), "white"); d = ImageDraw.Draw(out)
    for i, n in enumerate(names):
        im = Image.open("run2/frame-%s.png" % n).convert("RGB").crop(box).resize((w, h), Image.NEAREST)
        x = i * (w + 10); out.paste(im, (x, 40)); d.text((x + 4, 12), n, fill="black")
    out.save("baro-box-strip.png")
    PY

Only the frames for `turned` and `after_replug` are committed. The strip
holds the crops from all five.
