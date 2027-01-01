# Tessera spike page render (AER-5754)

`spike_page.png` (1024x600, the panel's native size) was drawn by
Tessera's own `tests/native/render_screens.cpp` (real panel UI code + LVGL) from `spike_page.json`,
as the keys screen, profile `FIXGW`, page `SPIKE`, back 0.

Environment: Linux x86_64, no system C compiler, python3.13. The toolchain is zig's clang via pip.

## Versions

- tessera-deck: commit 5ab2486e01595c0049fabdc8d0433145654d970e
- LVGL: v9.6.0 (dependencies.lock: lvgl/lvgl 9.6.0~1)
- cJSON: DaveGamble/cJSON v1.7.19 (dependencies.lock: espressif/cjson 1.7.19~2)
- pip: ziglang 0.17.1 (clang 22.1.8), cmake 4.4.5, ninja 1.13.2, pillow 13.0.0
- CONFIG_CJSON_NESTING_LIMIT=16 comes from the repo's own sdkconfig.defaults (no change needed)

## Commands, in order

```sh
D=$PWD/tess1-render   # any empty scratch directory
mkdir -p $D
cd $D

# 0. The layout: the shipped page with sample values, from a fix-gateway checkout
#    (copy spike_page.json from this directory, or regenerate it):
#    PYTHONPATH=src python3 -c "from fixgw.plugins.tessera import protocol; from fixgw.plugins.tessera.page import Page; v={'BARO':29.92,'HEADBUG':275.0,'COURSE':93.0,'NAVSRC':2.0,'MAPRANGE':2}; print(protocol.layout_payload(Page.load('src/fixgw/config/tessera/page.yaml').buttons(lambda k: (v[k],False,False,False,False,False))))" > $D/spike_page.json

# 1. Source
curl -sSL -o tessera.tar.gz https://codeload.github.com/catorendal-a11y/tessera-deck/tar.gz/5ab2486e01595c0049fabdc8d0433145654d970e
tar xzf tessera.tar.gz
mv tessera-deck-5ab2486e01595c0049fabdc8d0433145654d970e tessera

# 2. managed_components (what ESP-IDF would normally download)
mkdir -p dl tessera/managed_components/espressif__cjson
curl -sSL -o dl/lvgl.tar.gz  https://codeload.github.com/lvgl/lvgl/tar.gz/refs/tags/v9.6.0
curl -sSL -o dl/cjson.tar.gz https://codeload.github.com/DaveGamble/cJSON/tar.gz/refs/tags/v1.7.19
(cd dl && tar xzf lvgl.tar.gz && tar xzf cjson.tar.gz)
mv dl/lvgl-9.6.0   tessera/managed_components/lvgl__lvgl
mv dl/cJSON-1.7.19 tessera/managed_components/espressif__cjson/cJSON

# 3. Tools
python3 -m pip install -q --target $D/py ziglang cmake ninja pillow

# 4. Compiler wrappers (CMake wants single executables; zig also provides ar/ranlib)
mkdir -p wrap
printf '#!/bin/sh\nexec %s/py/ziglang/zig cc -target x86_64-linux-gnu "$@"\n'  $D > wrap/cc
printf '#!/bin/sh\nexec %s/py/ziglang/zig c++ -target x86_64-linux-gnu "$@"\n' $D > wrap/c++
printf '#!/bin/sh\nexec %s/py/ziglang/zig ar "$@"\n'     $D > wrap/ar
printf '#!/bin/sh\nexec %s/py/ziglang/zig ranlib "$@"\n' $D > wrap/ranlib
chmod +x wrap/*

# 5. Configure + build with the repo's unmodified tests/native/CMakeLists.txt
#    (pass CMAKE_AR/RANLIB on the FIRST configure; otherwise CMake caches AR-NOTFOUND)
export PYTHONPATH=$D/py PATH=$D/py/bin:$PATH
cmake -S tessera/tests/native -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=$D/wrap/cc -DCMAKE_CXX_COMPILER=$D/wrap/c++ \
  -DCMAKE_AR=$D/wrap/ar -DCMAKE_RANLIB=$D/wrap/ranlib
ninja -C build -j8 render_screens

# 6. Manifest (same format tools/render_screens.py writes; tab separated:
#    screen <out.ppm> <layout.json> <PROFILE> <PAGE> <back 0/1>)
mkdir -p out
printf 'screen\t%s/out/spike_page.ppm\t%s/spike_page.json\tFIXGW\tSPIKE\t0\n' $D $D > out/manifest.txt
./build/render_screens out/manifest.txt     # exit 0, writes a 1024x600 P6 PPM

# 7. PPM -> PNG (as tools/render_screens.py does: Image.open(ppm).save(png))
python3 -c "
from PIL import Image
im = Image.open('out/spike_page.ppm'); im.save('spike_page.png')"
```

Compiler flags are those of the repo's CMakeLists (C11 / C++17, `LV_CONF_INCLUDE_SIMPLE=1`,
`LV_USE_LZ4_INTERNAL=1`, `tests/native/lv_conf.h`) plus CMake's Release `-O3 -DNDEBUG`.
The renderer's clock is fixed at 14:32 (render_screens.cpp).

## The rail (TESS3, AER-6960)

`rail_spike.png` and `rail_map.png` are the two shipped pages with the rail the
plugin sends: the keys button (the first page) and a map button (`lc:e110`).
The firmware lights the button whose page the header names. Drawn by the same
renderer, built as above from 5ab2486e. `build_rail`, `rail_pressed`,
`refresh_rail` and `deck_model_rail_from_json` are unchanged at v1.2.12, the
firmware on board 1, apart from `build_rail`'s pixel scaling (`sc()`), and the
icon pack (`main/ui/icon_pack_map.h`) is the same file.

The renderer has no manifest line for a rail, so `render_rail.patch` adds one:
`rail <json-file>` hands the file to `deck_model_rail_from_json`, as `AD_RAIL`
does. It touches only `tests/native/render_screens.cpp`, not the panel UI.

```sh
# After steps 1 to 5 above:
patch -p1 -d tessera < render_rail.patch
ninja -C build render_screens

# The layouts and the rail, from a fix-gateway checkout (MAPRANGE in NM since MAPNM1):
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
v={'BARO':29.92,'HEADBUG':275.0,'COURSE':93.0,'NAVSRC':2.0,'MAPRANGE':10.0}
read=lambda k:(v[k],False,False,False,False,False)
for n,f in (('rail_spike','page.yaml'),('rail_map','map.yaml')):
    open('$D/%s.json'%n,'w').write(protocol.layout_payload(Page.load('src/fixgw/config/tessera/'+f).buttons(read)))
open('$D/rail.json','w').write(protocol.rail_line([('MAP','lc:e110')])[len('AD_RAIL '):])"

printf 'rail\t%s/rail.json\nscreen\t%s/out/rail_spike.ppm\t%s/rail_spike.json\tFIXGW\tSPIKE\t0\nscreen\t%s/out/rail_map.ppm\t%s/rail_map.json\tFIXGW\tMAP\t0\n' $D $D $D $D $D > out/rail.txt
./build/render_screens out/rail.txt
python3 -c "
from PIL import Image
for n in ('rail_spike','rail_map'): Image.open('out/%s.ppm'%n).save(n+'.png')"
```

## The autopilot page (TESS5, AER-7033)

`ap_states.png` is the shipped `config/tessera/autopilot.yaml` in four states
of the autopilot source, each a 1024x600 render from the same renderer and
rail patch, put in a 2 x 2 grid (8 px white gutter):

- top left `ap_before`: AP and FD on, HDG active with NAV armed, VS active
  with ALT armed;
- top right `ap_after`: both captures done, NAV (GPS) and ALT active;
- bottom left `ap_caps`: a source whose APCAPS lists AP, FD, HDG, NAV, ALT,
  VS and LVL, flying ROL and PIT: IAS, YD and APR greyed;
- bottom right `ap_nodata`: APLAT old, so every mode key reads NO DATA.

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
page = Page.load('src/fixgw/config/tessera/autopilot.yaml')
caps = 'AP,FD,YD,LVL,HDG,TRK,NAV,APR,IAS,VNAV,VS,ALT'
base = dict(HEADBUG=95.0, ALTSEL=8500, VSSEL=700, IASSEL=105.0, APENG=False,
            FDENG=False, YDENG=False, APLAT='', APLATARM='', APVERT='',
            APVERTARM='', APALTCAP=False, APCAPS=caps, APMSG='')
states = {
    'ap_before': dict(APENG=True, FDENG=True, APLAT='HDG', APLATARM='GPS', APVERT='VS', APVERTARM='ALT'),
    'ap_after': dict(APENG=True, FDENG=True, APLAT='GPS', APVERT='ALT'),
    'ap_caps': dict(APENG=True, APLAT='ROL', APVERT='PIT', APCAPS='AP,FD,HDG,NAV,ALT,VS,LVL'),
    'ap_nodata': dict(APENG=True, APLAT='HDG', APVERT='ALT', _old='APLAT'),
}
for name, st in states.items():
    v = dict(base, **{k: x for k, x in st.items() if not k.startswith('_')})
    old = st.get('_old')
    read = lambda k: (v[k], False, k == old, False, False, False)
    open('$D/%s.json' % name, 'w').write(protocol.layout_payload(page.buttons(read)))
open('$D/rail_autopilot.json', 'w').write(
    protocol.rail_line([('MAP', 'lc:e110'), ('AUTOPILOT', 'lc:e1de')])[len('AD_RAIL '):])"

printf 'rail\t%s/rail_autopilot.json\n' $D > out/ap.txt
for n in ap_before ap_after ap_caps ap_nodata; do
  printf 'screen\t%s/out/%s.ppm\t%s/%s.json\tFIXGW\tAUTOPILOT\t0\n' $D $n $D $n >> out/ap.txt
done
./build/render_screens out/ap.txt
python3 -c "
from PIL import Image
ims = [Image.open('out/%s.ppm' % n) for n in ('ap_before', 'ap_after', 'ap_caps', 'ap_nodata')]
w, h = ims[0].size
g = Image.new('RGB', (w * 2 + 8, h * 2 + 8), (255, 255, 255))
for i, im in enumerate(ims):
    g.paste(im, ((i % 2) * (w + 8), (i // 2) * (h + 8)))
g.save('ap_states.png')"
```

## The flight plan page (TESS7, AER-7035)

`fpl_launchers.png` is the shipped `tessera/flightplan.yaml` with the four-page
rail, the FPL button lit. Drawn by the same renderer build as above, from a
fix-gateway checkout (the plugin imports `serial`, so pyserial must be on the
path):

```sh
D=$PWD/tess1-render
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
p = Page.load('src/fixgw/config/tessera/flightplan.yaml')
open('$D/fpl_launchers.json', 'w').write(protocol.layout_payload(p.buttons(lambda k: (0, False, False, False, False, False))))
open('$D/rail_fpl.json', 'w').write(protocol.rail_line([('MAP', 'lc:e110'), ('AUTOPILOT', 'lc:e1de'), ('FPL', 'lc:e53e')])[len('AD_RAIL '):])"

printf 'rail\t%s/rail_fpl.json\nscreen\t%s/out/fpl_launchers.ppm\t%s/fpl_launchers.json\tFIXGW\tFPL\t0\n' $D $D $D > out/fpl.txt
./build/render_screens out/fpl.txt
python3 -c "
from PIL import Image
Image.open('out/fpl_launchers.ppm').save('fpl_launchers.png')"

## The map page (TESS9, AER-7530)

`map_layers.png` is the shipped `config/tessera/map.yaml` side by side (8 px
white gutter): left, every layer at its default, track up, ND off; right, nav style with radar,
METAR, waypoints and airways on, roads, rivers, traffic and airspace off, north up (MAPORIENT1) and the ND on the arc (TESSND1), grey under north up (NDNUP1). `rail_map.png` is
the left one alone, with the rail the shipped connection sends. Both were
drawn by the renderer built as above from 5ab2486e with the rail patch, on the
Beelink bench with gcc in place of zig (the output is pixel-identical).
`map_layouts.py` writes the layouts and the rail (`rail_pages.json`); `rail_map.json` is `map_layers_default.json`. The DECLUTTER renders this replaced
(`map_declutter.png`, `map_dcltr*.json`) were removed with the key.

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
PYTHONPATH=src python3 doc/plugins/images/tessera/map_layouts.py $D

printf 'rail\t%s/rail_pages.json\n' $D > out/m.txt
for n in map_layers_default map_layers_wx; do
  printf 'screen\t%s/out/%s.ppm\t%s/%s.json\tFIXGW\tMAP\t0\n' $D $n $D $n >> out/m.txt
done
./build/render_screens out/m.txt
python3 -c "
from PIL import Image
ims = [Image.open('out/%s.ppm' % n) for n in ('map_layers_default', 'map_layers_wx')]
w, h = ims[0].size
g = Image.new('RGB', (w * 2 + 8, h), (255, 255, 255))
for i, im in enumerate(ims):
    g.paste(im, (i * (w + 8), 0))
g.save('map_layers.png')
ims[0].save('rail_map.png')"
```

## The refusal banner (AER-7033)

`ap_refusal.png` is the shipped `config/tessera/autopilot.yaml` with AP and
FD on, HDG and ALT flying. On the left, nothing else is showing. On the
right, the banner the plugin sends after the source refuses a NAV press with
"NAV refused: no signal on NAV1" on `APMSG`. The banner arrived after 0.9.0,
so this render is from firmware v1.2.12 (f1697322), the firmware on board 1.
The LVGL and cJSON versions are the same, and steps 1 to 5 above are run with
that commit.

The renderer has no manifest line for a banner, so `render_notice.patch`
adds two, against v1.2.12: `rail <json-file>`, as `render_rail.patch` does
for 5ab2486e, and `notice <level> <seconds> <text>`, which hands its
arguments to `deck_model_notice_from_line`, as `AD_NOTIFY` does. The patch
touches only `tests/native/render_screens.cpp`, not the panel UI. The next
`screen` line draws the banner (`ui.cpp` `update_notice`).

```sh
# Steps 1 to 5 above with f1697322 in place of 5ab2486e, then:
patch -p1 -d tessera < render_notice.patch
ninja -C build render_screens

# The layout, the rail and the banner line, from a fix-gateway checkout:
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
page = Page.load('src/fixgw/config/tessera/autopilot.yaml')
caps = 'AP,FD,YD,LVL,HDG,TRK,NAV,APR,IAS,VNAV,VS,ALT'
v = dict(HEADBUG=95.0, ALTSEL=8500, VSSEL=700, IASSEL=105.0, APENG=True,
         FDENG=True, YDENG=False, APLAT='HDG', APLATARM='', APVERT='ALT',
         APVERTARM='', APALTCAP=False, APCAPS=caps, APMSG='NAV refused: no signal on NAV1')
read = lambda k: (v[k], False, False, False, False, False)
open('$D/ap_refused.json', 'w').write(protocol.layout_payload(page.buttons(read)))
open('$D/rail_autopilot.json', 'w').write(
    protocol.rail_line([('MAP', 'lc:e110'), ('AUTOPILOT', 'lc:e1de')])[len('AD_RAIL '):])
print(protocol.notify_line('warn', 10, v['APMSG'])[len('AD_NOTIFY '):])" > $D/notice.txt

printf 'rail\t%s/rail_autopilot.json\n' $D > out/n.txt
printf 'screen\t%s/out/ap_quiet.ppm\t%s/ap_refused.json\tFIXGW\tAUTOPILOT\t0\n' $D $D >> out/n.txt
printf 'notice\t%s\n' "$(cat $D/notice.txt)" >> out/n.txt
printf 'screen\t%s/out/ap_refused.ppm\t%s/ap_refused.json\tFIXGW\tAUTOPILOT\t0\n' $D $D >> out/n.txt
./build/render_screens out/n.txt
python3 -c "
from PIL import Image
ims = [Image.open('out/ap_quiet.ppm'), Image.open('out/ap_refused.ppm')]
w, h = ims[0].size
g = Image.new('RGB', (w * 2 + 8, h), (255, 255, 255))
for i, im in enumerate(ims):
    g.paste(im, (i * (w + 8), 0))
g.save('ap_refusal.png')"
```

## The audio page (AUD2, AER-7458)

`audio_listen.png` and `audio_path.png` are the shipped `config/tessera/audio.yaml`
with the seven-page rail of the time (COM1 and COM2 before TESS6f), the AUDIO button lit, each a 2 x 2 grid of 1024x600
renders (8 px white gutter) from the same renderer and rail patch, built as
above from 5ab2486e. The 2026-12-06 redraw (one MODE key, SEAT first) used the
same source built with the Beelink's gcc, `cmake` and `ninja` from pip, in
place of zig. That build draws the old page's `audio_pilot` layout
pixel-identical to the old sheet's top-left tile (PIL `ImageChops.difference`,
no bounding box). The 2026-12-13 redraw (AUD0d, AER-8024: no RADIOS key, the
current seven-page rail with COM and NAV) used that same Beelink build,
`~/bench-scratch/aer-7458/render`, and so did the 2026-12-15 redraw (AUD0e,
AER-8182: the AUX key and the AUX LEVEL row), which added `audio_aux.png`. The states are the audio plugin's keys at first boot
(`doc/audio_panel_keys.md` 6.1), changed as `audio_layouts.py` names them:

- `audio_listen.png`: top left `audio_pilot`, the pilot's seat (path SIM); top
  right `audio_copilot_iso`, the copilot's seat after `MODE ISO`; bottom left
  `audio_passenger`, seat 3 after `MODE CREW` (every receiver off) and off the
  intercom, hearing the alerts and the AUX input;
  bottom right `audio_levels`, the levels view at seat 1 (AUX level -20 dB).
- `audio_aux.png`: the pilot's seat hearing the AUX input at -20 dB, the
  listen view (AUX lit, MENU on key 18) left and the levels view (the AUX
  LEVEL row, no MENU) right.
- `audio_path.png`: `AUDPATH` 2 ANALOG, 4 UNKNOWN, 5 PENDING (with NAV1 on), and
  `AUDPATH` old (the audio plugin stopped), which greys every lamp.

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
mkdir -p $D/aud2
PYTHONPATH=src python3 doc/plugins/images/tessera/audio_layouts.py $D/aud2
cd $D
printf 'rail\t%s/aud2/rail_audio.json\n' $D > out/aud2.txt
for n in audio_pilot audio_copilot_iso audio_passenger audio_levels \
         audio_analog audio_unknown audio_pending audio_nodata \
         audio_aux_listen audio_aux_levels; do
  printf 'screen\t%s/out/%s.ppm\t%s/aud2/%s.json\tFIXGW\tAUDIO\t0\n' $D $n $D $n >> out/aud2.txt
done
./build/render_screens out/aud2.txt
python3 -c "
from PIL import Image
def sheet(names, out):
    ims = [Image.open('out/%s.ppm' % n) for n in names]
    w, h = ims[0].size
    g = Image.new('RGB', (w * 2 + 8, h * 2 + 8), (255, 255, 255))
    for i, im in enumerate(ims):
        g.paste(im, ((i % 2) * (w + 8), (i // 2) * (h + 8)))
    g.save(out)
sheet(['audio_pilot', 'audio_copilot_iso', 'audio_passenger', 'audio_levels'], 'aud2/audio_listen.png')
sheet(['audio_analog', 'audio_unknown', 'audio_pending', 'audio_nodata'], 'aud2/audio_path.png')
a, b = (Image.open('out/%s.ppm' % n) for n in ('audio_aux_listen', 'audio_aux_levels'))
g = Image.new('RGB', (a.width * 2 + 8, a.height), (255, 255, 255))
g.paste(a, (0, 0)); g.paste(b, (a.width + 8, 0)); g.save('aud2/audio_aux.png')"

## The COM page (TESS6f, AER-7528)

`com_page.png` is the shipped `config/tessera/com.yaml`, both radios on one
page, with the six-page rail and the COM button lit. Drawn by the same
renderer and rail patch, built from 5ab2486e with gcc on the Beelink (steps 1
and 2 above, then cmake with no compiler flags).

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
page = Page.load('src/fixgw/config/tessera/com.yaml')
v = dict(COMACTFREQ1=121.5, COMSTDFREQ1=118.005, COMRXVOL1=7, COMSQUELCH1=3,
         COMACTFREQ2=124.1, COMSTDFREQ2=119.25, COMRXVOL2=7, COMSQUELCH2=3)
read = lambda k: (v[k], False, False, False, False, False)
open('$D/com_page.json', 'w').write(protocol.layout_payload(page.buttons(read)))
open('$D/rail_com.json', 'w').write(protocol.rail_line(
    [('MAP', 'lc:e110'), ('AUTOPILOT', 'lc:e1de'), ('FPL', 'lc:e53e'), ('COM', 'lc:e142'),
     ('AUDIO', 'lc:e0f1')]
)[len('AD_RAIL '):])"

printf 'rail\t%s/rail_com.json\nscreen\t%s/out/com_page.ppm\t%s/com_page.json\tFIXGW\tCOM\t0\n' $D $D $D > out/com.txt
./build/render_screens out/com.txt
python3 -c "
from PIL import Image
Image.open('out/com_page.ppm').save('com_page.png')"
```

## The NAV page (NAVR2, AER-7760)

`nav_page.png` is the shipped `config/tessera/nav.yaml` with the seven-page
rail and the NAV button lit, two 1024x600 renders side by side (8 px white
gutter): left, both radios receiving a station (sample values); right, NAV2
on a channel with no station, `NAV2ID` empty and bad, so IDENT is blank. NAV1
CRS reads 077 and NAV2 CRS 360, north as pyEfis reads it (TESSCRS1, AER-9149).
Drawn by the same renderer and rail patch, built with gcc on the Beelink; the
same build redraws `dev`'s page pixel-identical to the image before TESSCRS1.

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
PYTHONPATH=src python3 -c "
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page
page = Page.load('src/fixgw/config/tessera/nav.yaml')
def layout(v, bad=()):
    read = lambda k: (v[k], False, False, k in bad, False, False)
    return protocol.layout_payload(page.buttons(read))
v = dict(NAV1FREQ=113.8, NAV1STDFREQ=114.9, NAV1ID='GVO', NAV2FREQ=110.3, NAV2STDFREQ=108.0, NAV2ID='IGVO', NAV1CRS=77.0, NAV2CRS=0.0)
open('$D/nav_page.json', 'w').write(layout(v))
v.update(NAV2FREQ=108.05, NAV2ID='')
open('$D/nav_no_station.json', 'w').write(layout(v, bad=('NAV2ID',)))
open('$D/rail_nav.json', 'w').write(protocol.rail_line(
    [('MAP', 'lc:e110'), ('AUTOPILOT', 'lc:e1de'), ('FPL', 'lc:e53e'), ('COM', 'lc:e142'),
     ('NAV', 'lc:e09b'), ('AUDIO', 'lc:e0f1')]
)[len('AD_RAIL '):])"

printf 'rail\t%s/rail_nav.json\nscreen\t%s/out/nav_page.ppm\t%s/nav_page.json\tFIXGW\tNAV\t0\nscreen\t%s/out/nav_no_station.ppm\t%s/nav_no_station.json\tFIXGW\tNAV\t0\n' $D $D $D $D $D > out/nav.txt
./build/render_screens out/nav.txt
python3 -c "
from PIL import Image
a = Image.open('out/nav_page.ppm'); b = Image.open('out/nav_no_station.ppm')
g = Image.new('RGB', (a.width * 2 + 8, a.height), 'white')
g.paste(a, (0, 0)); g.paste(b, (a.width + 8, 0)); g.save('nav_page.png')"
```

## The XPDR page (XPDR2, AER-8475)

`xpdr_states.png` and `xpdr_annunciation.png` are the shipped
`config/tessera/xpdr.yaml`, the rail's first page, with the seven-page rail
(`rail_xpdr.json`) and the keys button lit. Each is four 1024x600 renders,
2 by 2 (8 px white gutter), drawn by the same renderer and rail patch, built
with gcc on the Beelink.

- `xpdr_states.png`: 1200 in ALT, replying; two digits entered (`45--`,
  ENTER CODE); the code sent (4521, CODE SENT) before the transponder reports
  it; 7700 (EMERG, red) with IDENT active.
- `xpdr_annunciation.png`: 7777 (RESERVED, amber) in STBY, not replying; GND,
  which lights no mode key; every transponder key failed (red dashes, NO DATA);
  every transponder key old (amber, NO DATA).

```sh
# After steps 1 to 5 and the rail patch above, from a fix-gateway checkout:
PYTHONPATH=src python3 doc/plugins/images/tessera/xpdr_layouts.py $D/xpdr
cd $D/xpdr && mkdir -p out && $D/build/render_screens xpdr.txt
python3 -c "
from PIL import Image
names = ['xpdr_rest', 'xpdr_entering', 'xpdr_sent', 'xpdr_emerg',
         'xpdr_reserved', 'xpdr_gnd', 'xpdr_failed', 'xpdr_stale']
w, h = Image.open('out/xpdr_rest.ppm').size
for sheet, group in (('xpdr_states.png', names[:4]), ('xpdr_annunciation.png', names[4:])):
    g = Image.new('RGB', (w * 2 + 8, h * 2 + 8), 'white')
    for i, n in enumerate(group):
        g.paste(Image.open('out/%s.ppm' % n), ((i % 2) * (w + 8), (i // 2) * (h + 8)))
    g.save(sheet)"
```
