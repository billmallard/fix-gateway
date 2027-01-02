# TERR4 (fix-gateway#885): the nuisance replay.  The TAWS2 spike's
# circuits, circling, level-offs and published approaches (its section 4),
# flown through the terrain alert engine over the real terrain they cross,
# from fixtures/nuisance.npz (fixtures/make_nuisance.py says how it was
# made and whose data it holds).
from pathlib import Path

import numpy as np

from fixgw.pack_readers import VOID, TerrainSampler, tile_name
from fixgw.plugins.terrain_alert.engine import NEAR_RUNWAY, UNKNOWN_TERRAIN, Engine, Params
from tests.plugins.terrain_alert.tables import Noise, Runways

FIXTURE = Path(__file__).parent / "fixtures" / "nuisance.npz"
BLOCK = 64
N_POSTS = 3601
SCALE = np.array([1e3, 1e8, 1e8, 1e4, 1e3, 1e2, 1e3])


class BlockTile:
    """A GLO-30 tile of which only some 64 by 64 post blocks are held; a
    post outside them reads void, so the sampler calls it unknown."""

    shape = (N_POSTS, N_POSTS)
    side = -(-N_POSTS // BLOCK)

    def __init__(self, blocks):
        # blocks: (block row, block col) -> int16 array; one stack, and a
        # look-up of each block's place in it (-1: not held).
        self.lut = np.full((self.side, self.side), -1, dtype=np.int32)
        self.data = np.full((len(blocks) + 1, BLOCK, BLOCK), VOID, dtype=np.int16)
        for k, ((br, bc), block) in enumerate(blocks.items()):
            self.lut[br, bc] = k
            self.data[k] = block

    def __getitem__(self, idx):
        rows, cols = (np.asarray(i) for i in idx)
        k = self.lut[rows // BLOCK, cols // BLOCK]
        return self.data[k, rows % BLOCK, cols % BLOCK]      # k -1: the void block


class FixtureTerrain(TerrainSampler):
    """The shared reader over the fixture's blocks: its own ``cell_max``
    and ``swept_max`` run unchanged."""

    def __init__(self, keys, data):
        super().__init__()
        tiles = {}
        for (tlat, tlon, br, bc), block in zip(keys, data):
            tiles.setdefault(tile_name(int(tlat), int(tlon)), {})[(int(br), int(bc))] = block
        self.fixture = {name: BlockTile(b) for name, b in tiles.items()}

    def refresh(self):
        pass

    def _tile(self, name):
        return self.fixture.get(name)


class Case:
    def __init__(self, name, kind, counts, track, runways):
        self.name, self.kind = name, kind
        (self.cautions, self.warnings, self.ended_ring, self.ended_other, self.ticks) = counts
        self.track = track
        self.runways = runways


def load():
    """(terrain, [Case]) from the fixture."""
    d = np.load(FIXTURE)
    data = np.cumsum(d["block_data"], axis=2, dtype=np.int16)
    terrain = FixtureTerrain(d["block_keys"], data)
    cases = []
    for i, (name, kind) in enumerate(zip(d["names"], d["kinds"])):
        track = np.cumsum(d["track%d" % i], axis=0) / SCALE
        rw = d["rwy%d" % i]
        labels = list(d["rwylab%d" % i])
        ends = list(zip(rw[0], rw[1], rw[2], rw[3]))
        runways = Runways(ends)
        runways.labels = labels[:len(ends)]
        cases.append(Case(str(name), str(kind), tuple(int(x) for x in d["counts"][i]), track, runways))
    return terrain, cases


def replay(case, terrain, params=None, noise=None):
    """Fly one case at 4 Hz; the spike's counting (nuisance.py ``replay``):
    an event is an alert with no 5 s gap, its level the highest it reached.
    ``ended`` counts how events end, by their highest level: entering the
    near-runway ring, or the geometry clearing (Safety and Compliance R4,
    C2).  ``chatter`` counts a level regained within 5 s of falling from
    it, whatever made it fall, the ring included (C1).  ``noise``: a tables.Noise, the engine then reading the plugin's
    vertical speed (TALT's slope) and a noisy track."""
    eng = Engine(terrain, case.runways, params or Params())
    events, cur = [], None
    out = dict(ticks=0, unknown=0, caution_s=0.0, warning_s=0.0, chatter=0,
               ended={"caution": {"ring": 0, "geometry": 0}, "warning": {"ring": 0, "geometry": 0}},
               ring_drops=0)
    prev = 0
    drops = []                       # ticks where the level fell
    for k, (t, lat, lon, trk, gs, vs, h) in enumerate(case.track):
        if noise is not None:
            vs, trk = noise.read(t, h, trk, gs)
            if vs is None:
                continue
        r = eng.update(t, lat, lon, trk, gs, vs, h)
        out["ticks"] += 1
        if r.why == UNKNOWN_TERRAIN:
            out["unknown"] += 1
        if r.level == 1:
            out["caution_s"] += 0.25
        elif r.level == 2:
            out["warning_s"] += 0.25
        if r.level < prev:
            drops.append((t, prev))
            if r.level == 0 and cur is not None:
                cur["ended_by"] = "ring" if r.why == NEAR_RUNWAY else "geometry"
                out["ring_drops"] += r.why == NEAR_RUNWAY
        elif r.level > prev:
            # A level regained within 5 s of falling from it is chatter.
            out["chatter"] += sum(1 for td, lv in drops if t - td <= 5.0 and r.level >= lv)
            drops = [(td, lv) for td, lv in drops if t - td <= 5.0 and r.level < lv]
        prev = r.level
        if r.level > 0:
            if cur is not None and t - cur["end"] <= 5.0:
                cur["end"] = t
                cur["max"] = max(cur["max"], r.level)
            else:
                cur = dict(start=t, end=t, max=r.level, phase=r.phase, ended_by=None)
                events.append(cur)
    for e in events:
        if e["ended_by"]:
            out["ended"]["warning" if e["max"] == 2 else "caution"][e["ended_by"]] += 1
    out["events"] = events
    out["cautions"] = sum(1 for e in events if e["max"] == 1)
    out["warnings"] = sum(1 for e in events if e["max"] == 2)
    return out


def noisy(seed, talt_hz=1.0, talt_ft=0.0, track_deg=0.0, track_hz=1.0):
    return Noise(talt_hz=talt_hz, talt_ft=talt_ft, track_hz=track_hz, track_deg=track_deg,
                 seed=seed)


def summary(results):
    """Totals over cases: (cautions, warnings, cases with any alert)."""
    c = sum(r["cautions"] for r in results)
    w = sum(r["warnings"] for r in results)
    n = sum(1 for r in results if r["cautions"] or r["warnings"])
    return c, w, n
