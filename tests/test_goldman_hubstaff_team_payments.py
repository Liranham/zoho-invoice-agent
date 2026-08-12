"""HubstaffClient.team_payments() — date filtering, completeness, paging.

Verified live against org 267885 on 2026-08-11: the team_payments endpoint
IGNORES every date parameter we can send it. date[start]/date[stop],
start_date/stop_date and no params at all returned byte-identical pages
spanning 2023-06-15 → 2026-04-30. So the window has to be applied here,
client-side, or callers silently get the entire payment history back.
"""

from __future__ import annotations

import pytest

from goldman.hubstaff.client import (
    HubstaffClient, HubstaffPaginationError,
)


def _client():
    return HubstaffClient(pat="stub-pat", org_id="267885")


def _payment(pid, stop_date, details, *, complete=True, created_at=None):
    return {
        "id": pid, "stop_date": stop_date, "start_date": None,
        "payment_complete": complete, "currency": "USD",
        "created_at": created_at or f"{stop_date}T21:00:00Z",
        "details": details,
    }


def _detail(user_id, amount, *, complete=True, pay_rate="5.0",
            payment_type="per_hour", tracked=3600):
    return {"user_id": user_id, "amount": amount, "currency": "USD",
            "payment_complete": complete, "pay_rate": pay_rate,
            "payment_type": payment_type, "tracked": tracked}


def _pages(client, pages):
    """Stub _get to walk a fixed list of pages via next_page_start_id."""
    calls = []

    def fake_get(path, params=None):
        calls.append(dict(params or {}))
        idx = len(calls) - 1
        payments = pages[idx] if idx < len(pages) else []
        nxt = idx + 1 if idx + 1 < len(pages) else None
        return {"team_payments": payments,
                "pagination": ({"next_page_start_id": nxt} if nxt else {})}

    client._get = fake_get
    return calls


# ---- the window must be applied client-side --------------------------------

def test_team_payments_filters_to_the_requested_window():
    """The server returns everything; we must hand back only the window."""
    c = _client()
    _pages(c, [[
        _payment(1, "2023-06-15", [_detail(10, 100.0)]),
        _payment(2, "2026-06-30", [_detail(11, 200.0)]),
        _payment(3, "2026-07-31", [_detail(12, 300.0)]),
        _payment(4, "2026-04-30", [_detail(13, 400.0)]),
    ]])
    out = c.team_payments(start="2026-06-16", stop="2026-06-30")
    assert [r["amount"] for r in out] == [200.0]


def test_team_payments_window_is_inclusive_on_both_ends():
    c = _client()
    _pages(c, [[
        _payment(1, "2026-06-16", [_detail(10, 1.0)]),
        _payment(2, "2026-06-30", [_detail(11, 2.0)]),
        _payment(3, "2026-07-01", [_detail(12, 3.0)]),
        _payment(4, "2026-06-15", [_detail(13, 4.0)]),
    ]])
    out = c.team_payments(start="2026-06-16", stop="2026-06-30")
    assert sorted(r["amount"] for r in out) == [1.0, 2.0]


def test_team_payments_keeps_rows_with_no_stop_date_rather_than_dropping_them():
    """Unplaceable is not the same as excluded — never silently lose money."""
    c = _client()
    _pages(c, [[_payment(1, None, [_detail(10, 50.0)])]])
    out = c.team_payments(start="2026-06-16", stop="2026-06-30")
    assert [r["amount"] for r in out] == [50.0]


# ---- completeness ----------------------------------------------------------

def test_team_payments_marks_completeness_on_every_row():
    c = _client()
    _pages(c, [[
        _payment(1, "2026-06-30", [_detail(10, 100.0)]),
        _payment(2, "2026-06-30", [_detail(11, 200.0, complete=False)]),
        _payment(3, "2026-06-30", [_detail(12, 300.0)], complete=False),
    ]])
    out = c.team_payments(start="2026-06-01", stop="2026-06-30",
                          only_complete=False)
    flags = {r["amount"]: r["payment_complete"] for r in out}
    assert flags == {100.0: True, 200.0: False, 300.0: False}


def test_team_payments_only_complete_still_filters_by_default():
    c = _client()
    _pages(c, [[
        _payment(1, "2026-06-30", [_detail(10, 100.0)]),
        _payment(2, "2026-06-30", [_detail(11, 200.0, complete=False)]),
    ]])
    out = c.team_payments(start="2026-06-01", stop="2026-06-30")
    assert [r["amount"] for r in out] == [100.0]


def test_team_payments_treats_missing_complete_flag_as_incomplete():
    c = _client()
    _pages(c, [[{"id": 1, "stop_date": "2026-06-30",
                 "details": [{"user_id": 10, "amount": 5.0}]}]])
    out = c.team_payments(start="2026-06-01", stop="2026-06-30",
                          only_complete=False)
    assert out[0]["payment_complete"] is False


# ---- pagination is bounded, and never silently truncated -------------------

def test_team_payments_walks_every_page():
    c = _client()
    calls = _pages(c, [
        [_payment(1, "2026-06-30", [_detail(10, 100.0)])],
        [_payment(2, "2026-06-30", [_detail(11, 200.0)])],
        [_payment(3, "2026-06-30", [_detail(12, 300.0)])],
    ])
    out = c.team_payments(start="2026-06-01", stop="2026-06-30")
    assert sorted(r["amount"] for r in out) == [100.0, 200.0, 300.0]
    assert len(calls) == 3


def test_team_payments_raises_instead_of_truncating_at_the_page_cap():
    """Liran's rule: never silently return partial data."""
    c = _client()
    _pages(c, [[_payment(i, "2026-06-30", [_detail(10, 1.0)])]
               for i in range(10)])
    with pytest.raises(HubstaffPaginationError) as e:
        c.team_payments(start="2026-06-01", stop="2026-06-30", max_pages=3)
    assert "3" in str(e.value)


def test_team_payments_under_the_cap_does_not_raise():
    c = _client()
    _pages(c, [[_payment(i, "2026-06-30", [_detail(10, 1.0)])]
               for i in range(3)])
    assert len(c.team_payments(start="2026-06-01", stop="2026-06-30",
                                max_pages=3)) == 3


def test_team_payments_surfaces_transport_errors_instead_of_hiding_them():
    """A failed fetch must never look like an empty period."""
    c = _client()

    def boom(path, params=None):
        raise RuntimeError("connection reset by peer")

    c._get = boom
    with pytest.raises(RuntimeError):
        c.team_payments(start="2026-06-01", stop="2026-06-30")
