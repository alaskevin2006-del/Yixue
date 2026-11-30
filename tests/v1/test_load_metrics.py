"""Load reporting cannot call absent or invalid work a pass."""

import importlib.util
from conftest import ROOT

spec = importlib.util.spec_from_file_location("load_v1", ROOT / "scripts/load_v1.py")
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)


def test_empty_load_never_passes():
    for expected in (0, 100):
        result = load.summarize([], 1, expected, False)
        assert result["search_p95_le_300ms"] is False
        assert result["complete_valid_workload"] is False
        assert result["operations"]["search"]["p95_ms"] is None


def test_nearest_rank_and_failed_http_are_not_hidden():
    assert load.percentiles(range(1, 101)) == {
        "p50_ms": 50,
        "p95_ms": 95,
        "p99_ms": 99,
    }
    events = [
        {
            "operation": "search",
            "latency_ms": 10,
            "status": 200,
            "bytes": 50,
            "error": "INVALID_RESPONSE_AssertionError",
        },
        {
            "operation": "detail",
            "latency_ms": 20,
            "status": 503,
            "bytes": 30,
            "error": "HTTP_503",
        },
    ]
    result = load.summarize(events, 2, 1, False)
    assert result["operations"]["search"]["http_codes"] == {"200": 1}
    assert result["operations"]["search"]["valid_success"] == 0
    assert result["errors"] == 2
    assert result["search_p95_le_300ms"] is False
    assert result["complete_valid_workload"] is False


def test_mixed_requires_complete_download_work_not_only_search():
    events = [
        {"operation": op, "latency_ms": 10, "status": 200, "bytes": 50, "error": None}
        for op in ("search", "detail")
    ]
    assert load.summarize(events, 1, 1, False)["complete_valid_workload"] is True
    assert load.summarize(events, 1, 1, True)["complete_valid_workload"] is False
