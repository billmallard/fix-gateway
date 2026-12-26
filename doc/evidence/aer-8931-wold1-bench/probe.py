#!/usr/bin/env python3
"""WOLD1 (AER-8931, fix-gateway#592) bench probe, over Net-FIX only (stdlib).

  probe.py scan <label>              every key read twice, 5 s apart
  probe.py handover <label> <KEY>    Net-FIX takes KEY from its live writer:
                                     it writes the value, sets old, and the
                                     live writer's next writes are sampled
  probe.py flagonly <label> <KEY>    Net-FIX sets fail on a KEY it never wrote

A scan line is "flagged" when a key reads old, bad or fail on the second read,
and "live" when its value changed between the reads, so something is writing
it.  A live, flagged key is the case the definition of done rules out, unless
its live writer set the flag itself (the journal's writer lines say who).

The handover probe is the database rule itself, with X-Plane as the second
writer: on dev the old flag Net-FIX set survives X-Plane's bare writes; under
WOLD1 X-Plane's first write clears it.  The flag-only probe is precision 3: a
flag from a writer that never wrote the value holds over the source's writes.
Each probe puts the flag back to 0 at the end.
"""
import json
import socket
import sys
import time

HOST, PORT = "127.0.0.1", 3490
FLAGS = "aobfs"  # the server's flag order (fixgw.netfix.wire)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Fix(object):
    def __init__(self):
        for i in range(45):
            try:
                self.s = socket.create_connection((HOST, PORT), 5)
                break
            except OSError as e:
                print(now(), "netfix", e, "retry")
                time.sleep(2)
        else:
            sys.exit("netfix never answered")
        self.f = self.s.makefile("rwb")

    def ask(self, line):
        self.f.write((line + "\n").encode())
        self.f.flush()
        return self.f.readline().decode(errors="replace").strip()

    def keys(self):
        self.f.write(b"@l\n")
        self.f.flush()
        out, total = [], None
        while total is None or len(out) < total:
            r = self.f.readline().decode().strip()
            n, _, names = r[2:].split(";", 2)
            total = int(n)
            out += [k for k in names.split(",") if k]
        return out

    def read(self, key):
        r = self.ask("@r" + key)
        if "!" in r:
            return None, ""
        parts = r[2:].split(";")
        if len(parts) < 2:  # run 2: a reply with no value field
            return None, ""
        value = parts[1]
        flags = parts[2] if len(parts) > 2 else ""
        return value, "".join(c for c, b in zip(FLAGS, flags) if b == "1")

    def send(self, line):  # a data sentence: the server does not answer it
        self.f.write((line + "\n").encode())
        self.f.flush()
        return "sent"

    def flag(self, key, letter, bit):
        return self.ask("@f{};{};{}".format(key, letter, bit))


def scan(label):
    fx = Fix()
    keys = fx.keys()
    first = {k: fx.read(k) for k in keys}
    time.sleep(5)
    second = {k: fx.read(k) for k in keys}
    flagged, live_flagged = [], []
    for k in keys:
        v1, _ = first[k]
        v2, f2 = second[k]
        if set(f2) & set("obf"):
            live = v1 != v2
            flagged.append({"key": k, "flags": f2, "live": live, "v1": v1, "v2": v2})
            if live:
                live_flagged.append(k)
    live_count = sum(1 for k in keys if first[k][0] != second[k][0])
    rec = {"t": now(), "label": label, "keys": len(keys), "live": live_count,
           "flagged": len(flagged), "live_flagged": live_flagged, "rows": flagged}
    print(json.dumps(rec))
    print("{} scan {}: {} keys, {} live, {} flagged, live and flagged: {}".format(
        rec["t"], label, len(keys), live_count, len(flagged),
        " ".join(live_flagged) or "none"), file=sys.stderr)


def _sample(fx, key, seconds):
    out = []
    end = time.time() + seconds
    while time.time() < end:
        out.append(fx.read(key))
        time.sleep(0.2)
    return out


def handover(label, key):
    fx = Fix()
    v, f = fx.read(key)
    before = {"value": v, "flags": f}
    w = fx.send("{};{};0000".format(key, v))  # Net-FIX writes the value...
    o = fx.flag(key, "o", 1)                 # ...and flags it old
    samples = _sample(fx, key, 4.0)
    put_back = fx.flag(key, "o", 0)
    values = [s[0] for s in samples]
    old = ["o" in s[1] for s in samples]
    rec = {"t": now(), "label": label, "probe": "handover", "key": key,
           "before": before, "write_reply": w, "flag_reply": o,
           "values_seen": len(set(values)), "old_first": old[0], "old_last": old[-1],
           "old_samples": sum(old), "samples": len(old), "put_back": put_back,
           "trace": samples}
    print(json.dumps(rec))
    print("{} handover {} {}: {} distinct values over 4 s, old in {}/{} samples, "
          "first {} last {}".format(rec["t"], label, key, rec["values_seen"], sum(old),
                                    len(old), old[0], old[-1]), file=sys.stderr)


def flagonly(label, key):
    fx = Fix()
    v, f = fx.read(key)
    o = fx.flag(key, "f", 1)
    samples = _sample(fx, key, 4.0)
    put_back = fx.flag(key, "f", 0)
    after = fx.read(key)
    values = [s[0] for s in samples]
    fail = ["f" in s[1] for s in samples]
    rec = {"t": now(), "label": label, "probe": "flagonly", "key": key,
           "before": {"value": v, "flags": f}, "flag_reply": o,
           "values_seen": len(set(values)), "fail_samples": sum(fail),
           "samples": len(fail), "put_back": put_back, "after": after, "trace": samples}
    print(json.dumps(rec))
    print("{} flagonly {} {}: {} distinct values over 4 s, fail in {}/{} samples; "
          "after put-back {}".format(rec["t"], label, key, rec["values_seen"], sum(fail),
                                    len(fail), after), file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) > 4 and sys.argv[-2] == "--port":
        PORT = int(sys.argv[-1])
        sys.argv = sys.argv[:-2]
    cmd = sys.argv[1]
    {"scan": scan, "handover": handover, "flagonly": flagonly}[cmd](*sys.argv[2:])
