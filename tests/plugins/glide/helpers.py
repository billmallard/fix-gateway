# GLIDE3 (AER-8478): packs for the glide plugin's tests, built in a tmp dir.
import json
import sqlite3
from pathlib import Path

import numpy as np

FIXTURES = Path(__file__).parent / "fixtures"


def airport_pack(path, sql_name="airports_nasr.sql", sql=None):
    """An airports.sqlite at `path`, from a fixture file or from `sql`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(sql if sql is not None else (FIXTURES / sql_name).read_text())
    con.commit()
    con.close()
    return path


def tile(root, name, heights_m, nested=True):
    """A GLO-30-shaped tile: a square of big-endian int16 metres, row 0 at
    the north edge, both edges included.  `heights_m` is a 2-D array, or a
    number for a flat tile of 11 x 11 posts."""
    a = np.asarray(heights_m)
    if a.ndim == 0:
        a = np.full((11, 11), int(a))
    d = Path(root) / name[:3] if nested else Path(root)
    d.mkdir(parents=True, exist_ok=True)
    p = d / (name + ".hgt")
    a.astype(">i2").tofile(p)
    return p


def ocean_record(root, regions):
    """GLIDE-OCEAN's .region_ocean.json: region -> tile paths."""
    Path(root).mkdir(parents=True, exist_ok=True)
    (Path(root) / ".region_ocean.json").write_text(json.dumps(regions))
