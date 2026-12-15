"""Ask a gateway's netfix server the three weather requests and print what
came back (WXNET1 bench evidence).

    python query.py <port> <out.json> <box> <station> [<station> ...]
"""
import json
import socket
import sys


def ask(port, line):
    s = socket.create_connection(("127.0.0.1", port), 15)
    s.sendall((line + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = s.recv(262144)
        if not chunk:
            break
        buf += chunk
    s.close()
    return buf.decode().rstrip("\n")


def body(line, prefix):
    if not line.startswith(prefix):
        return {"raw": line[:200]}
    return json.loads(line[len(prefix):])


def main():
    port, out, box = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    record = {}
    for station in sys.argv[4:]:
        r = body(ask(port, "@xweather;" + station), "@xweather;%s;" % station)
        record["xweather;" + station] = r
        print("@xweather;%s source=%s fisb=%s internet=%s" % (
            station, r.get("source"), r.get("fisb"), r.get("internet")))
        for p in r.get("products", []):
            print("   %-8s %-6s %s  %s" % (p["kind"], p["state"], p["issued"], p["text"][:90].replace("\n", " ")))
        print("   area: %d products" % len(r.get("area", [])))
    r = body(ask(port, "@xstations"), "@xstations;")
    record["xstations"] = {k: v for k, v in r.items() if k != "stations"}
    record["xstations"]["count"] = len(r.get("stations", []))
    record["xstations"]["sample"] = [s for s in r.get("stations", [])
                                     if s["station"] in sys.argv[4:]]
    print("@xstations source=%s stations=%d sample=%s" % (
        r.get("source"), len(r.get("stations", [])), record["xstations"]["sample"]))
    r = body(ask(port, "@xnexrad;" + box), "@xnexrad;%s;" % box)
    blocks = r.get("blocks", [])
    drawn = [b for b in blocks if b["bins"] and set(b["bins"]) - set("01")]
    record["xnexrad"] = {k: v for k, v in r.items() if k != "blocks"}
    record["xnexrad"]["drawn_blocks"] = len(drawn)
    record["xnexrad"]["observed"] = sorted({b["observed"] for b in blocks})
    record["xnexrad"]["products"] = sorted({b["product"] for b in blocks})
    record["xnexrad"]["max_level"] = max((max(b["bins"]) for b in drawn), default=None)
    print("@xnexrad;%s source=%s internet=%s total=%s drawn=%d observed=%s max_level=%s" % (
        box, r.get("source"), r.get("internet"), r.get("total"), len(drawn),
        record["xnexrad"]["observed"], record["xnexrad"]["max_level"]))
    with open(out, "w") as f:
        json.dump(record, f, indent=1)


if __name__ == "__main__":
    main()
