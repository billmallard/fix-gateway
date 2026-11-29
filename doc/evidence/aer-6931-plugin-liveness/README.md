# AER-6931 (BUS1): a dead plugin on a real gateway

`e2e.sh` starts a real gateway from a fix-gateway tree. The gateway runs netfix
on a free local port, `dynon` on a serial port that does not exist, and a
connection `broken` whose module does not exist. After 4 s the script asks
netfix for `@xstatus` and prints each `Connection:` entry, then the log lines
that name a plugin or carry a traceback.

```sh
P=$(python3 -c "import socket;s=socket.socket();s.bind(('127.0.0.1',0));print(s.getsockname()[1])")
./e2e.sh <dev worktree> <dir with pyserial, pynmea2, ...> $P > e2e-dev.txt
./e2e.sh <branch worktree> <same> $P > e2e-branch.txt
```

- `e2e-dev.txt` comes from `dev` at fe39ba6. `dynon` shows `Running: true` after its
  thread died, its traceback reaches stderr unnamed, and `broken` is missing.
- `e2e-branch.txt` comes from this branch. `dynon` shows `Running: false`, the log line
  names it, and `broken` appears with its error.

The gateway reads a copy of the shipped config in a temp dir, and nothing outside it is touched.
