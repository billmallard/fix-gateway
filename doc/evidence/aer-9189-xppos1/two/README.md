# XPPOS1: one RPOS stream per X-Plane (2026-12-28)

Two probes run on the Beelink during the paused hold of two short
external-controller sessions (`sessions.txt`), X-Plane 12 at 10.110.10.167.
Each opens two UDP sockets, A and B, and counts RPOS replies a second.

`rpos_two.py` (`result.txt`), both re-requesting every 5 s as fixgw does:

| phase | A | B |
|---|---|---|
| A alone, 10 s | 17.5 /s | 0 |
| A and B both requesting, 15 s | 0 | 17.5 /s |
| B after A sent rate 0, 10 s | 0 | 17.8 /s |

`rpos_cancel.py` (`result_cancel.txt`), with no re-requests:

| phase | A | B |
|---|---|---|
| B requested, 8 s | 0 | 17.8 /s |
| A, which never requested, sends rate 0; 8 s | 0 | 0 |
| A requests, 3 s | 17.7 /s | 0 |
| A sends rate 0, 8 s | 0 | 0 |

So X-Plane keeps one RPOS stream. The latest request takes it from whoever
had it, and a rate-0 request from anyone stops it. Two gateways with
`rpos_hz` set on one X-Plane would take position from each other at each
re-request, and one stopping would cut the other off. The shipped
`connections/xplane.yaml` therefore leaves `rpos_hz` at 0, and the plugin
warns when RPOS falls silent while X-Plane still sends its other data.

Regenerate: copy a probe to the Beelink and run it with `python3` while a
session is holding or flying (no gateway needed).
