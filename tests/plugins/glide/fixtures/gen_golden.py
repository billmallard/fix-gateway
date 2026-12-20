# Regenerate golden.json from pyEfis (GLIDE3): in a pyEfis checkout of dev,
#   PYTHONPATH=$PWD/src python3 <this file> <this directory> > golden.json
# then put the `_about` key back at the top. It records, for each fixture
# pack, every airport WaypointIndex.nearest() lists, as the glide plugin must.
import json, os, sqlite3, sys, tempfile
from pathlib import Path
import pyefis
from pyefis.flightplan.waypoints import WaypointIndex
fx = Path(sys.argv[1])
out = {}
for name in ("airports_nasr.sql", "airports_legacy.sql"):
    with tempfile.TemporaryDirectory() as d:
        db = os.path.join(d, "airports.sqlite")
        con = sqlite3.connect(db); con.executescript((fx / name).read_text()); con.commit(); con.close()
        idx = WaypointIndex(airports_db_path=db, user_file=os.path.join(d, "user.json"))
        rows = idx.nearest(0.0, 0.0, radius_nm=20000.0, limit=10000,
                           types=frozenset({"airport"}), exclude_site_types={"H"})
        out[name] = sorted(({"ident": wp.id, "lat": wp.lat, "lon": wp.lon,
                             "elev_ft": wp.elev_ft, "runway_ft": rwy}
                            for wp, dist, brg, rwy in rows), key=lambda r: (r["ident"], r["lat"]))
print("pyefis from", pyefis.__file__, file=sys.stderr)
print(json.dumps(out, indent=1))
