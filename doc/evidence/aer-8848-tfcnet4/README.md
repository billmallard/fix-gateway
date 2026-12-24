# AER-8848 (TFCNET4) evidence: traffic under the source select

Design: [doc/traffic_source.md](../../traffic_source.md).

| File | What it is |
|---|---|
| `mutants.py` | Eight planted faults and the behaviour test that catches each. Run it from the repository root with the test environment set. Every line should read KILLED |
| `run_capture.sh` | The Beelink capture, run under the bench lock: STRATUX and TFCNET on, a stand-in receiver for 60 s, then silence (the drop), then the receiver again. A frame and a block dump at each step. The config is put back at the end |
| `receiver.py` | The stand-in ADS-B receiver: GDL90 Heartbeat plus three self-assigned targets (RCVR1-3) to UDP 4000, framed by fix-gateway's own encoder |
| `standin.py` | Parked ownship through position slot 1, over netfix |
| `dump_block.py` | TFCSEL, TFCUSED, TFCSRC, the counters, and each occupied TFC target slot |

## Planted faults (sandbox, at the PR head)

```
KILLED     the empty-first write skipped  test_a_change_of_slot_empties_every_target_before_it_copies
KILLED     the receiver not preferred  test_it_returns_to_the_receiver_once_it_has_stayed_live
KILLED     liveness not checked  test_internet_alone_is_drawn
KILLED     no settle on the return  test_it_returns_to_the_receiver_once_it_has_stayed_live
KILLED     TFCSRC not copied  test_a_live_receiver_is_drawn_and_labelled
KILLED     TGT copied before its fields  test_a_change_of_slot_empties_every_target_before_it_copies
KILLED     the writer does not empty its slot at start  test_the_writer_empties_its_slot_at_start
KILLED     the writer writes the TFC block, not its slot  test_a_live_receiver_is_drawn_and_labelled
```

## Bench capture

Run on the Beelink after the merge, on `dev`, with
`flock -w 900 /tmp/pyefis-bench.lock sh ~/bench-scratch/aer8848/run_capture.sh`.
The frames and dumps are added to this directory then.
