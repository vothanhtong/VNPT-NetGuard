from app.services.evaluator import ProbeResult, evaluate

OK = ProbeResult(ok=True, latency_ms=10)
SLOW = ProbeResult(ok=True, latency_ms=500)
FAIL = ProbeResult(ok=False, error="timeout")


def run(seq, status="unknown", fails=0, threshold=3, warn=200):
    events = []
    for r in seq:
        t = evaluate(status, fails, r, threshold, warn)
        status, fails = t.status, t.consecutive_failures
        events.append((t.status, t.open, t.resolve))
    return events


def test_first_ok_goes_up_without_events():
    assert run([OK]) == [("up", [], [])]


def test_down_only_after_threshold_and_only_once():
    ev = run([OK, FAIL, FAIL, FAIL, FAIL])
    assert [e[0] for e in ev] == ["up", "up", "up", "down", "down"]
    assert ev[3][1] == ["down"]          # mở đúng 1 lần
    assert ev[4][1] == []                # không lặp cảnh báo


def test_flapping_below_threshold_is_silent():
    ev = run([OK, FAIL, FAIL, OK, FAIL, FAIL, OK])
    assert all(not e[1] and not e[2] for e in ev)


def test_recovery_resolves_down():
    ev = run([FAIL, FAIL, FAIL, OK])
    assert ev[2] == ("down", ["down"], [])
    assert ev[3] == ("up", [], ["down"])


def test_latency_warning_open_and_resolve():
    ev = run([OK, SLOW, SLOW, OK])
    assert ev[1] == ("degraded", ["latency"], [])
    assert ev[2] == ("degraded", [], [])
    assert ev[3] == ("up", [], ["latency"])


def test_down_while_degraded_swaps_incident_kind():
    ev = run([SLOW, FAIL, FAIL, FAIL, SLOW])
    assert ev[3] == ("down", ["down"], ["latency"])
    assert ev[4] == ("degraded", ["latency"], ["down"])


def test_no_latency_threshold_never_degraded():
    assert run([SLOW], warn=None) == [("up", [], [])]
