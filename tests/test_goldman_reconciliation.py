"""Phase 12 — payroll prediction + reconciliation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from goldman.hubstaff.rates import MemberRate
from goldman.reminders.actions import (
    ACTIONS, action_payroll_reconciliation,
)


def _prediction_row(total="1000.00"):
    """(id, entity_id, period_start, period_stop, total_amount, currency)."""
    return ("pred-uuid", "entity-uuid", date(2026, 6, 1), date(2026, 6, 15),
            total, "USD")


def _rate(uid, amount, *, name="Someone", unit="hour"):
    return MemberRate(hubstaff_user_id=uid, full_name=name,
                      rate_amount=Decimal(amount), rate_currency="USD",
                      rate_unit=unit)


def test_payroll_reconciliation_in_action_registry():
    assert "payroll_reconciliation" in ACTIONS


def test_reconciliation_no_unreconciled_prediction_returns_friendly_note():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = None
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "No unreconciled" in out
    assert "Pacific Edge payroll reconciliation" in out


def test_reconciliation_clean_when_actuals_match_within_tolerance():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    # First fetchone returns the prediction row; second returns the breakdown.
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 500},
          {"user_id": 2, "name": "Tirso",  "amount": 500}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 1, "amount": 500.00, "currency": "USD",
                     "stop_date": "2026-06-15", "payment_source": "payroll",
                     "gateway": "transferwise"},
                    {"user_id": 2, "amount": 500.00, "currency": "USD",
                     "stop_date": "2026-06-15", "payment_source": "payroll",
                     "gateway": "transferwise"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "clean" in out.lower()
    assert "1,000.00" in out
    assert "Nothing to do" in out


def test_reconciliation_alerts_loudly_on_mismatch_with_per_vaccount_breakdown():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("3000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1500},
          {"user_id": 2, "name": "Tirso",  "amount": 1500}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    # Only $2,500 went out — Tirso was paid $1,000 instead of $1,500.
                    {"user_id": 1, "amount": 1500.00, "currency": "USD",
                     "stop_date": "2026-06-15"},
                    {"user_id": 2, "amount": 1000.00, "currency": "USD",
                     "stop_date": "2026-06-15"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "MISMATCH" in out
    assert "3,000.00" in out
    assert "2,500.00" in out
    assert "Tirso" in out
    assert "Raquel" in out
    assert "investigate" in out.lower()


def _writes(cur):
    """Every UPDATE ... payroll_predictions the action issued."""
    return [c for c in cur.execute.call_args_list
            if c.args and "UPDATE goldman.payroll_predictions" in c.args[0]]


# ---- missing data is not zero ---------------------------------------------
#
# Real damage, period 2026-06-16..30: the run wrote actual_amount 0.00,
# delta -3083.11 and stamped reconciled_at — permanently closing the period.
# The payments existed all along ($3,083.23 across 9 VAs, all complete); the
# fetch had failed and the bare `except Exception: return []` made an API
# failure indistinguishable from an unpaid period.

def test_reconciliation_does_not_record_zero_when_no_payments_are_found():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("3083.11"),
        ([{"user_id": 1, "name": "Raquel", "amount": 3083.11}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    # Nothing written: the period stays open for a later run.
    assert _writes(cur) == []
    assert "MISMATCH" not in out
    assert "not reconciled" in out.lower()
    # And it must not scream about money that isn't actually missing.
    assert "-3,083" not in out and "-$3,083" not in out


def test_reconciliation_distinguishes_pending_payments_from_no_payments():
    """'Records exist but aren't complete yet' means something different
    from 'Hubstaff has nothing for this period'."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 1, "amount": 1000.00, "currency": "USD",
                     "stop_date": "2026-06-15", "payment_complete": False},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert _writes(cur) == []
    assert "not reconciled" in out.lower()
    assert "not marked complete" in out.lower() or "pending" in out.lower()
    assert "1,000.00" in out          # tell Liran the money IS sitting there


def test_reconciliation_says_nothing_recorded_when_hubstaff_has_no_rows():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "no payment records at all" in out.lower() \
        or "nothing on file" in out.lower()


# ---- a broken probe is not an empty period --------------------------------

def test_reconciliation_reports_a_fetch_failure_without_reconciling():
    """The 2026-06 root cause: one failed HTTP call inside the pagination
    loop was swallowed and written to the DB as $0."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("3083.11"),
        ([{"user_id": 1, "name": "Raquel", "amount": 3083.11}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                side_effect=RuntimeError("connection reset by peer")), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert _writes(cur) == []
    assert "couldn't" in out.lower() or "could not" in out.lower()
    assert "connection reset by peer" in out
    assert "not reconciled" in out.lower()
    assert "MISMATCH" not in out


def test_reconciliation_reports_a_truncated_page_walk_as_a_failure():
    from goldman.hubstaff.client import HubstaffPaginationError
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                side_effect=HubstaffPaginationError("too many pages")), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert _writes(cur) == []
    assert "not reconciled" in out.lower()


def test_reconciliation_still_writes_when_payments_are_found():
    """The guard must not block the normal path."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 1, "amount": 1000.00, "currency": "USD",
                     "stop_date": "2026-06-15", "payment_complete": True},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert len(_writes(cur)) == 1
    assert "clean" in out.lower()


def test_reconciliation_defaults_rows_without_a_complete_flag_to_complete():
    """Belt and braces: the client always sets payment_complete now, so a
    row missing it can only be a hand-built one. Treat it as complete rather
    than silently dropping real money out of the comparison."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 1, "amount": 1000.00, "currency": "USD",
                     "stop_date": "2026-06-15"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "clean" in out.lower()


def test_set_reminder_supports_reconciliation_action():
    from goldman.bot.tools import TOOL_SCHEMAS
    set_reminder = next(t for t in TOOL_SCHEMAS if t["name"] == "set_reminder")
    enum = set_reminder["input_schema"]["properties"]["action"]["enum"]
    assert "payroll_reconciliation" in enum


# ---- rate-change auto-detection -------------------------------------------
#
# Real case, 2026-07-16..31 period: Jhanna went 4.00 -> 4.50/h and Mary Jean
# went 6.00 -> 6.60/h effective 2026-07-01, and the only signal Liran got was
# an unexplained $228.26 dollar gap one period later.

JHANNA = 1864684
MARY_JEAN = 4098871
CRISSA = 5000001


def _july_payments():
    return [
        {"user_id": JHANNA, "amount": 466.02, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 372816,
         "pay_rate": "4.5", "payment_type": "per_hour"},
        {"user_id": MARY_JEAN, "amount": 264.00, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 144000,
         "pay_rate": "6.6", "payment_type": "per_hour"},
        {"user_id": CRISSA, "amount": 300.00, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 216000,
         "pay_rate": "5.0", "payment_type": "per_hour"},
        # One-off bonuses — pay_rate '0.0', inherently unpredictable.
        {"user_id": JHANNA, "amount": 102.51, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 0,
         "pay_rate": "0.0", "payment_type": "adjustment"},
        {"user_id": MARY_JEAN, "amount": 31.35, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 0,
         "pay_rate": "0.0", "payment_type": "adjustment"},
        {"user_id": CRISSA, "amount": 15.00, "currency": "USD",
         "stop_date": "2026-07-31", "tracked": 0,
         "pay_rate": "0.0", "payment_type": "adjustment"},
    ]


def _july_conn(total="950.00"):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 7, 16), date(2026, 7, 31),
         total, "USD"),
        ([{"user_id": JHANNA, "name": "Jhanna P. Altavano", "amount": 414.24},
          {"user_id": MARY_JEAN, "name": "Mary Jean Ramirez", "amount": 240.00},
          {"user_id": CRISSA, "name": "Crissa Mae", "amount": 300.00}],),
    ]
    return conn


JULY_STORED = {
    JHANNA: _rate(JHANNA, "4.00", name="Jhanna P. Altavano"),
    MARY_JEAN: _rate(MARY_JEAN, "6.00", name="Mary Jean Ramirez"),
    CRISSA: _rate(CRISSA, "5.00", name="Crissa Mae"),
}


def _run_july(total="954.24"):
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=_july_payments()), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value=JULY_STORED):
        return action_payroll_reconciliation(
            _july_conn(total), reminder, date(2026, 8, 10))


def test_reconciliation_names_the_rate_change_instead_of_a_bare_dollar_delta():
    out = _run_july()
    assert "Jhanna P. Altavano" in out
    assert "$4.50/h" in out
    assert "$4.00/h" in out
    assert "Mary Jean Ramirez" in out
    assert "$6.60/h" in out
    assert "$6.00/h" in out
    assert "rate changed" in out.lower()


def test_reconciliation_leaves_unchanged_rates_out_of_the_rate_section():
    """Crissa is still on $5.00/h — she must not appear as a rate change,
    only in the adjustments list."""
    out = _run_july()
    rate_block = out.split("Pay-rate change")[1].split("One-off")[0]
    assert "Crissa Mae" not in rate_block


def test_reconciliation_reports_adjustments_separately_from_rate_drift():
    out = _run_july()
    assert "148.86" in out           # 102.51 + 31.35 + 15.00
    assert "102.51" in out
    assert "31.35" in out
    assert "15.00" in out
    assert "adjustment" in out.lower() or "bonus" in out.lower()


def test_reconciliation_does_not_treat_adjustments_as_a_rate_discrepancy():
    """Adjustment rows carry pay_rate '0.0'. If they leaked into the rate
    comparison, Goldman would claim Hubstaff pays $0.00/h."""
    out = _run_july()
    assert "$0.00/h" not in out


def test_reconciliation_offers_the_rate_update_without_performing_it():
    out = _run_july()
    lowered = out.lower()
    assert "want me to update" in lowered
    assert "set_member_rate" in lowered or "update rates" in lowered
    # It must be an offer, not a fait accompli.
    assert "i have not changed" in lowered or "won't change" in lowered \
        or "haven't changed" in lowered


def test_reconciliation_accounts_for_the_delta_it_can_explain():
    """The gap should be attributed: raises + one-off bonuses, with only the
    remainder left unexplained."""
    out = _run_july()
    assert "Explained" in out or "explained" in out
    # Raises account for 103.56h * $0.50 + 40h * $0.60 = $75.78.
    assert "75.78" in out
    assert "148.86" in out


def test_reconciliation_flags_rate_change_even_when_money_is_within_tolerance():
    """The whole point: catch the raise the FIRST period it lands, before the
    dollar delta ever grows past tolerance."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 7, 1), date(2026, 7, 15),
         "466.02", "USD"),
        ([{"user_id": JHANNA, "name": "Jhanna P. Altavano", "amount": 466.02}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": JHANNA, "amount": 466.02, "currency": "USD",
                     "stop_date": "2026-07-15", "tracked": 372816,
                     "pay_rate": "4.5", "payment_type": "per_hour"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={JHANNA: _rate(JHANNA, "4.00",
                                             name="Jhanna P. Altavano")}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 7, 25))
    assert "MISMATCH" not in out
    assert "Pay-rate change" in out
    assert "$4.50/h" in out
    assert "$4.00/h" in out


def test_reconciliation_does_not_offer_to_overwrite_a_rate_on_an_old_period():
    """Back-filling June against today's rate table finds a difference
    whenever a raise landed in between. Offering to 'fix' it would set
    Jhanna back to her pre-raise $4.00/h and silently undo the raise."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 6, 16), date(2026, 6, 30),
         "466.02", "USD"),
        ([{"user_id": JHANNA, "name": "Jhanna P. Altavano", "amount": 466.02}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": JHANNA, "amount": 466.02, "currency": "USD",
                     "stop_date": "2026-06-30", "tracked": 419418,
                     "pay_rate": "4.0", "payment_type": "per_hour",
                     "payment_complete": True},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={JHANNA: _rate(JHANNA, "4.50",
                                             name="Jhanna P. Altavano")}):
        # Reconciled 2026-08-11 — 42 days after the period closed. This is
        # the exact case the live replay hit.
        out = action_payroll_reconciliation(conn, reminder, date(2026, 8, 11))
    assert "Pay-rate change" in out          # still reported...
    assert "$4.00/h" in out
    assert "update rates" not in out.lower()  # ...but never offered
    assert "want me to update" not in out.lower()
    assert "undo a raise" in out.lower()


def test_reconciliation_still_offers_the_update_on_a_fresh_period():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 7, 16), date(2026, 7, 31),
         "466.02", "USD"),
        ([{"user_id": JHANNA, "name": "Jhanna P. Altavano", "amount": 466.02}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": JHANNA, "amount": 466.02, "currency": "USD",
                     "stop_date": "2026-07-31", "tracked": 372816,
                     "pay_rate": "4.5", "payment_type": "per_hour",
                     "payment_complete": True},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={JHANNA: _rate(JHANNA, "4.00",
                                             name="Jhanna P. Altavano")}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 8, 10))
    assert "update rates" in out.lower()


def test_reconciliation_flags_a_contractor_with_no_rate_on_file():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 7, 1), date(2026, 7, 15),
         "0.00", "USD"),
        ([],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 777, "amount": 120.00, "currency": "USD",
                     "stop_date": "2026-07-15", "tracked": 86400,
                     "pay_rate": "5.0", "payment_type": "per_hour"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={}):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 7, 25))
    assert "$5.00/h" in out
    assert "nothing on file" in out.lower() or "no rate" in out.lower()


def test_reconciliation_records_rate_drift_in_the_persisted_note():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        ("pred-uuid", "entity-uuid", date(2026, 7, 1), date(2026, 7, 15),
         "466.02", "USD"),
        ([{"user_id": JHANNA, "name": "Jhanna P. Altavano", "amount": 466.02}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": JHANNA, "amount": 466.02, "currency": "USD",
                     "stop_date": "2026-07-15", "tracked": 372816,
                     "pay_rate": "4.5", "payment_type": "per_hour"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                return_value={JHANNA: _rate(JHANNA, "4.00",
                                             name="Jhanna P. Altavano")}):
        action_payroll_reconciliation(conn, reminder, date(2026, 7, 25))
    notes = [c.args[1][2] for c in cur.execute.call_args_list
             if c.args and "reconciliation_note" in c.args[0]]
    assert notes and "rate" in notes[0].lower()
    assert "4.5" in notes[0]


def test_reconciliation_survives_an_unreadable_rate_table():
    """A DB hiccup reading rates must not kill the whole reconciliation."""
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        _prediction_row("1000.00"),
        ([{"user_id": 1, "name": "Raquel", "amount": 1000}],),
    ]
    reminder = MagicMock(name="r")
    reminder.name = "Pacific Edge payroll reconciliation"
    with patch("goldman.reminders.actions._hubstaff_actual_payments",
                return_value=[
                    {"user_id": 1, "amount": 1000.00, "currency": "USD",
                     "stop_date": "2026-06-15", "tracked": 360000,
                     "pay_rate": "10.0", "payment_type": "per_hour"},
                ]), \
         patch("goldman.reminders.actions._stored_member_rates",
                side_effect=RuntimeError("connection reset")):
        out = action_payroll_reconciliation(conn, reminder, date(2026, 6, 25))
    assert "clean" in out.lower()
