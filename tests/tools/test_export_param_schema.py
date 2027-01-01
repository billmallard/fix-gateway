"""The configurator's aircraft-parameters schema (export_param_schema)."""

from fixgw.tools import export_param_schema as eps

DEFAULT_INI = "src/fixgw/config/init_data/default.ini"


def _ias():
    speeds = next(g for g in eps.build_schema()["groups"] if g["id"] == "speeds")
    return next(k for k in speeds["keys"] if k["key"] == "IAS")


def test_on_ground_ias_setting_reaches_the_configurator():
    ias = _ias()
    assert "Vgnd" in ias["aux"]
    meta = ias["aux_meta"]["Vgnd"]
    assert meta["min"] < meta["default"] < meta["max"]
    assert "below" in meta["help"]


def test_on_ground_ias_default_matches_the_shipped_ini():
    with open(DEFAULT_INI) as f:
        line = next(l for l in f if l.startswith("IAS.Vgnd"))
    assert float(line.split("=")[1]) == _ias()["aux_meta"]["Vgnd"]["default"]


def _tach():
    engine = next(g for g in eps.build_schema()["groups"] if g["id"] == "engine")
    return next(k for k in engine["keys"] if k["key"] == "TACHe")


def test_retired_warmup_setting_is_labelled_retired():
    """TACH1.warmup is no longer read (AER-8763). It stays in the schema
    until the configurator drops its field, and says it is retired."""
    meta = _tach()["aux_meta"]["warmup"]
    assert meta["label"].startswith("Retired")
    assert "No longer read" in meta["help"]


def test_only_the_retired_warmup_carries_the_retired_flag():
    """A consumer skips an aux by the flag, not by its name or label (the
    configurator, AER-8800)."""
    flagged = {(k["key"], a)
               for g in eps.build_schema()["groups"] for k in g["keys"]
               for a, m in k["aux_meta"].items() if m.get("retired")}
    assert flagged == {("TACHe", "warmup")}
    assert _tach()["aux_meta"]["warmup"]["retired"] is True


def test_no_shipped_file_sets_or_reads_the_retired_warmup():
    from fixgw import cfg

    with open(DEFAULT_INI) as f:
        assert not any(l.startswith("TACH1.warmup") for l in f)
    with open("src/fixgw/config/connections/annunciate.yaml") as f:
        items = cfg.from_yaml(f.read())["annunciate"]["items"]
    assert not any("seconds" in i["warmup"] for i in items if "warmup" in i)


def test_keys_without_settings_carry_empty_aux_meta():
    for g in eps.build_schema()["groups"]:
        for k in g["keys"]:
            if k["key"] not in ("IAS", "TACHe"):
                assert k["aux_meta"] == {}, k["key"]
