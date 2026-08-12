"""Pay-rate drift detection from Hubstaff team_payments details[].

Hubstaff's team_payments endpoint DOES expose the pay rate it used for each
recipient (`details[].pay_rate` + `details[].payment_type`). These tests cover
the pure functions that turn those rows into a rate comparison against what
Goldman has on file, so a raise entered in the Hubstaff dashboard stops
silently diverging from goldman.hubstaff_member_rates.
"""

from __future__ import annotations

from decimal import Decimal

from goldman.hubstaff.rates import (
    MemberRate,
    RateDrift,
    detect_rate_drift,
    observed_hourly_rates,
    split_adjustments,
)


# Shape mirrors HubstaffClient.team_payments() output.
def _pay(user_id, amount, *, pay_rate=None, payment_type="per_hour",
         tracked=0, stop_date="2026-07-31"):
    return {
        "payment_id": 1, "user_id": user_id, "amount": amount,
        "currency": "USD", "tracked": tracked, "pay_rate": pay_rate,
        "payment_type": payment_type, "stop_date": stop_date,
    }


# ---- split_adjustments ----------------------------------------------------

def test_split_adjustments_separates_one_off_rows():
    payments = [
        _pay(1864684, 466.00, pay_rate="4.5", tracked=372800),
        _pay(1864684, 102.51, pay_rate="0.0", payment_type="adjustment"),
        _pay(4098871, 31.35, pay_rate="0.0", payment_type="adjustment"),
    ]
    regular, adjustments = split_adjustments(payments)
    assert [p["amount"] for p in regular] == [466.00]
    assert sorted(p["amount"] for p in adjustments) == [31.35, 102.51]


def test_split_adjustments_keeps_fixed_amount_rows_as_regular():
    payments = [_pay(7, 500.00, pay_rate="500.0", payment_type="fixed_amount")]
    regular, adjustments = split_adjustments(payments)
    assert len(regular) == 1
    assert adjustments == []


def test_split_adjustments_tolerates_missing_payment_type():
    payments = [_pay(7, 100.00, pay_rate=None, payment_type=None)]
    regular, adjustments = split_adjustments(payments)
    assert len(regular) == 1
    assert adjustments == []


# ---- observed_hourly_rates ------------------------------------------------

def test_observed_hourly_rates_maps_user_to_rate_and_tracked_seconds():
    payments = [
        _pay(1864684, 466.00, pay_rate="4.5", tracked=372800),
        _pay(4098871, 264.00, pay_rate="6.6", tracked=144000),
    ]
    observed = observed_hourly_rates(payments)
    assert observed[1864684] == {Decimal("4.5"): 372800}
    assert observed[4098871] == {Decimal("6.6"): 144000}


def test_observed_hourly_rates_aggregates_distinct_rates_in_one_period():
    """A mid-period raise shows up as two per_hour rows for the same user."""
    payments = [
        _pay(1864684, 100.00, pay_rate="4.0", tracked=90000),
        _pay(1864684, 200.00, pay_rate="4.5", tracked=160000),
        _pay(1864684, 50.00, pay_rate="4.5", tracked=40000),
    ]
    observed = observed_hourly_rates(payments)
    assert observed[1864684] == {Decimal("4.0"): 90000, Decimal("4.5"): 200000}


def test_observed_hourly_rates_ignores_adjustments_and_zero_rates():
    payments = [
        _pay(1864684, 102.51, pay_rate="0.0", payment_type="adjustment"),
        _pay(4098871, 500.00, pay_rate="500.0", payment_type="fixed_amount"),
        _pay(99, 10.00, pay_rate=None),
        _pay(98, 10.00, pay_rate="not-a-number"),
    ]
    assert observed_hourly_rates(payments) == {}


# ---- detect_rate_drift ----------------------------------------------------

def _stored(uid, amount, unit="hour", name="Someone"):
    return MemberRate(hubstaff_user_id=uid, full_name=name,
                      rate_amount=Decimal(amount), rate_currency="USD",
                      rate_unit=unit)


def test_detect_rate_drift_flags_a_raise():
    """The real 2026-07 case: Jhanna 4.00 -> 4.50, Mary Jean 6.00 -> 6.60."""
    payments = [
        _pay(1864684, 466.00, pay_rate="4.5", tracked=372800),
        _pay(4098871, 264.00, pay_rate="6.6", tracked=144000),
    ]
    stored = {
        1864684: _stored(1864684, "4.00", name="Jhanna P. Altavano"),
        4098871: _stored(4098871, "6.00", name="Mary Jean Ramirez"),
    }
    drifts = detect_rate_drift(payments, stored, {})
    by_uid = {d.hubstaff_user_id: d for d in drifts}
    assert by_uid[1864684].observed_rate == Decimal("4.5")
    assert by_uid[1864684].stored_rate == Decimal("4.00")
    assert by_uid[1864684].name == "Jhanna P. Altavano"
    assert by_uid[4098871].observed_rate == Decimal("6.6")
    assert by_uid[4098871].stored_rate == Decimal("6.00")


def test_detect_rate_drift_silent_when_rates_agree():
    payments = [_pay(1864684, 400.00, pay_rate="4.00", tracked=360000)]
    stored = {1864684: _stored(1864684, "4.0")}
    assert detect_rate_drift(payments, stored, {}) == []


def test_detect_rate_drift_ignores_trailing_zero_formatting():
    payments = [_pay(7, 100.00, pay_rate="7.5000", tracked=48000)]
    stored = {7: _stored(7, "7.50")}
    assert detect_rate_drift(payments, stored, {}) == []


def test_detect_rate_drift_reports_missing_stored_rate():
    payments = [_pay(555, 100.00, pay_rate="5.0", tracked=72000)]
    drifts = detect_rate_drift(payments, {}, {555: "New Person"})
    assert len(drifts) == 1
    assert drifts[0].stored_rate is None
    assert drifts[0].observed_rate == Decimal("5.0")
    assert drifts[0].name == "New Person"


def test_detect_rate_drift_headlines_the_most_tracked_rate():
    """Mid-period raise: headline the rate covering the most tracked time,
    but keep every distinct rate so the alert can show both."""
    payments = [
        _pay(1864684, 40.00, pay_rate="4.0", tracked=36000),
        _pay(1864684, 450.00, pay_rate="4.5", tracked=360000),
    ]
    stored = {1864684: _stored(1864684, "4.00")}
    drifts = detect_rate_drift(payments, stored, {})
    assert drifts[0].observed_rate == Decimal("4.5")
    assert set(drifts[0].observed_rates) == {Decimal("4.0"), Decimal("4.5")}


def test_detect_rate_drift_flags_stored_unit_that_is_not_hourly():
    payments = [_pay(7, 100.00, pay_rate="5.0", tracked=72000)]
    stored = {7: _stored(7, "800.00", unit="half_month")}
    drifts = detect_rate_drift(payments, stored, {})
    assert len(drifts) == 1
    assert drifts[0].stored_unit == "half_month"


def test_detect_rate_drift_falls_back_to_stored_name_then_user_id():
    payments = [_pay(7, 100.00, pay_rate="5.0", tracked=72000)]
    stored = {7: _stored(7, "4.00", name="Stored Name")}
    assert detect_rate_drift(payments, stored, {})[0].name == "Stored Name"
    assert detect_rate_drift(payments, {}, {})[0].name == "user_7"


def test_rate_drift_is_hashable_and_frozen():
    d = RateDrift(hubstaff_user_id=1, name="X", observed_rate=Decimal("1"),
                  observed_rates=(Decimal("1"),), stored_rate=None,
                  stored_unit=None, tracked_seconds=0)
    assert {d}
