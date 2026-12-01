import datetime as dt

import monitor

NOW = dt.datetime(2026, 11, 30, 12, 0, 0)


def fresh_pkg(**overrides):
    pkg = {
        "name": "budget-2025",
        "title": "Büdcə 2025",
        "metadata_modified": "2026-10-01T10:00:00.000000",
        "notes": "Dövlət büdcəsinin icmalı",
        "license_id": "cc-by",
        "resources": [{"url": "https://example.com/a.csv"}],
    }
    pkg.update(overrides)
    return pkg


def test_parse_modified_handles_ckan_format_and_timezone():
    assert monitor.parse_modified("2024-05-01T10:20:30.123456") == dt.datetime(2024, 5, 1, 10, 20, 30, 123456)
    assert monitor.parse_modified("2024-05-01T10:20:30+04:00") == dt.datetime(2024, 5, 1, 6, 20, 30)
    assert monitor.parse_modified("not-a-date") is None
    assert monitor.parse_modified(None) is None


def test_fresh_complete_package_has_no_issues():
    row = monitor.analyze_package(fresh_pkg(), "opendata.az", NOW)
    assert row["stale"] is False
    assert row["issues"] == ""
    assert row["resource_count"] == 1


def test_old_package_is_marked_stale():
    pkg = fresh_pkg(metadata_modified="2017-03-15T00:00:00")
    row = monitor.analyze_package(pkg, "opendata.az", NOW)
    assert row["stale"] is True
    assert "gündən köhnədir" in row["issues"]
    assert row["age_days"] > monitor.STALE_DAYS


def test_missing_metadata_is_reported():
    pkg = fresh_pkg(notes="", license_id="", resources=[], metadata_modified=None)
    row = monitor.analyze_package(pkg, "public-data", NOW)
    assert row["has_description"] is False
    assert row["has_license"] is False
    assert row["resource_count"] == 0
    assert "yenilənmə tarixi yoxdur" in row["issues"]
    assert "təsvir yoxdur" in row["issues"]
    assert "resurs (fayl/link) yoxdur" in row["issues"]


def test_broken_links_are_counted_with_injected_checker():
    pkg = fresh_pkg(resources=[
        {"url": "https://ok.example/a"},
        {"url": "https://bad.example/b"},
        {"url": "https://bad.example/c"},
    ])

    def fake_checker(url):
        return "bad" not in url

    row = monitor.analyze_package(pkg, "opendata.az", NOW, check_link=fake_checker)
    assert row["broken_resources"] == 2
    assert "2 qırıq link" in row["issues"]


def test_summary_ignores_error_rows():
    rows = [
        monitor.analyze_package(fresh_pkg(), "opendata.az", NOW),
        monitor.analyze_package(fresh_pkg(metadata_modified="2016-01-01T00:00:00"), "opendata.az", NOW),
        monitor.error_row("opendata.az", "broken", "timeout"),
    ]
    s = monitor.summarize(rows)
    assert s["total"] == 3
    assert s["checked"] == 2
    assert s["errors"] == 1
    assert s["stale"] == 1


def test_build_report_has_stable_structure():
    rows = [monitor.analyze_package(fresh_pkg(), "opendata.az", NOW)]
    report = monitor.build_report({"opendata.az": rows}, "2026-11-30 12:00")
    assert report["generated_at"] == "2026-11-30 12:00"
    assert report["stale_days"] == monitor.STALE_DAYS
    portal = report["portals"]["opendata.az"]
    assert portal["summary"]["total"] == 1
    assert portal["rows"][0]["id"] == "budget-2025"


def test_user_agent_is_valid_http_header():
    # HTTP başlıqları latin-1 ilə kodlanır; "ı", "ə" kimi hərflər çökməyə səbəb olur
    monitor.USER_AGENT.encode("latin-1")


def test_detect_base_picks_first_working_candidate(monkeypatch):
    def fake_call(base, action, **params):
        if base == "https://a.example":
            raise RuntimeError("404")
        return ["x"]

    monkeypatch.setattr(monitor, "ckan_call", fake_call)
    assert monitor.detect_base(["https://a.example", "https://b.example"]) == "https://b.example"


def test_detect_base_raises_when_none_work(monkeypatch):
    def fake_call(base, action, **params):
        raise RuntimeError("404")

    monkeypatch.setattr(monitor, "ckan_call", fake_call)
    try:
        monitor.detect_base(["https://a.example"])
    except RuntimeError as exc:
        assert "CKAN API tapılmadı" in str(exc)
    else:
        raise AssertionError("xəta gözlənilirdi")


def test_fetch_packages_paginates_with_package_search(monkeypatch):
    data = [{"name": f"d{i}"} for i in range(7)]
    monkeypatch.setattr(monitor, "PAGE_SIZE", 3)
    calls = []

    def fake_call(base, action, **params):
        assert action == "package_search"
        calls.append(params["start"])
        chunk = data[params["start"]: params["start"] + params["rows"]]
        return {"count": len(data), "results": chunk}

    monkeypatch.setattr(monitor, "ckan_call", fake_call)
    packages, errors = monitor.fetch_packages("https://x", delay=0)
    assert [p["name"] for p in packages] == [f"d{i}" for i in range(7)]
    assert errors == []
    assert calls == [0, 3, 6]


def test_fetch_packages_respects_limit(monkeypatch):
    data = [{"name": f"d{i}"} for i in range(10)]

    def fake_call(base, action, **params):
        chunk = data[params["start"]: params["start"] + params["rows"]]
        return {"count": len(data), "results": chunk}

    monkeypatch.setattr(monitor, "ckan_call", fake_call)
    packages, _ = monitor.fetch_packages("https://x", limit=4, delay=0)
    assert len(packages) == 4


def test_fetch_packages_falls_back_to_package_list(monkeypatch):
    def fake_call(base, action, **params):
        if action == "package_search":
            raise RuntimeError("search söndürülüb")
        if action == "package_list":
            return ["a", "b"]
        if params["id"] == "b":
            raise RuntimeError("timeout")
        return {"name": params["id"]}

    monkeypatch.setattr(monitor, "ckan_call", fake_call)
    packages, errors = monitor.fetch_packages("https://x", delay=0)
    assert [p["name"] for p in packages] == ["a"]
    assert errors == [("b", "timeout")]


def test_ckan_call_reports_http_status_and_server(monkeypatch):
    class FakeResp:
        status_code = 403
        text = "<html>Access   denied</html>"
        headers = {"server": "cloudflare"}

    monkeypatch.setattr(monitor.requests, "get", lambda *a, **k: FakeResp())
    try:
        monitor.ckan_call("https://x", "package_list")
    except RuntimeError as exc:
        msg = str(exc)
        assert "HTTP 403" in msg and "cloudflare" in msg and "Access denied" in msg
    else:
        raise AssertionError("xəta gözlənilirdi")
