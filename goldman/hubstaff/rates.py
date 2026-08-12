"""Per-contractor pay rate repository + rate-drift detection.

Stores the hourly rate Liran sets for each Hubstaff user, so Goldman can
predict a payroll period BEFORE it's been paid.

Hubstaff does expose pay rates, but only after the fact: every
`GET /v2/organizations/{id}/team_payments` record carries a `details[]`
array whose rows include `pay_rate`, `payment_type`
('per_hour' | 'fixed_amount' | 'adjustment') and tracked seconds. That's
Hubstaff's record of what it actually paid, not what it plans to pay — so
it can't drive a prediction, but it IS the ground truth to reconcile the
stored rate against. The helpers at the bottom of this module do that
comparison, so a raise entered in the Hubstaff dashboard gets caught the
first period it applies instead of showing up as an unexplained dollar gap.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional


@dataclass(frozen=True)
class MemberRate:
    hubstaff_user_id: int
    full_name: str
    rate_amount: Decimal
    rate_currency: str
    rate_unit: str         # 'hour', 'day', 'month', 'week'


class MemberRateRepository:
    def __init__(self, conn):
        self.conn = conn

    def list_for_entity(self, entity_id) -> list:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT hubstaff_user_id, full_name, rate_amount,
                       rate_currency, rate_unit
                FROM goldman.hubstaff_member_rates
                WHERE entity_id = %s
                ORDER BY full_name
                """,
                (entity_id,),
            )
            rows = cur.fetchall()
        return [
            MemberRate(
                hubstaff_user_id=r[0], full_name=r[1],
                rate_amount=Decimal(r[2]), rate_currency=r[3], rate_unit=r[4],
            )
            for r in rows
        ]

    def get(self, entity_id, hubstaff_user_id) -> Optional[MemberRate]:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT hubstaff_user_id, full_name, rate_amount,
                       rate_currency, rate_unit
                FROM goldman.hubstaff_member_rates
                WHERE entity_id = %s AND hubstaff_user_id = %s
                """,
                (entity_id, hubstaff_user_id),
            )
            row = cur.fetchone()
        if not row:
            return None
        return MemberRate(
            hubstaff_user_id=row[0], full_name=row[1],
            rate_amount=Decimal(row[2]), rate_currency=row[3], rate_unit=row[4],
        )

    def upsert(self, *, entity_id, hubstaff_user_id: int,
                full_name: str, rate_amount, rate_currency: str = "USD",
                rate_unit: str = "hour", notes: str = "") -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO goldman.hubstaff_member_rates
                  (entity_id, hubstaff_user_id, full_name,
                   rate_amount, rate_currency, rate_unit, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (entity_id, hubstaff_user_id) DO UPDATE
                  SET full_name     = EXCLUDED.full_name,
                      rate_amount   = EXCLUDED.rate_amount,
                      rate_currency = EXCLUDED.rate_currency,
                      rate_unit     = EXCLUDED.rate_unit,
                      notes         = EXCLUDED.notes,
                      updated_at    = now()
                """,
                (entity_id, hubstaff_user_id, full_name,
                 rate_amount, rate_currency, rate_unit, notes),
            )


# ---- rate drift, observed from Hubstaff's own payment records -------------

ADJUSTMENT = "adjustment"
PER_HOUR = "per_hour"


@dataclass(frozen=True)
class RateDrift:
    """One contractor whose Hubstaff-paid hourly rate disagrees with the
    rate Goldman has on file."""
    hubstaff_user_id: int
    name: str
    observed_rate: Decimal            # the rate covering the most tracked time
    observed_rates: tuple             # every distinct rate seen this period
    stored_rate: Optional[Decimal]    # None when we have nothing on file
    stored_unit: Optional[str]
    tracked_seconds: int


def _to_decimal(value) -> Optional[Decimal]:
    """Hubstaff sends pay_rate as a string ('4.5'). Never raise on junk."""
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def split_adjustments(payments) -> tuple:
    """Split team_payments rows into (regular, adjustments).

    `payment_type='adjustment'` rows are one-off bonuses / corrections. They
    carry pay_rate '0.0' and are inherently unpredictable, so they must never
    be read as evidence of a rate change.
    """
    regular, adjustments = [], []
    for p in payments:
        if (p.get("payment_type") or "") == ADJUSTMENT:
            adjustments.append(p)
        else:
            regular.append(p)
    return regular, adjustments


def observed_hourly_rates(payments) -> dict:
    """Distinct per-hour rates Hubstaff actually paid, per user.

    Returns {user_id: {Decimal(rate): tracked_seconds_at_that_rate}}. Only
    `payment_type='per_hour'` rows with a positive, parseable pay_rate count —
    fixed_amount and adjustment rows say nothing about an hourly rate.
    """
    out: dict = {}
    for p in payments:
        if (p.get("payment_type") or "") != PER_HOUR:
            continue
        rate = _to_decimal(p.get("pay_rate"))
        if rate is None or rate <= 0:
            continue
        uid = p.get("user_id")
        if uid is None:
            continue
        try:
            tracked = int(p.get("tracked") or 0)
        except (ValueError, TypeError):
            tracked = 0
        per_user = out.setdefault(uid, {})
        per_user[rate] = per_user.get(rate, 0) + tracked
    return out


def detect_rate_drift(payments, stored_rates, names) -> list:
    """Compare what Hubstaff paid per hour against what Goldman has on file.

    `stored_rates` is {user_id: MemberRate}, `names` is {user_id: display name}
    (usually from HubstaffClient.members()). Returns one RateDrift per user
    whose rate disagrees — including users with no rate on file at all, and
    users whose stored rate is recorded in a non-hourly unit (which can't be
    compared and so is worth surfacing too).
    """
    drifts = []
    for uid, rate_to_tracked in observed_hourly_rates(payments).items():
        # Headline the rate that covers the most tracked time; ties break
        # toward the higher rate so a raise isn't hidden by a rounding tie.
        observed_rate = max(rate_to_tracked.items(),
                            key=lambda kv: (kv[1], kv[0]))[0]
        stored = stored_rates.get(uid)
        stored_amount = (_to_decimal(stored.rate_amount) if stored else None)
        stored_unit = stored.rate_unit if stored else None
        if stored is not None and stored_unit == "hour" \
                and stored_amount is not None \
                and all(r == stored_amount for r in rate_to_tracked):
            continue
        drifts.append(RateDrift(
            hubstaff_user_id=uid,
            name=(names.get(uid)
                  or (stored.full_name if stored else None)
                  or f"user_{uid}"),
            observed_rate=observed_rate,
            observed_rates=tuple(sorted(rate_to_tracked)),
            stored_rate=stored_amount,
            stored_unit=stored_unit,
            tracked_seconds=sum(rate_to_tracked.values()),
        ))
    return sorted(drifts, key=lambda d: d.name)
