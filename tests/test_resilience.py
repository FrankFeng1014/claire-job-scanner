"""2026-12-20：Workday 限流、seen.json 过大、长期读不到不提醒、职位页没读到不重试。"""
import json

import pytest

from scanner import adapters, details, discover, main


class R:
    def __init__(self, code=200, data=None, headers=None):
        self.status_code, self._d, self.headers = code, data or {}, headers or {}

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}", response=self)


class Board:
    """假的 Workday 招聘板：前 limit_first 次请求返回 429。"""
    def __init__(self, n, limit_first=0):
        self.posts = [{"title": f"Analyst {i}", "externalPath": f"/job/T/{i}", "locationsText": "Toronto"} for i in range(n)]
        self.left, self.calls = limit_first, 0

    def post(self, url, json=None, **k):
        self.calls += 1
        if self.left:
            self.left -= 1
            return R(429)
        o = json["offset"]
        return R(200, {"jobPostings": self.posts[o:o + 20], "total": len(self.posts) if o == 0 else 0})


def test_429_is_retried_and_board_still_complete():
    b = Board(45, limit_first=2)
    r = adapters.workday(b, "t/wd3/S")
    assert r.complete and len(r) == 45 and adapters.gate_for(".wd3.").limited == 2


def test_429_forever_fails_without_endless_loop():
    b = Board(45, limit_first=999)
    with pytest.raises(Exception, match="429"):
        adapters.workday(b, "t/wd3/S")
    assert b.calls == adapters.WORKDAY_TRIES


def test_incremental_stops_after_two_known_pages_and_is_partial():
    b = Board(400)
    known = {f"/job/T/{i}" for i in range(3, 400)}        # 最新 3 个没见过
    r = adapters.workday(b, "t/wd3/S", known=known)
    assert b.calls == 3 and not r.complete and r.note.startswith(adapters.INCREMENTAL)
    assert {"/job/T/0", "/job/T/1", "/job/T/2"} <= {j["job_id"] for j in r}


REAL_GATE = adapters.WorkdayGate


def test_gate_slows_down_then_budget_runs_out():
    g = REAL_GATE(interval=1, slow=30, budget=10)
    g.wait()
    g.hit_limit()
    with pytest.raises(adapters.WorkdayBudgetError):
        g.wait()
    g2 = REAL_GATE(interval=1, slow=1, budget=1000)
    g2.hit_limit("120")
    assert g2.next_at - adapters.time.monotonic() > 100     # 听从网站给的 Retry-After
    g2.ok()
    assert g2.interval == 1


def test_limit_on_one_server_does_not_affect_others():
    with pytest.raises(Exception, match="429"):
        adapters.workday(Board(5, limit_first=999), "td/wd3/S")
    assert adapters.workday(Board(5), "bdc/wd10/S").complete
    assert adapters.gate_for(".wd10.").limited == 0 and adapters.gate_for(".wd3.").limited == adapters.WORKDAY_TRIES
    assert adapters.workday_host("td/wd3/TD_Bank_Careers") == "wd3"
    assert adapters.workday_host("https://x.wd103.myworkdayjobs.com/wday") == "wd103"


def test_plan_puts_stale_p0_first_and_rotates_full_reads(monkeypatch):
    monkeypatch.setattr(main, "WORKDAY_FULL_PAGES", 10)
    emps = [{"id": i, "name": i, "tier": t} for i, t in (("p2", "P2"), ("fresh", "P0"), ("stale", "P0"))]
    seen = {f"{e}::{n}": {"employer_id": e, "source": "workday", "active": True, "last_seen": d}
            for e, d in (("p2", "2026-11-01"), ("fresh", "2026-12-19"), ("stale", "2026-11-26")) for n in range(120)}
    order, full = main.plan_workday(emps, seen, {"stale": {"last_full": "2026-12-19"}}, "2026-12-20")
    assert [e["id"] for e in order] == ["stale", "fresh", "p2"]
    assert full == {"fresh"}                                # 每家 7 页，预算 10 页只够一家；stale 刚完整读过


def test_long_broken_lists_employer_until_it_recovers():
    rows = [{"id": "td", "name": "TD", "status": "fail", "detail": "429"},
            {"id": "ok", "name": "OK", "status": "ok", "detail": ""}]
    emps = [{"id": "td", "tier": "P0"}, {"id": "ok", "tier": "P0"}]
    out = main.long_broken(rows, emps, {"td": "2026-11-26"}, "2026-12-20")
    assert [(x["id"], x["days"]) for x in out] == [("td", 24)]


def test_compact_seen_keeps_everything_relevant(tmp_path, monkeypatch):
    base = {"employer_id": "a", "first_seen": "2026-11-01", "last_seen": "2026-11-02", "change_history": [1]}
    seen = {"old": {**base, "candidate_status": "irrelevant", "active": False, "closed_seen": "2026-11-03"},
            "recent": {**base, "candidate_status": "irrelevant", "active": False, "closed_seen": "2026-12-10"},
            "open": {**base, "candidate_status": "irrelevant", "active": True},
            "good": {**base, "candidate_status": "relevant", "active": False, "closed_seen": "2026-11-03"}}
    assert main.compact_seen(seen, "2026-12-20") == 1
    assert set(seen) == {"recent", "open", "good"}
    assert "change_history" not in seen["open"] and seen["good"]["change_history"] == [1]
    monkeypatch.setattr(main, "DATA", str(tmp_path))
    main.save_seen(seen)
    assert json.loads((tmp_path / "seen.json").read_text(encoding="utf-8")) == seen


def test_detail_page_retry_rules():
    assert details.needs_check({}, "2026-12-20")
    assert details.needs_check({"details": {"ok": False, "checked": "2026-12-19"}}, "2026-12-20")
    assert not details.needs_check({"details": {"ok": False, "checked": "2026-12-20"}}, "2026-12-20")
    assert not details.needs_check({"details": {"ok": False, "checked": "2026-12-01", "tries": 3}}, "2026-12-20")
    assert not details.needs_check({"details": {"ok": True, "checked": "2026-12-01"}}, "2026-12-20")


def test_gone_posting_is_closed(monkeypatch):
    def gone(s, url):
        R(404).raise_for_status()
    monkeypatch.setattr(details, "fetch", gone)
    rec = {"title": "Analyst", "url": "https://x/1", "active": True, "candidate_status": "relevant"}
    details.check_many([rec], today="2026-12-20")
    assert rec["active"] is False


def test_discover_ignores_cloudflare_and_asset_ids():
    html = ('https://kearney.wd504.myworkdayjobs.com/External https://kearney.wd504.myworkdayjobs.com/cdn-cgi/x '
            'https://kearney.wd504.myworkdayjobs.com/22491104-1698-4215-85cf-8893c4848e2a/y')
    assert discover.detect(html) == ("workday", "kearney/wd504/External")
