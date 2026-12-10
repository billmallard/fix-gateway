"""Compute's stop removes every callback its run added (BRF34, fix-gateway#451).

Runs the real compute plugin on the shipped compute.yaml against the shipped
database, then shuts it down: no item may still carry a compute callback, and
a write to an input no longer moves an output.
"""

from fixgw import cfg

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"


def _compute_callbacks(db):
    return [
        (key, cb)
        for key in db.listkeys()
        for cb in db.get_raw_item(key).callbacks
        if cb[0] == "compute"
    ]


def test_stop_leaves_no_compute_callback_registered(database):
    import fixgw.plugins.compute

    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = fixgw.plugins.compute.Plugin("compute", cc["compute"], meta)
    pl.start()
    assert _compute_callbacks(database)  # run() registered some

    pl.shutdown()

    assert _compute_callbacks(database) == []


def test_stopped_compute_no_longer_writes_its_output(database):
    import fixgw.plugins.compute

    pl = fixgw.plugins.compute.Plugin(
        "compute",
        {"functions": [{"function": "sum", "inputs": ["FUELQ1", "FUELQ2"],
                        "output": "FUELQT", "require_leader": False}]},
        {},
    )
    pl.start()
    database.write("FUELQ1", 5.0)
    database.write("FUELQ2", 6.0)
    assert database.read("FUELQT")[0] == 11.0

    pl.shutdown()
    database.write("FUELQ1", 1.0)

    assert database.read("FUELQT")[0] == 11.0
