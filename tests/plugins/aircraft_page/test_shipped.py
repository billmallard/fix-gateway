"""The aircraft page in the real gateway, from the shipped config (WEB1, AER-7732).

The gateway runs from a copy of the shipped config, with the page's and
fpl_exchange's ports moved to free ones, and probes them from inside the
process once both have started. Off by default: the connection is refused.
Turned on in preferences.yaml.custom, as a user would: the status page lists
the running plugins, the two pages link to each other, and the page's name is
in no key's writers after every route has been read.
"""

import json
import os
import shutil
import socket
import subprocess
import sys

import yaml

DRIVER = """
import http.client, json, sys, threading
import fixgw.server as server, fixgw.plugin as plugin, fixgw.database as database
from tests.waiting import wait_until
page_port, fpl_port = int(sys.argv[2]), int(sys.argv[3])
sys.argv = ["fixGw.py", "--config-file", sys.argv[1]]
args = server.main_setup()
def get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path)
    r = c.getresponse()
    return r.status, r.read().decode("utf-8")
def probe():
    result = {}
    for name in ("aircraft_page", "fpl_exchange"):
        pl = server.plugins.get(name)
        try:
            wait_until(lambda: pl is None or pl.running, timeout=30)
        except AssertionError as e:
            result["not started"] = str(e)
    try:
        result["status"] = json.loads(get(page_port, "/api/status")[1])
        for path in ("/", "/status", "/keys", "/keys?all=1", "/keys?node=engine%3A1", "/api", "/api/keys?all=1",
                     "/api/packs", "/api/graph"):
            result[path] = get(page_port, path)[0]
        result["page links fpl"] = "http://127.0.0.1:%d/" % fpl_port in get(page_port, "/")[1]
        result["fpl links page"] = "http://127.0.0.1:%d/" % page_port in get(fpl_port, "/")[1]
        for path in ("/recordings", "/log", "/log.txt", "/api/log"):
            result[path] = get(page_port, path)[0]
        result["recordings"] = json.loads(get(page_port, "/api/recordings")[1])
        result["log"] = json.loads(get(page_port, "/api/log")[1])
        if result["recordings"]["files"]:
            f = result["recordings"]["files"][0]
            c = http.client.HTTPConnection("127.0.0.1", page_port, timeout=5)
            c.request("GET", "/recordings/" + f["name"])
            got = c.getresponse().read()
            path = server.plugins["data_recorder"].thread.store.open.path
            with open(path, "rb") as disk:
                result["download is the file so far"] = disk.read().startswith(got)
    except OSError as e:
        result["error"] = type(e).__name__
    result["page writers"] = sorted(k for k, v in database.writers().items()
                                    if any(w.startswith("aircraft_page") for w in v))
    print("PROBE " + json.dumps(result), flush=True)
    plugin.jobQueue.put("QUIT")
threading.Thread(target=probe, daemon=True).start()
server.run(args)
"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def run(tmp_path, custom):
    config = tmp_path / "config"
    shutil.copytree("src/fixgw/config", config)
    ports = {}
    for name in ("aircraft_page", "fpl_exchange"):
        ports[name] = free_port()
        conn = config / "connections" / (name + ".yaml")
        c = yaml.safe_load(conn.read_text())
        c[name]["port"] = ports[name]
        c[name]["host"] = "127.0.0.1"
        if name == "aircraft_page":
            c[name]["pack_status"] = str(tmp_path / "no-pack-status.json")
        conn.write_text(yaml.safe_dump(c))
    (config / "preferences.yaml.custom").write_text(custom)
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([os.path.abspath("src")] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    p = subprocess.run([sys.executable, "-c", DRIVER, str(config / "default.yaml"), str(ports["aircraft_page"]),
                        str(ports["fpl_exchange"])],
                       capture_output=True, text=True, timeout=60, env=env)
    lines = [line for line in p.stdout.splitlines() if line.startswith("PROBE ")]
    assert lines, p.stdout + p.stderr
    return json.loads(lines[-1][len("PROBE "):])


def test_shipped_off_serves_nothing(tmp_path):
    with open("src/fixgw/config/preferences.yaml") as f:
        assert yaml.safe_load(f)["enabled"]["AIRCRAFT_PAGE"] is False
    r = run(tmp_path, "{}\n")
    assert r == {"error": "ConnectionRefusedError", "page writers": []}


def test_turned_on_it_shows_the_gateway_and_writes_nothing(tmp_path):
    r = run(tmp_path, "enabled:\n  AIRCRAFT_PAGE: true\n  FPL_EXCHANGE: true\n  DATA_RECORDER: true\n")
    assert "error" not in r and "not started" not in r, r
    plugins = {p["name"]: p["running"] for p in r["status"]["plugins"]}
    assert plugins["aircraft_page"] is True and plugins["fpl_exchange"] is True
    assert {p["name"]: p["writes_as"] for p in r["status"]["plugins"]}["fpl_exchange"] == "fpl_exchange"
    assert all(r[path] == 200 for path in ("/", "/status", "/keys", "/keys?all=1", "/keys?node=engine%3A1", "/api",
                                           "/api/keys?all=1", "/api/packs", "/api/graph"))
    assert r["page links fpl"] and r["fpl links page"]
    assert r["page writers"] == []
    # WEB2: the recorder's open segment is listed and downloads, and the
    # recent log ring was installed at start-up with the shipped size.
    assert all(r[path] == 200 for path in ("/recordings", "/log", "/log.txt", "/api/log"))
    rec = r["recordings"]
    assert rec["state"] == "on" and rec["directory"] == str(tmp_path / "config" / ".." / "fdr")
    assert rec["count"] == 1 and rec["files"][0]["recording"] and rec["files"][0]["index"] == 0
    assert r["download is the file so far"] is True
    assert r["log"]["state"] == "on" and r["log"]["capacity"] == 2000
