"""Gather (module 1) tests. No network: Tavily and the Guardian are faked at the HTTP layer,
so caching, retries, credit counting and the budget stop are exercised for real."""
import datetime as dt
import json

import pytest

from stringer.events import Event
from stringer.gather import clients, merge, plan, queries, run, sides, store
from stringer.gather.merge import Hit
from stringer.outlets import OutletTable

UTC = dt.timezone.utc
START = dt.datetime(2026, 11, 17, 0, 25, tzinfo=UTC)


@pytest.fixture(scope="module")
def t():
    return OutletTable.load()


def x_post_id(when: dt.datetime) -> int:
    """A made-up X post id for a given time (X ids carry their creation time)."""
    return ((int(when.timestamp() * 1000) - plan.X_EPOCH_MS) << 22) | 5


X_POST = f"https://x.com/AP/status/{x_post_id(START + dt.timedelta(minutes=6))}"


def event(sources=None):
    """An invented test event (no Monitor the Situation data in this repo)."""
    return Event(id="00000000-0000-4000-8000-000000000001", title="Strike Brings Down Road Span of Kerch Bridge",
                 summary="A road span of the Kerch bridge was destroyed in a Ukrainian strike; traffic was halted.",
                 category="conflict", subtype="strike", severity="3", confidence="45", country="Ukraine",
                 location_name="Kerch", lat="45.3", lng="36.5", report_count="46", start=START,
                 created_at="2026-11-17T00:30:00Z", url="https://example.invalid/events/1",
                 source_urls=sources if sources is not None else [
                     "https://kyivindependent.com/bridge-collapses/",
                     "https://www.reuters.com/world/europe/kerch-1/",
                     "https://www.theguardian.com/world/2026/nov/17/kerch-bridge",
                     X_POST])


# --- merge rules --------------------------------------------------------------
def test_url_key_drops_tracking_keeps_article_ids():
    assert merge.url_key("https://www.bbc.co.uk/news/articles/c1?at_medium=RSS&at_campaign=rss") == \
        "bbc.co.uk/news/articles/c1"
    assert merge.url_key("https://example.com/story.php?id=42&utm_source=x") == "example.com/story.php?id=42"
    assert merge.url_key("https://cnn.com/a/b/") == merge.url_key("https://www.cnn.com/a/b")


def test_dates_and_roles():
    d, p = merge.parse_date("Tue, 17 Nov 2026 00:40:27 GMT")
    assert p == "time" and merge.role_for(d, p, START) == ("new_coverage", [])
    d, p = merge.parse_date("Mon, 16 Nov 2026 23:59:00 GMT")
    assert merge.role_for(d, p, START)[0] == "background"
    d, p = merge.parse_date("2026-11-17T00:00:00Z")
    assert p == "day" and merge.role_for(d, p, START) == ("unclear", ["day_only_on_start_day"])
    d, p = merge.parse_date("2026-11-18T00:00:00Z")
    assert merge.role_for(d, p, START) == ("new_coverage", ["day_only"])
    assert merge.role_for(None, None, START) == ("unclear", ["no_date"])


def test_text_status_threshold():
    assert merge.text_status("x" * 1500) == "full"
    assert merge.text_status("x" * 1499) == "snippet_only"
    assert merge.text_status("") == "none"


def test_merge_by_url_guardian_text_wins_and_noise_dropped(t):
    g_url = "https://www.theguardian.com/world/2026/nov/17/kerch-bridge"
    hits = [
        Hit(g_url + "?CMP=share", "tavily_search", "q1_core", 2, "Kerch", "short snippet",
            "Tue, 17 Nov 2026 09:00:00 GMT"),
        Hit(g_url, "guardian_api", "g1_title", 1, "Kerch bridge hit", "G" * 5000, "2026-11-17T07:42:26Z",
            {"type": "article", "section": "world"}),
        Hit("https://www.theguardian.com/world/live/2026/nov/17/ukraine-live", "guardian_api", "g1_title", 3,
            "live", "L" * 9000, "2026-11-17T08:00:00Z", {"type": "liveblog"}),
        Hit("https://www.foxnews.com/world/kerch", "tavily_search", "q3a", 1, "Fox", "F" * 3000,
            "Tue, 17 Nov 2026 03:00:00 GMT"),
        Hit("https://www.foxnews.com/world/kerch?utm_source=x", "tavily_search", "q1_core", 5, "Fox", "F" * 200,
            "Tue, 17 Nov 2026 03:00:00 GMT"),
    ]
    arts, dropped = merge.merge(hits, START, [g_url], t)
    assert dropped["guardian_noise"] == 1
    by = {a["outlet"]: a for a in arts}
    assert len(arts) == 2
    g = by["theguardian"]
    assert g["text_via"] == "guardian_api" and g["text_status"] == "full" and g["own_source"]
    assert g["published_at"] == "2026-11-17T07:42:26Z" and g["role"] == "new_coverage"
    fox = by["foxnews"]
    assert fox["text_chars"] == 3000 and len(fox["found_by"]) == 2
    assert fox["labels"]["us_lean"] == "Right" and fox["id"].startswith("a_")


def test_x_post_time_from_id():
    # build an id the way X does: (ms since X's epoch) << 22, plus worker/sequence bits
    when = dt.datetime(2026, 11, 17, 0, 31, 5, tzinfo=UTC)
    ms = int(when.timestamp() * 1000) - plan.X_EPOCH_MS
    post_id = (ms << 22) | 0b1011_0000_1111
    assert plan.x_post_time(f"https://x.com/AP/status/{post_id}") == "2026-11-17T00:31:05Z"
    assert plan.x_post_time("https://twitter.com/AP/statuses/" + str(post_id) + "?s=20").startswith("2026-11-17")
    assert plan.x_post_time("https://x.com/AP") is None


# --- the query plan -----------------------------------------------------------
def lens_for(t, kind, a=None, b=None):
    sl = sides.side_lists(t)
    return sides.Lens(kind, [sl[x] for x in (a, b) if x])


def qs_for(ev, lens):
    return queries.template_queries(ev, lens)


def test_us_lens_plan(t):
    ev, lens = event(), lens_for(t, "us", "us_left", "us_right")
    ss = plan.build_searches(ev, lens, qs_for(ev, lens), t, "2026-11-19")
    ids = [s.qid for s in ss]
    assert ids[:2] == ["q1_core", "q2_reworded"] and "q5_right_tail" in ids and ids[-1] == "q9_background"
    for s in ss:
        p = s.params
        assert p["include_domains"] and p["include_raw_content"] and p["search_depth"] == "basic"
        assert "include_domains_mode" not in p
        if p["topic"] == "general":
            assert p["include_published_date"]
    core = ss[0].params
    assert core["topic"] == "news" and len(core["include_domains"]) <= 300
    assert core["start_date"] == "2026-11-17" and core["end_date"] == "2026-11-19"
    sides_ = [s for s in ss if s.qid.startswith("q3")]
    assert all(s.params["topic"] == "news" for s in sides_)       # US outlets: news mode
    tail = next(s for s in ss if s.qid == "q5_right_tail").params
    assert tail["topic"] == "general" and "foxnews.com" not in tail["include_domains"]
    assert "nypost.com" not in tail["include_domains"] and "dailywire.com" in tail["include_domains"]
    bg = ss[-1].params
    assert bg["end_date"] == "2026-11-16" and "start_date" not in bg and bg["topic"] == "general"


def test_world_lens_general_mode_and_mixed_side_split(t):
    ev = event()
    lens = lens_for(t, "world", "ukraine", "russia")
    ss = plan.build_searches(ev, lens, qs_for(ev, lens), t, None)
    side = [s for s in ss if s.qid.startswith("q3")]
    assert [s.params["topic"] for s in side] == ["general", "general"]
    assert "q5_right_tail" not in [s.qid for s in ss] and "end_date" not in ss[0].params
    lens = lens_for(t, "world", "iran", "us_gulf")
    side = [s for s in plan.build_searches(ev, lens, qs_for(ev, lens), t, None) if s.qid.startswith("q3")]
    assert sorted(s.params["topic"] for s in side) == ["general", "general", "news"]


def test_no_divide_plan_has_no_side_searches(t):
    ev = event()
    lens = sides.Lens("none", [])
    assert [s.qid for s in plan.build_searches(ev, lens, qs_for(ev, lens), t, None)] == \
        ["q1_core", "q2_reworded", "q9_background"]


def test_no_divide_plan_searches_local_press(t):
    ev = event()
    local = sides.local_press(t, "PL")
    lens = sides.Lens("none", [], local=local)
    qs = qs_for(ev, lens)                       # template writer: no local-language query
    ss = plan.build_searches(ev, lens, qs, t, None)
    assert [s.qid for s in ss] == ["q1_core", "q2_reworded", "q4_local_pl_general", "q9_background"]
    p = ss[2].params
    assert p["topic"] == "general" and p["include_published_date"] and p["max_results"] == plan.LOCAL_MAX
    assert p["query"] == qs.core
    assert sorted(p["include_domains"]) == sorted(t.hosts(set(local.outlet_ids), kinds=None))
    assert all(t.by_id[i].country == "PL" and t.by_id[i].kind in ("news", "wire") for i in local.outlet_ids)
    assert sides.local_press(t, "XX") is None
    # with a local-language query: a second search over the same outlets
    qs.sides["local_pl"] = "Strzelanina w Krakowie, sprawca zatrzymany"
    ss = plan.build_searches(ev, lens, qs, t, None)
    assert [s.qid for s in ss][2:4] == ["q4_local_pl_general", "q4_local_pl_lang_general"]
    assert ss[3].params["query"] == qs.sides["local_pl"] and ss[3].params["include_domains"] == p["include_domains"]
    qs.sides["local_pl"] = ev.title.upper()     # same words as the title: no second search
    assert "q4_local_pl_lang_general" not in [s.qid for s in plan.build_searches(ev, lens, qs, t, None)]


def test_query_writer_writes_local_press_query_but_no_sides(t, monkeypatch):
    from types import SimpleNamespace
    seen = {}

    def fake_complete(step, msgs, **kw):
        seen["prompt"] = msgs[0]["content"][-1]["text"]
        return SimpleNamespace(text=json.dumps({"reworded": "a b c d e", "background": "f g h i",
                                                "sides": {"local_pl": "Strzelanina w Krakowie"}}),
                               model="fake", cost={"total": 0.0001})
    monkeypatch.setattr(queries.models, "complete", fake_complete)
    lens = sides.Lens("none", [], local=sides.local_press(t, "PL"))
    qs = queries.model_queries(event(), lens, t)
    assert "local_pl" in seen["prompt"] and qs.sides == {"local_pl": "Strzelanina w Krakowie"}
    assert lens.sides == []                      # the local press is never a side


def test_query_writer_never_fails_the_run(t, monkeypatch):
    from types import SimpleNamespace
    lens = lens_for(t, "world", "ukraine", "russia")
    calls = []

    def answers(*texts):
        left = list(texts)

        def fake(step, msgs, **kw):
            calls.append(kw)
            x = left.pop(0)
            if isinstance(x, Exception):
                raise x
            return SimpleNamespace(text=x, model="fake", cost={"total": 0.001})
        return fake

    good = json.dumps({"reworded": "a b c d e", "background": "f g h", "sides": {"ukraine": "u q", "russia": "r q"}})
    # a failed call, then a good answer in plain JSON mode
    monkeypatch.setattr(queries.models, "complete", answers(TimeoutError("slow"), good))
    qs = queries.model_queries(event(), lens, t)
    assert qs.writer == "model" and qs.sides == {"ukraine": "u q", "russia": "r q"}
    assert calls[0]["response_format"]["type"] == "json_schema" and calls[0]["timeout"] == queries.CALL_TIMEOUT_S
    assert calls[1]["response_format"] == {"type": "json_object"}
    assert set(calls[0]["response_format"]["json_schema"]["schema"]["properties"]["sides"]["required"]) == {"ukraine", "russia"}
    # a list instead of an object, then broken JSON: the template writer's queries are used, and it says so
    monkeypatch.setattr(queries.models, "complete", answers("[1, 2]", "{not json"))
    qs = queries.model_queries(event(), lens, t)
    assert qs.writer == "template (fallback)" and len(qs.errors) == 2 and qs.reworded and qs.background
    assert set(qs.sides) == {"ukraine", "russia"} and qs.cost_usd == 0.002
    # the saved form still loads (remerge_frozen builds a QuerySet from gather.json's queries)
    assert queries.QuerySet(**qs.as_dict()).writer == "template (fallback)"
    # a story with no sides asks for no "sides" object at all
    assert "sides" not in queries.schema([])["json_schema"]["schema"]["properties"]


def test_fixture_lenses_read_local_press_column(tmp_path, monkeypatch, t):
    from stringer import paths
    f = tmp_path / "lenses.csv"
    f.write_text("event,lens,side_a,side_b,source,local_press\n"
                 "aaaaaaaa,none,,,1,PL\nbbbbbbbb,world,ukraine,russia,2,\ncccccccc,none,,,3,\n")
    monkeypatch.setattr(paths, "FIXTURE_LENSES_CSV", f)
    ls = sides.fixture_lenses(t)
    assert ls["aaaaaaaa"].sides == [] and ls["aaaaaaaa"].local.side_id == "local_pl"
    assert ls["bbbbbbbb"].local is None and len(ls["bbbbbbbb"].sides) == 2
    assert ls["cccccccc"].local is None
    f.write_text("event,lens,side_a,side_b,source\naaaaaaaa,none,,,1\n")   # older file, no column
    assert sides.fixture_lenses(t)["aaaaaaaa"].local is None


def test_template_queries_nonempty(t):
    ev = event()
    q = queries.template_queries(ev, lens_for(t, "world", "ukraine", "russia"))
    assert q.core == ev.title and q.reworded and q.background and set(q.sides) == {"ukraine", "russia"}
    assert "erbia" not in queries.entities("Protests in Serbia grew. Serbia's students marched.")


# --- clients, retries, budget -------------------------------------------------
def tavily_result(i, day="Tue, 17 Nov 2026 03:00:00 GMT", host="www.foxnews.com"):
    return {"url": f"https://{host}/world/story-{i}", "title": f"Story {i}", "content": "c",
            "raw_content": "R" * 2000, "published_date": day}


class FakeTavily(clients.Tavily):
    def __init__(self, script, **kw):
        super().__init__(**kw)
        self.script = script      # list of result counts per /search call, in order
        self.calls = []

    def _post(self, path, body, timeout=90):
        self.calls.append((path, body))
        if path == "/extract":
            res = [{"url": u, "title": "own", "raw_content": "E" * 3000,
                    "published_date": "Tue, 17 Nov 2026 01:00:00 GMT"} for u in body["urls"] if "reuters" not in u]
            failed = [{"url": u, "error": "403"} for u in body["urls"] if "reuters" in u]
            return 200, {"results": res, "failed_results": failed, "usage": {"credits": 1}}, 0.01
        n = self.script.pop(0) if self.script else 8
        return 200, {"results": [tavily_result(f"{len(self.calls)}-{i}") for i in range(n)],
                     "usage": {"credits": 1}}, 0.01


class FakeGuardian(clients.Guardian):
    def get(self, path, params, save_as, trace_id=None):
        if path == "search":
            res = [{"webUrl": f"https://www.theguardian.com/world/2026/nov/17/g{i}", "type": "article",
                    "sectionId": "world", "webTitle": f"G{i}",
                    "fields": {"bodyText": "B" * 6000, "firstPublicationDate": "2026-11-17T08:00:00Z"}}
                   for i in range(3)]
            return {"status": 200, "response": {"results": res}, "cached": False}
        return {"status": 200, "cached": False, "response": {"content": {
            "webUrl": "https://www.theguardian.com/" + path, "type": "article", "sectionId": "world",
            "fields": {"bodyText": "O" * 4000, "firstPublicationDate": "2026-11-17T06:00:00Z"}}}}


class RankedGuardian(clients.Guardian):
    """Search 1 returns g1..g12 with a liveblog at #2; search 2 returns only g12."""
    def get(self, path, params, save_as, trace_id=None):
        def art(i):
            live = i == 2 and "g1_title" in save_as
            return {"webUrl": f"https://www.theguardian.com/world/{'live/' if live else ''}2026/nov/17/g{i}",
                    "type": "liveblog" if live else "article", "fields": {}}
        res = [art(i) for i in range(1, 13)] if "g1_title" in save_as else [art(12)]
        return {"status": 200, "response": {"results": res}, "cached": False}


def test_guardian_keeps_top_8_real_articles_per_search():
    """The liveblog at #2 doesn't count, so search 1 keeps #1 and #3-9 (g1, g3..g9) plus the
    liveblog, which merge drops later. g10-g12 fall below the cut, but g12 is #1 in search 2 and
    Tavily also found g11, so only g10 is cut."""
    qs = queries.QuerySet(core="Kerch bridge span", reworded="Kerch bridge road span destroyed", background="")
    hits, _ = plan.guardian_searches(RankedGuardian(), event(), qs, "2026-11-19")
    hits.append(Hit("https://www.theguardian.com/world/2026/nov/17/g11", "tavily_search", "q1_core", 4))
    out, cut = plan.cut_guardian(hits)
    kept = {h.url.rsplit("/", 1)[-1] for h in out if h.via == "guardian_api"}
    assert kept == {"g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8", "g9", "g11", "g12"}
    assert cut == 1


def test_thin_results_retry_then_stop(tmp_path):
    tv = FakeTavily([3, 8], raw_dir=str(tmp_path))
    s = plan.Search("q1_core", {"query": "x", "topic": "news", "include_domains": ["cnn.com"]})
    rec, log = plan.run_search(tv, event(), s, wait_s=0)
    assert [a["results"] for a in log.attempts] == [3, 8] and log.used_attempt == 1
    tv2 = FakeTavily([1, 2, 4], raw_dir=str(tmp_path / "b"))
    rec, log = plan.run_search(tv2, event(), s, wait_s=0)
    assert len(log.attempts) == 3 and log.results == 4
    # saved responses are reused: no new calls, no credits
    spent = tv.ledger.spent
    rec, log = plan.run_search(tv, event(), s, wait_s=0)
    assert tv.ledger.spent == spent and all(a["cached"] for a in log.attempts)


def test_only_core_searches_get_the_delayed_third_try(tmp_path):
    side = plan.Search("q3a_side_russia_general", {"query": "x", "topic": "general", "include_domains": ["tass.com"]})
    tv = FakeTavily([1, 2, 9], raw_dir=str(tmp_path))
    rec, log = plan.run_search(tv, event(), side, wait_s=0)
    assert [a["results"] for a in log.attempts] == [1, 2] and log.results == 2      # no third call for a side search
    # a third try saved by an older run (the frozen stories have some) is still read back
    tv2 = FakeTavily([1, 2, 9], raw_dir=str(tmp_path / "b"))
    core = plan.Search("q3a_side_russia_general", dict(side.params))
    plan.WAIT_RETRY, kept = plan.WAIT_RETRY + (core.qid,), plan.WAIT_RETRY
    try:
        plan.run_search(tv2, event(), core, wait_s=0)                                # saves all three
    finally:
        plan.WAIT_RETRY = kept
    rec, log = plan.run_search(tv2, event(), core, wait_s=0)
    assert [a["results"] for a in log.attempts] == [1, 2, 9] and all(a["cached"] for a in log.attempts)


def test_x_posts_are_found_by_host_not_by_letters():
    assert plan.is_x_post("https://x.com/AP/status/123") and plan.is_x_post("https://www.twitter.com/AP/status/1")
    assert plan.is_x_post("https://mobile.twitter.com/AP/status/1")
    for u in ("https://www.vox.com/world/2026/11/17/story", "https://www.newsmax.com/world/story/1",
              "https://interfax.com/newsroom/top-stories/1/", "https://www.fox.com/news/a"):
        assert not plan.is_x_post(u)
    ev = event(sources=["https://www.vox.com/world/2026/11/17/story", "https://x.com/AP/status/5",
                        "https://www.theguardian.com/world/2026/nov/17/a"])
    extract, guardian, xposts = plan.own_links(ev)
    assert extract == ["https://www.vox.com/world/2026/11/17/story"] and xposts == ["https://x.com/AP/status/5"]
    assert guardian == ["https://www.theguardian.com/world/2026/nov/17/a"]


def test_guardian_calls_start_apart_without_holding_the_lock(monkeypatch):
    starts = []
    monkeypatch.setattr(clients.Guardian, "_last", [0.0])
    monkeypatch.setattr(clients.time, "sleep", lambda s: starts.append(round(s, 1)))
    monkeypatch.setattr(clients.keys, "get", lambda name: "k")

    class Boom(Exception):
        pass

    def urlopen(req, timeout=None):
        assert timeout == clients.Guardian.TIMEOUT_S and not clients.Guardian._lock.locked()
        raise clients.urllib.error.URLError("down")
    monkeypatch.setattr(clients.urllib.request, "urlopen", urlopen)
    g = clients.Guardian(raw_dir="/nonexistent-guardian-raw")
    a = g.get("search", {"q": "x"}, "t/a")
    b = g.get("search", {"q": "y"}, "t/b")
    assert a["status"] == 0 and b["status"] == 0 and g.calls == 2
    assert starts and starts[-1] >= 1.0            # the second call waited for its own start time


def test_budget_stops_before_overspending(tmp_path):
    tv = FakeTavily([], raw_dir=str(tmp_path), ledger=clients.CreditLedger(limit=2))
    tv.search("e/a", query="x")
    tv.search("e/b", query="x")
    with pytest.raises(clients.BudgetExceeded):
        tv.search("e/c", query="x")
    assert tv.ledger.spent == 2


def test_gather_event_end_to_end(tmp_path, monkeypatch, t):
    from stringer import paths
    monkeypatch.setattr(paths, "STORIES", tmp_path / "stories")
    monkeypatch.setenv("STRINGER_NO_LANGFUSE", "1")
    monkeypatch.setattr(run, "tracer", lambda: __import__("stringer.tracing", fromlist=["Tracer"]).Tracer(
        log_dir=str(tmp_path / "runs"), enable_langfuse=False))
    tv = FakeTavily([], raw_dir=str(tmp_path / "raw"))
    g = FakeGuardian(raw_dir=str(tmp_path / "raw"))
    cache = store.ArticleCache(root=str(tmp_path / "cache"))
    ev = event()
    lens = lens_for(t, "world", "ukraine", "russia")
    meta = run.gather_event(ev, lens, t, tv, g, writer="template", cache=cache, wait_s=0)
    assert meta["langfuse_trace_id"]                                     # its own trace when none is given
    joined = run.gather_event(ev, lens, t, tv, g, writer="template", cache=cache, wait_s=0, trace_id="video-trace")
    assert joined["langfuse_trace_id"] == "video-trace"                  # the live run's trace is used as given
    rows = [json.loads(x) for x in (tmp_path / "stories" / ev.id / "articles.jsonl").read_text().splitlines()]
    assert meta["counts"]["articles"] == len(rows) > 10
    keys = {"id", "url", "outlet", "published_at", "labels", "text_status", "text", "role", "own_source"}
    assert all(keys <= set(r) for r in rows)
    own = {r["url_key"]: r for r in rows if r["own_source"]}
    assert own["kyivindependent.com/bridge-collapses"]["text_via"] == "tavily_extract"
    assert own["reuters.com/world/europe/kerch-1"]["text_status"] == "none"       # blocked, still listed
    assert own["theguardian.com/world/2026/nov/17/kerch-bridge"]["text_via"] == "guardian_api"
    xp = own[merge.url_key(X_POST)]
    assert xp["outlet"] == "ap" and xp["labels"]["matched_by"] == "x_account" and xp["date_source"] == "mts_source"
    assert meta["credits_this_run"] == len(tv.calls)       # every fake call reports 1 credit
    # a second story citing the same link: the cache has it in full, so Extract is skipped
    ev2 = event(["https://kyivindependent.com/bridge-collapses/"])
    ev2.id = "00000000-0000-4000-8000-000000000002"
    meta2 = run.gather_event(ev2, lens, t, tv, g, writer="template", cache=cache, wait_s=0)
    assert meta2["log"]["own"]["skipped_cached"] == 1 and meta2["log"]["own"]["credits"] is None


def test_coverage_report_on_fake_freeze(tmp_path, monkeypatch, t):
    from stringer import paths
    from stringer.tracing import Tracer
    from scripts import coverage_report
    monkeypatch.setattr(paths, "STORIES", tmp_path / "stories")
    monkeypatch.setattr(coverage_report, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(run, "tracer", lambda: Tracer(log_dir=str(tmp_path / "runs"), enable_langfuse=False))
    tv = FakeTavily([], raw_dir=str(tmp_path / "raw"))
    g = FakeGuardian(raw_dir=str(tmp_path / "raw"))
    run.gather_event(event(), lens_for(t, "world", "ukraine", "russia"), t, tv, g, writer="template",
                     cache=store.ArticleCache(root=str(tmp_path / "cache")), wait_s=0)
    coverage_report.main([])
    rep = json.loads(next((tmp_path / "reports").glob("*.json")).read_text())
    ev = rep["events"][0]
    assert ev["lens"] == "world" and set(ev["sides"]) == {"ukraine", "russia"}
    assert ev["all"]["articles"] > 10 and rep["gather"][0]["credits"] == len(tv.calls)
    assert any((tmp_path / "reports").glob("*.md"))


# --- the end date: only once that day is over (Nov 28: with one of today or later the news search was off topic) ---
def test_an_end_date_is_sent_only_once_that_day_is_over():
    today = dt.date(2026, 11, 28)
    assert plan.search_end("2026-11-27", today) == "2026-11-27"
    assert plan.search_end("2026-11-28", today) is None and plan.search_end("2026-11-30", today) is None
    assert plan.search_end(None, today) is None


def test_a_live_storys_searches_send_no_end_date_and_a_frozen_storys_keep_theirs(t):
    ev, lens = event(), lens_for(t, "us", "us_left", "us_right")
    live = plan.build_searches(ev, lens, qs_for(ev, lens), t, "2026-11-30", today=dt.date(2026, 11, 28))
    assert all("end_date" not in s.params for s in live if s.qid != "q9_background")
    frozen = plan.build_searches(ev, lens, qs_for(ev, lens), t, "2026-11-19", today=dt.date(2026, 11, 28))
    assert all(s.params["end_date"] == "2026-11-19" for s in frozen if s.qid != "q9_background")
