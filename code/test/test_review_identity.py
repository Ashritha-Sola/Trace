"""Regression tests: hypothesis identity (duplicates, positional ids, recurrence) and review persistence/integrity."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.schemas import ConfidenceBreakdown, Insight, ReviewActionRequest

from test_hypothesis_history import CID, _engine  # shared fixture data (tests/ is on sys.path under pytest)

_REVIEW_FIELDS = {"review_status", "review_notes", "review_basis", "reviewed_insight_id", "review_retrospective"}


def _ins(day: int, cid: str, evidence: list[str]) -> Insight:
    return Insight(
        id=f"INS-D{day}-{cid}", status="ambiguous", risk=f"risk {cid}", day=day, cluster_id=cid, confidence=0.5,
        confidence_breakdown=ConfidenceBreakdown(), evidence=evidence, evidence_count=len(evidence),
    )


def _synthetic(tmp_path: Path, days: dict[int, list[Insight]]):
    eng = _engine(tmp_path)
    eng.daily_insights = {}
    for d in sorted(days):
        eng._assign_identity(d, days[d])
        eng.daily_insights[d] = days[d]
    eng.current_day = max(days)
    return eng


def _review(eng, insight_id: str, decision: str = "escalated"):
    return eng.record_review_action(insight_id, ReviewActionRequest(decision=decision, reviewer="ra", rationale="t"))


def test_duplicate_cluster_ids_get_distinct_identities_and_reviews_do_not_cross(tmp_path: Path) -> None:
    eng = _synthetic(tmp_path, {
        1: [_ins(1, "CLU-X", ["A", "B"]), _ins(1, "CLU-X", ["C", "D"])],   # two components, same anchor
        2: [_ins(2, "CLU-X", ["D", "F"]), _ins(2, "CLU-X", ["B", "E"])],   # order swapped on the next day
    })
    d1, d2 = eng.daily_insights[1], eng.daily_insights[2]
    assert [i.id for i in d1] == ["INS-D1-CLU-X", "INS-D1-CLU-X~2"]
    assert all(i.cluster_id == "CLU-X" for i in d1 + d2)  # cluster_id generation untouched
    assert d1[0].hypothesis_id != d1[1].hypothesis_id
    # Lineage follows evidence, not list position or the shared cluster_id
    assert d2[0].hypothesis_id == d1[1].hypothesis_id and d2[1].hypothesis_id == d1[0].hypothesis_id

    assert _review(eng, "INS-D1-CLU-X~2").review_basis == "direct"
    assert (d1[0].review_status, d1[1].review_status) == ("pending", "escalated")
    assert (d2[0].review_status, d2[0].review_basis, d2[0].reviewed_insight_id) == ("escalated", "carried_forward", "INS-D1-CLU-X~2")
    assert d2[1].review_status == "pending" and d2[1].review_basis is None


def test_positional_ids_recurrence_and_evidence_breaks_start_new_hypotheses(tmp_path: Path) -> None:
    eng = _synthetic(tmp_path, {
        1: [_ins(1, "NOVEL-1", ["A", "B", "C", "D"]), _ins(1, "CLU-Y", ["P", "Q"])],
        2: [_ins(2, "NOVEL-1", ["D", "X", "Y", "Z"]), _ins(2, "CLU-Y", ["R"])],  # minority overlap / no overlap
        3: [_ins(3, "NOVEL-1", ["X", "Y", "Z"])],                                  # majority overlap -> same
        5: [_ins(5, "NOVEL-1", ["X", "Y", "Z"])],                                  # same evidence after a gap
    })
    n = {d: eng.daily_insights[d][0] for d in (1, 2, 3, 5)}
    assert n[1].hypothesis_id != n[2].hypothesis_id          # matching positional id alone never links
    assert n[2].hypothesis_id == n[3].hypothesis_id
    assert n[5].hypothesis_id not in {n[3].hypothesis_id}    # recurrence is a new investigation
    assert eng.daily_insights[1][1].hypothesis_id != eng.daily_insights[2][1].hypothesis_id  # anchored, evidence break

    _review(eng, n[1].id, "dismissed")
    _review(eng, n[2].id, "monitoring")
    assert (n[2].review_status, n[2].review_basis) == ("monitoring", "direct")
    assert (n[3].review_status, n[3].review_basis) == ("monitoring", "carried_forward")
    assert n[5].review_status == "pending"                     # a dismissed/monitored past episode does not silence a recurrence


def test_review_traceability_no_future_leak_and_scores_unchanged(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    lineage = {d: next(i for i in ins if i.cluster_id == CID) for d, ins in eng.daily_insights.items() if any(i.cluster_id == CID for i in ins)}
    rd = 4
    assert rd in lineage and rd - 1 in lineage
    target = lineage[rd]
    before = {d: [i.model_dump(exclude=_REVIEW_FIELDS) for i in ins] for d, ins in eng.daily_insights.items()}
    thresholds = eng.threshold_cfg.model_dump() if hasattr(eng.threshold_cfg, "model_dump") else dict(vars(eng.threshold_cfg))

    _review(eng, target.id, "escalated")

    # Review is metadata only: no score, status, evidence or threshold changes anywhere
    after = {d: [i.model_dump(exclude=_REVIEW_FIELDS) for i in ins] for d, ins in eng.daily_insights.items()}
    assert after == before
    assert (eng.threshold_cfg.model_dump() if hasattr(eng.threshold_cfg, "model_dump") else dict(vars(eng.threshold_cfg))) == thresholds

    # Forward only: earlier assessments untouched, later same-hypothesis assessments carry it, others don't
    assert all(i.review_status == "pending" for d in range(1, rd) for i in eng.daily_insights.get(d, []))
    for d, ins in lineage.items():
        if d > rd and ins.hypothesis_id == target.hypothesis_id:
            assert (ins.review_basis, ins.reviewed_insight_id) == ("carried_forward", target.id)
    others = [i for d, ins in eng.daily_insights.items() for i in ins if i.hypothesis_id != target.hypothesis_id]
    assert all(i.review_status == "pending" for i in others)

    # Traceable to the exact assessment and evidence seen
    entry = eng.get_review_journal()[0]
    assert (entry["insight_id"], entry["hypothesis_id"], entry["assessment_day"]) == (target.id, target.hypothesis_id, rd)
    assert entry["evidence_at_review"] == target.evidence and entry["clock_day"] == eng.current_day
    assert entry["confidence_at_review"] == target.confidence and entry["status_at_review"] == target.status

    # Historical views: no future decisions
    assert eng.get_review_journal(day=rd - 1) == []
    assert all(p["review_status"] == "pending" for p in eng.get_hypothesis_history(CID, day=rd - 1)["points"])

    # Persists across a full re-replay (deterministic identity), and is not applied if the evidence changed
    state = {i.id: (i.review_status, i.review_basis) for ins in eng.daily_insights.values() for i in ins}
    eng.reset_clock()
    eng.run_all(log_audit=False)
    assert {i.id: (i.review_status, i.review_basis) for ins in eng.daily_insights.values() for i in ins} == state
    eng.reviews[target.id]["evidence_fingerprint"] = "tampered"
    eng._apply_reviews()
    assert all(i.review_status == "pending" for ins in eng.daily_insights.values() for i in ins)


def test_retrospective_review_is_not_known_before_it_was_made(tmp_path: Path) -> None:
    """A Day-4 review made with the clock at the final day must not appear in the Day-4 (as-of) view."""
    from backend.app import main

    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    clock, rd = eng.current_day, 4
    assert clock > rd
    target = next(i for i in eng.daily_insights[rd] if i.cluster_id == CID)
    _review(eng, target.id, "escalated")

    note = eng.reviews[target.id]["notes"][-1]
    assert (note["assessment_day"], note["clock_day"], note["retrospective"]) == (rd, clock, True)

    def view(as_of):
        return next(v for v in eng.dump_insights(eng.daily_insights[rd], as_of=as_of) if v["id"] == target.id)

    assert view(rd)["review_status"] == "pending" and view(rd)["review_as_of"] == rd            # as known on Day 4
    assert view(clock - 1)["review_status"] == "pending"
    cur = view(clock)                                                                            # labelled retrospective
    assert (cur["review_status"], cur["review_basis"], cur["review_retrospective"]) == ("escalated", "direct", True)
    assert view(clock + 50)["review_as_of"] == clock                                             # never beyond the clock

    p4 = lambda h: next(p for p in h["points"] if p["day"] == rd)  # noqa: E731
    assert p4(eng.get_hypothesis_history(CID, day=rd))["review_status"] == "pending"
    assert p4(eng.get_hypothesis_history(CID))["review_retrospective"] is True

    original = main.engine
    main.engine = eng
    try:
        c = TestClient(main.app)
        day4 = lambda **kw: next(i for i in c.get(f"/api/day/{rd}", params=kw).json()["insights"] if i["id"] == target.id)  # noqa: E731
        assert day4()["review_status"] == "pending"
        assert day4(review_as_of=clock)["review_retrospective"] is True
        assert c.get(f"/api/insights/{target.id}").json()["review_status"] == "pending"
        assert c.get("/api/insights", params={"day": rd}).json()["insights"][0]["review_status"] == "pending"
        assert c.get("/api/reviews", params={"day": clock - 1}).json()["reviews"] == []
        assert c.get("/api/reviews", params={"day": clock}).json()["reviews"][0]["assessment_day"] == rd
    finally:
        main.engine = original

    # Contemporaneous review (clock == assessment day) is visible in that day's view and not retrospective
    (tmp_path / "b").mkdir()
    eng2 = _engine(tmp_path / "b")
    eng2.seek_day(rd, log_audit=False)
    t2 = next(i for i in eng2.daily_insights[rd] if i.cluster_id == CID)
    _review(eng2, t2.id, "monitoring")
    v2 = next(v for v in eng2.dump_insights(eng2.daily_insights[rd], as_of=rd) if v["id"] == t2.id)
    assert (v2["review_status"], v2["review_retrospective"]) == ("monitoring", False)


def test_api_unambiguous_retrieval_and_review_endpoints(tmp_path: Path) -> None:
    from backend.app import main

    eng = _synthetic(tmp_path, {
        1: [_ins(1, "CLU-X", ["A", "B"]), _ins(1, "CLU-X", ["C", "D"])],
        2: [_ins(2, "CLU-X", ["C", "E"])],
    })
    original = main.engine
    main.engine = eng
    try:
        client = TestClient(main.app)
        a = client.get("/api/insights/INS-D1-CLU-X").json()
        b = client.get("/api/insights/INS-D1-CLU-X~2").json()
        assert (a["evidence"], b["evidence"]) == (["A", "B"], ["C", "D"])

        # Unknown insight: 404 and nothing persisted
        r = client.post("/api/insights/INS-D9-NOPE/review", json={"decision": "escalated"})
        assert r.status_code == 404 and client.get("/api/reviews").json()["reviews"] == [] and eng.reviews == {}

        r = client.post("/api/insights/INS-D1-CLU-X~2/review", json={"decision": "escalated", "reviewer": "ra"})
        assert r.status_code == 200 and r.json()["insight"]["review_basis"] == "direct"
        assert client.get("/api/insights/INS-D1-CLU-X").json()["review_status"] == "pending"
        assert client.get("/api/insights/INS-D2-CLU-X").json()["review_basis"] == "carried_forward"
        # Journal as-of filter uses the day the review was made (clock 2), not the assessed day (1)
        assert len(client.get("/api/reviews", params={"day": 2}).json()["reviews"]) == 1
        assert client.get("/api/reviews", params={"day": 1}).json()["reviews"] == []

        hyp = b["hypothesis_id"]
        h = client.get(f"/api/hypotheses/{hyp}/history").json()
        assert h["identity_basis"] == "hypothesis_lineage" and h["cluster_id"] == "CLU-X"
        assert [p["insight_id"] for p in h["points"]] == ["INS-D1-CLU-X~2", "INS-D2-CLU-X"]
        assert client.get("/api/hypotheses/HYP-D9-NOPE/history").status_code == 404
    finally:
        main.engine = original
