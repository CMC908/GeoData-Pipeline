from types import SimpleNamespace

import pytest

from geodata_pipeline.database.spatial_queries import UnsafeQueryError, check_select_only
from geodata_pipeline.pipelines.orchestrator import Orchestrator, Step, StepSkipped


def make(tmp_path, steps, retries=2):
    return Orchestrator(steps, tmp_path / "cp.json", max_retries=retries, backoff_s=0, sleep=lambda _s: None)


def test_steps_run_in_order_and_record_metrics(tmp_path):
    seen = []
    steps = [Step(2, "b", lambda c: seen.append("b") or 5), Step(1, "a", lambda c: seen.append("a") or 3)]
    r = make(tmp_path, steps).run(SimpleNamespace(run_id=None), "t", "r")
    assert seen == ["a", "b"] and r.status == "succeeded"
    assert [s.records for s in r.steps] == [3, 5] and r.steps[0].duration_s is not None


def test_retry_then_success(tmp_path):
    calls = {"n": 0}

    def flaky(_c):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("transient")
        return 1

    r = make(tmp_path, [Step(1, "flaky", flaky)]).run(SimpleNamespace(), "t", "r")
    assert r.status == "succeeded" and r.steps[0].attempts == 3


def test_failure_stops_run_and_resume_skips_completed(tmp_path):
    state = {"fail": True, "a_runs": 0}

    def a(_c):
        state["a_runs"] += 1
        return 1

    def b(_c):
        if state["fail"]:
            raise RuntimeError("boom")
        return 2

    steps = [Step(1, "a", a), Step(2, "b", b), Step(3, "c", lambda _c: 3)]
    o = make(tmp_path, steps, retries=0)
    r1 = o.run(SimpleNamespace(), "t", "r")
    assert r1.status == "failed" and [s.status for s in r1.steps] == ["succeeded", "failed", "skipped"]
    state["fail"] = False
    r2 = o.run(SimpleNamespace(), "t", "r", resume=True)
    assert r2.run_id == r1.run_id and r2.status == "succeeded" and state["a_runs"] == 1


def test_step_skipped_signal(tmp_path):
    def s(_c):
        raise StepSkipped("not applicable")

    r = make(tmp_path, [Step(1, "a", lambda _c: 1), Step(2, "s", s)]).run(SimpleNamespace(), "t", "r")
    assert r.status == "partial" and r.steps[1].status == "skipped"


@pytest.mark.parametrize("sql", ["SELECT 1", "with x as (select 1) select * from x", "select 1; -- c"])
def test_readonly_sql_allowed(sql):
    check_select_only(sql)


@pytest.mark.parametrize("sql", ["DELETE FROM t", "select 1; drop table t", "update t set a=1",
                                 "select pg_sleep(10)", "COPY t TO '/tmp/x'", "select * from t /* */ ; insert"])
def test_readonly_sql_rejected(sql):
    with pytest.raises(UnsafeQueryError):
        check_select_only(sql)
