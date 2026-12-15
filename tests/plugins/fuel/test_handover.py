# FUELC3 (AER-8045): the two handover tests of doc/fuel_computer.md section 2,
# with forwarding on.  Two nodes see the same flow and tach (CAN), and the
# leader's state reaches the follower through a stand-in for netfix that
# does what plugins/netfix does: it queues a changed key once, sends the
# value current at send time every 0.2 s, and never sends a flagged value.
import pytest

from fixgw.plugins.fuel.computer import GAP, RELAYED, RESTORED, SET, Computer

RUN = [(2400.0, True)]


class Netfix:
    def __init__(self, leader, follower):
        self.leader, self.follower = leader, follower
        self.queue = []
        self.cut = False
        self.flow = (10.0, False, False, False)
        self.tanks = (40.0, False, False, False, True)

    def publish(self):
        """The leader writes its outputs (its 1 s tick, or after a command)."""
        for key in RELAYED:
            if key not in self.queue:
                self.queue.append(key)

    def send(self, now):
        out = self.leader.outputs(self.flow, self.tanks)
        for key in self.queue:
            value, old, bad, fail = out[key]
            if not self.cut and not (old or bad or fail):
                self.follower.relayed(key, value, now)
        self.queue = []


class Pair:
    def __init__(self):
        self.a = Computer(tol_s=2.0)    # the leader
        self.b = Computer(tol_s=2.0)    # the follower
        self.net = Netfix(self.a, self.b)
        self.t = 0.0
        self.vote = None                 # when the leader's last vote reached b

    def run(self, seconds, gph=10.0, leader_alive=True, flowing=True):
        """Both nodes sample the flow at 10 Hz; the leader ticks at 1 Hz and
        votes every 0.3 s; netfix sends every 0.2 s."""
        for i in range(int(round(seconds * 10))):
            self.t += 0.1
            for c in (self.a, self.b):
                if flowing:
                    c.flow(self.t, gph, True)
                else:
                    c.check_gap(self.t)
                c.tach(self.t, RUN)
            if not leader_alive:
                continue
            step = int(round(self.t * 10))
            if step % 10 == 0:
                self.net.publish()
            if step % 3 == 0:
                self.vote = self.t
            if step % 2 == 0:
                self.net.send(self.t)

    def command(self, line):
        ack, msg, _ = self.a.command(line, capacity=48.0, tachs=[(True, True)])
        assert ack > 0, msg
        self.net.publish()


def test_two_commands_inside_one_forwarding_cycle_then_a_handover():
    p = Pair()
    p.run(600.0)
    # Both inside one 0.2 s cycle: netfix sends only the state after the second.
    p.t += 0.01
    p.command("1 FULL")
    p.t += 0.01
    p.command("2 SET 30")
    p.run(0.2)
    p.run(60.0)
    used_on_leader = p.a.used
    p.run(3.0, leader_alive=False)        # the leader dies; b still integrates
    assert p.b.take_over(p.vote) is None
    assert p.b.load == pytest.approx(30.0, abs=1e-6)
    assert p.b.status == SET
    # FUELUSED carries on from the relayed value with b's own burn since.
    assert p.b.used == pytest.approx(used_on_leader + 10.0 * 3.0 / 3600.0, abs=1e-4)
    rem, bad, fail = p.b.remaining()
    assert rem == pytest.approx(30.0 - p.b.used, abs=1e-6) and not bad and not fail


def test_the_relay_cut_then_a_command_then_a_handover():
    p = Pair()
    p.run(60.0)
    p.command("1 FULL")
    p.run(60.0)
    assert p.b.relay_time() is not None
    p.net.cut = True                      # the state link goes down; the votes do not
    p.run(10.0)
    p.command("2 SET 30")                 # b never hears of it
    p.run(5.0)
    p.run(3.0, leader_alive=False)
    assert p.b.take_over(p.vote) == "RELAY STALE"
    assert p.b.status & RESTORED
    rem, bad, fail = p.b.remaining()
    assert bad and not fail               # FUELREM published bad


def test_a_leader_that_was_restored_hands_over_restored():
    p = Pair()
    p.a.restore({"used": 4.0, "load": 48.0, "status": SET, "run_burn": 0.0,
                 "run_gap": False, "running": True})
    p.run(30.0)
    # The restored FUELREM is bad, so netfix never forwards it: b has
    # FUELUSED and FUELSTAT only, with RESTORED in it.
    p.run(3.0, leader_alive=False)
    assert p.b.take_over(p.vote) == "NO RELAYED FUELREM"
    assert p.b.status & RESTORED


def test_a_restored_flag_relayed_with_a_good_fuelrem_hands_over_restored():
    b = Computer()
    b.relayed("FUELUSED", 2.0, 0.0)
    b.relayed("FUELREM", 40.0, 0.0)
    b.relayed("FUELSTAT", SET | RESTORED, 0.0)
    assert b.take_over(0.5) == "LEADER WAS RESTORED"
    assert b.load == 42.0 and b.status & RESTORED


def test_a_follower_with_no_relay_resumes_restored():
    b = Computer()
    assert b.take_over(None) == "NO RELAYED STATE"
    assert b.status & RESTORED


def test_a_leader_with_no_load_hands_over_no_load():
    p = Pair()
    p.run(30.0)
    p.run(3.0, leader_alive=False)
    assert p.b.take_over(p.vote) is None
    assert p.b.load is None and p.b.remaining()[2]


def test_a_gap_on_the_leader_hands_over_with_gap_and_restored():
    p = Pair()
    p.command("1 FULL")
    p.run(30.0)
    p.run(5.0, flowing=False)             # the flow goes quiet on the bus: GAP
    assert p.a.status & GAP
    p.run(10.0)
    # FUELREM is bad on the leader from the gap on, so netfix stopped
    # forwarding it while FUELSTAT (with GAP) still arrives.  b's copy is
    # then older than the leader's last vote by more than 2 s.
    p.run(3.0, leader_alive=False)
    assert p.b.take_over(p.vote) == "RELAY STALE"
    assert p.b.status == SET | GAP | RESTORED


def test_a_gap_on_the_follower_after_its_copy_sets_gap():
    p = Pair()
    p.command("1 FULL")
    p.run(30.0)
    p.run(3.0, leader_alive=False, flowing=False)     # b's own flow goes quiet too
    p.run(1.0, leader_alive=False)
    # The copy is fresh against the leader's last vote, but b's own burn
    # since then has a hole in it.
    assert p.b.take_over(p.vote) is None
    assert p.b.status == SET | GAP
