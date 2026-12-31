"""Fairness (technical doc, "Test strategy": test_fairness.py). From the reference ledger of everything before it, every
puzzle's reference solution passes, every must-fail design fails, and no requirement-bearing step trips the validity
envelope. Frozen values must still be what `irsense wyrmsight solve` finds with this engine (the regrade guard)."""
import pytest

from irsense.wyrmsight import judge as J
from irsense.wyrmsight import model as M
from irsense.wyrmsight import solve as S
from irsense.wyrmsight.loader import load_campaign

CAMPAIGN = load_campaign()
GRADED = [pid for ch in CAMPAIGN.all_chapters() for pid in ch.puzzles if CAMPAIGN.puzzles[pid].graded]     # side quests too
REQ_PUZZLES = [pid for pid in GRADED if CAMPAIGN.puzzles[pid].requirement]


def _prediction(p: M.Puzzle):
    return None if p.predict.kind == "none" else p.predict.choices[0] if p.predict.choices else 0.0


def _frozen(p: M.Puzzle) -> bool:
    return not p.placeholders()


@pytest.fixture(scope="module")
def ledgers():
    cache = {}

    def get(pid):
        if pid not in cache:
            cache[pid] = S.reference_ledger(CAMPAIGN, pid)
        return cache[pid]
    return get


@pytest.mark.parametrize("pid", REQ_PUZZLES)
def test_reference_passes_and_must_fail_fails(pid, ledgers):
    p = CAMPAIGN.puzzles[pid]
    if not _frozen(p):
        pytest.skip(f"{pid} not frozen yet: {p.placeholders()}")
    led = ledgers(pid)
    ref = p.test.reference_solution or {}
    v = J.judge(CAMPAIGN, led, pid, candidate=ref, prediction=_prediction(p))
    assert v["passed"], (pid, v["requirements"], v["validity_gate"])
    assert v["validity_gate"] == [], v["validity_gate"]
    for bad in p.test.must_fail:
        w = J.judge(CAMPAIGN, led, pid, candidate=bad, prediction=_prediction(p))
        assert not w["passed"], (pid, bad, w["requirements"])


@pytest.mark.parametrize("pid", [x for x in REQ_PUZZLES if CAMPAIGN.puzzles[x].solve])
def test_frozen_values_match_a_fresh_solve(pid):
    p = CAMPAIGN.puzzles[pid]
    if not _frozen(p):
        pytest.skip(f"{pid} not frozen yet")
    sol = S.solve(CAMPAIGN, pid)
    assert sol["requirement"] == p.requirement[0].value
    assert sol["reference_solution"] == (p.test.reference_solution if p.test.reference_solution is not None else None)
    assert sol["must_fail"] == list(p.test.must_fail)


def test_every_requirement_puzzle_declares_how_it_is_solved():
    for pid in REQ_PUZZLES:
        assert CAMPAIGN.puzzles[pid].solve is not None, pid


# ----------------------------------------------------------------------------- the tool itself
def test_sig_round():
    assert S.sig_round(26.84, 3) == 26.8 and S.sig_round(31.38, 3, "down") == 31.3
    assert S.sig_round(31.38, 2, "down") == 31.0 and S.sig_round(0.012349, 3) == 0.0123
    assert S.sig_round(22.70, 3) == 22.7 and S.sig_round(19.99, 3, "up") == 20.0


def test_freeze_writes_only_the_placeholders(tmp_path):
    import shutil
    from irsense.wyrmsight.loader import DATA_DIR
    d = tmp_path / "data"
    shutil.copytree(DATA_DIR, d)
    camp = load_campaign(d)
    p = camp.puzzles["ch2-p3-climb"]
    rel = p.source.rsplit(":", 1)[0]
    before = (d / rel).read_text()
    sol = dict(puzzle=p.id, requirement=12.3, reference_solution={"geometry.sensor_altitude_m": 7000.0},
               must_fail=[{"geometry.sensor_altitude_m": 6000.0}], model_version="test-1")
    S.freeze(camp, p.id, d, sol)
    after = (d / rel).read_text()
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines()) and 1 <= len(changed) <= 4, changed
    q = load_campaign(d).puzzles["ch2-p3-climb"]
    assert q.requirement[0].value == 12.3 and q.solve["frozen_with"] == "test-1"
    assert q.test.reference_solution == {"geometry.sensor_altitude_m": 7000.0}
    assert q.test.must_fail == ({"geometry.sensor_altitude_m": 6000.0},)
    # comments survive
    assert before.count("#") == after.count("#")


def test_split_refuses_a_tie(monkeypatch):
    p = CAMPAIGN.puzzles["ch2-p1-thirsty"]
    rows = iter([dict(candidate={"band": "MWIR"}, steps={}, worst=20.0, notices=[]),
                 dict(candidate={"band": "LWIR"}, steps={}, worst=19.5, notices=[])])
    monkeypatch.setattr(S, "evaluate", lambda *a, **k: next(rows))
    monkeypatch.setattr(S, "reference_ledger", lambda *a, **k: None)
    with pytest.raises(S.SolveError, match="no real decision"):
        S.solve(CAMPAIGN, p.id)


ANS_PUZZLES = [pid for pid in GRADED if CAMPAIGN.puzzles[pid].answer]


@pytest.mark.parametrize("pid", ANS_PUZZLES)
def test_reference_answers_exist_and_pass(pid, ledgers):
    """Every slate answer has an engine value from the reference ledger (e.g. 2.2's fog and clear reaches both fall
    inside the sweep), and stating it passes."""
    p = CAMPAIGN.puzzles[pid]
    led = ledgers(pid)
    v = J.judge(CAMPAIGN, led, pid, answers={}, prediction=_prediction(p), hints_used=len(p.hints), show_working=True)
    ref = {a["id"]: a["reference"] for a in v["answers"]}
    assert all(r is not None for r in ref.values()), ref
    given = {k: ([r[-1] - 0.5, r[-1] + 0.5] if isinstance(r, list) else r) for k, r in ref.items()}
    w = J.judge(CAMPAIGN, led, pid, answers=given, prediction=_prediction(p))
    assert w["passed"], w["answers"]
