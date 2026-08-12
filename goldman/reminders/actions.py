"""Action handlers for scheduled reminders.

Each handler receives (conn, reminder, today) and returns a Markdown-ish
text message. The tick layer takes care of channel delivery (Telegram /
HTTP API / etc.) and audit logging.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from calendar import monthrange


# ---- payroll_reminder -----------------------------------------------------

def _payroll_period_for_today(today: date) -> tuple:
    """Given today (a reminder firing date), figure out which Pacific Edge
    Hubstaff period the user needs to pay for.

    Liran's rule (from the conversation he had with Goldman):
      * Hubstaff cuts at the 15th and end-of-month.
      * He reminds on the 4th (covers prior month's 16th → end)
        and the 19th (covers this month's 1st → 15th).

    The exact firing date can shift (e.g. fired late, fired manually);
    just pick the most-recent CLOSED period whose stop date is the
    closest <= today.
    """
    # Candidate periods near today: previous-month half-2, this-month half-1
    # and this-month half-2 (in case the reminder is late).
    candidates = []
    # this month, half-1: 1..15
    candidates.append((date(today.year, today.month, 1),
                       date(today.year, today.month, 15)))
    # this month, half-2: 16..end_of_month
    last_day_this = monthrange(today.year, today.month)[1]
    candidates.append((date(today.year, today.month, 16),
                       date(today.year, today.month, last_day_this)))
    # previous month, half-2: 16..end_of_month
    prev = (today.replace(day=1) - timedelta(days=1))
    last_day_prev = monthrange(prev.year, prev.month)[1]
    candidates.append((date(prev.year, prev.month, 16),
                       date(prev.year, prev.month, last_day_prev)))
    # previous month, half-1: 1..15
    candidates.append((date(prev.year, prev.month, 1),
                       date(prev.year, prev.month, 15)))
    # Pick the most-recent period whose stop is strictly before today.
    closed = [(s, e) for (s, e) in candidates if e < today]
    if not closed:
        return candidates[0]
    return max(closed, key=lambda se: se[1])


def _payroll_summary_text(conn, start: date, stop: date) -> str:
    """Reuse the bot tool's payroll_summary handler but bypass ctx
    (we don't have a ToolContext at scheduler time)."""
    from goldman.bot.tools import _hubstaff_payroll_summary
    from unittest.mock import MagicMock
    ctx = MagicMock()
    ctx.conn = conn
    ctx.chat_id = "scheduler-tick"
    return _hubstaff_payroll_summary(ctx, {
        "start": start.isoformat(),
        "stop": stop.isoformat(),
    })


def _compute_prediction(conn, start: date, stop: date) -> dict:
    """Run the Hubstaff payroll math and return a structured prediction
    we can persist + later compare against actual Wise outflows."""
    import os
    from decimal import Decimal
    from goldman.hubstaff.client import HubstaffClient
    from goldman.hubstaff.rates import MemberRateRepository

    client = HubstaffClient()
    rows = client.daily_activities(start=start.isoformat(),
                                    stop=stop.isoformat())
    _, users = client.members()
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM goldman.entities WHERE slug='seo'")
        seo_id = cur.fetchone()[0]
    rates = {r.hubstaff_user_id: r
              for r in MemberRateRepository(conn).list_for_entity(seo_id)}

    # Aggregate hours per user.
    agg = {}
    for r in rows:
        uid = r["user_id"]
        agg[uid] = agg.get(uid, 0) + int(r.get("tracked") or 0)

    breakdown = []
    total = Decimal("0.00")
    period_days = (stop - start).days + 1
    import calendar
    for uid, secs in agg.items():
        hours = round(secs / 3600.0, 2)
        name = users.get(uid, {}).get("name", f"user_{uid}")
        rate = rates.get(uid)
        if not rate:
            breakdown.append({"user_id": uid, "name": name, "hours": hours,
                              "rate": None, "rate_unit": None,
                              "amount": None, "note": "no rate on file"})
            continue
        if rate.rate_unit == "hour":
            amount = (Decimal(hours).quantize(Decimal("0.01")) *
                      Decimal(rate.rate_amount).quantize(Decimal("0.01")))
            amount = amount.quantize(Decimal("0.01"))
            breakdown.append({"user_id": uid, "name": name, "hours": hours,
                              "rate": float(rate.rate_amount),
                              "rate_unit": "hour",
                              "amount": float(amount), "note": ""})
            total += amount
        elif rate.rate_unit == "half_month":
            # Fixed amount per half-month pay period. Don't pro-rate by days.
            amount = Decimal(rate.rate_amount).quantize(Decimal("0.01"))
            breakdown.append({"user_id": uid, "name": name, "hours": hours,
                              "rate": float(rate.rate_amount),
                              "rate_unit": "half_month",
                              "amount": float(amount),
                              "note": "fixed per pay period"})
            total += amount
        elif rate.rate_unit == "month":
            month_days = calendar.monthrange(start.year, start.month)[1]
            amount = (Decimal(rate.rate_amount) * Decimal(period_days)
                       / Decimal(month_days)).quantize(Decimal("0.01"))
            breakdown.append({"user_id": uid, "name": name, "hours": hours,
                              "rate": float(rate.rate_amount),
                              "rate_unit": "month",
                              "amount": float(amount),
                              "note": f"pro-rata {period_days}/{month_days} days"})
            total += amount
        else:
            breakdown.append({"user_id": uid, "name": name, "hours": hours,
                              "rate": float(rate.rate_amount),
                              "rate_unit": rate.rate_unit,
                              "amount": None,
                              "note": "unsupported rate unit"})
    return {
        "period_start": start.isoformat(),
        "period_stop": stop.isoformat(),
        "total_amount": float(total),
        "currency": "USD",
        "breakdown": breakdown,
    }


def _persist_prediction(conn, *, entity_slug: str, prediction: dict,
                        source_reminder_id=None) -> object:
    """Insert or update the prediction row for this period."""
    import json
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM goldman.entities WHERE slug=%s",
                     (entity_slug,))
        eid = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO goldman.payroll_predictions
              (entity_id, period_start, period_stop, breakdown,
               total_amount, currency, source_reminder_id)
            VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s)
            ON CONFLICT (entity_id, period_start, period_stop) DO UPDATE
              SET breakdown = EXCLUDED.breakdown,
                  total_amount = EXCLUDED.total_amount,
                  currency = EXCLUDED.currency,
                  source_reminder_id = EXCLUDED.source_reminder_id,
                  updated_at = now()
            RETURNING id
            """,
            (eid, prediction["period_start"], prediction["period_stop"],
             json.dumps(prediction["breakdown"]),
             prediction["total_amount"], prediction["currency"],
             source_reminder_id),
        )
        return cur.fetchone()[0]


def action_payroll_reminder(conn, reminder, today: date) -> str:
    """Produce the payroll-due message AND persist the prediction so
    Phase 12 reconciliation can later compare it to actual Wise outflows."""
    start, stop = _payroll_period_for_today(today)
    # 1. Save the structured prediction.
    try:
        prediction = _compute_prediction(conn, start, stop)
        _persist_prediction(conn,
                            entity_slug=reminder.entity_slug or "seo",
                            prediction=prediction,
                            source_reminder_id=reminder.id)
        conn.commit()
    except Exception as e:
        prediction = None
    # 2. Build the user-facing payroll table (re-uses the existing tool).
    body = _payroll_summary_text(conn, start, stop)
    # Reconciliation hint matches Phase 12 — Hubstaff's own records, not Wise emails.
    reconcile_day = 10 if stop.day != 15 else 25
    return (
        f"*Payroll reminder — {reminder.name}*\n"
        f"It's {today.strftime('%a %b %-d')}. Time to send Wise payments "
        f"for the {start.isoformat()} → {stop.isoformat()} period.\n\n"
        f"{body}\n\n"
        f"_Auto-reconciliation against Hubstaff's team payments runs on day "
        f"{reconcile_day} of next cycle._"
    )


# ---- payroll_reconciliation ------------------------------------------------

def _gmail_wise_outflows(conn, start: date, stop: date) -> list:
    """Search Gmail for Wise outbound transfer confirmations between start
    and stop (inclusive). Returns a list of {date, recipient, amount, currency}.

    Uses Claude (via _document_extract_with_tool) to parse each thread's
    plaintext, since Wise email formats vary across regions / product
    updates and a strict regex would silently miss money.
    """
    import os
    from goldman.gmail.client import GoldmanGmailClient
    from goldman.llm import GoldmanLLM
    try:
        client = GoldmanGmailClient()
    except Exception as e:
        return []
    # Cast a wide net — outbound transfers can come from several Wise
    # addresses and subject lines vary by product line.
    queries = [
        f'from:noreply@wise.com after:{start.isoformat()} before:{(stop).isoformat()}',
        f'from:wise.com transfer after:{start.isoformat()} before:{(stop).isoformat()}',
        f'from:transferwise.com after:{start.isoformat()} before:{(stop).isoformat()}',
    ]
    seen_thread_ids = set()
    threads = []
    for q in queries:
        try:
            for msg in client.search(query=q, limit=50):
                tid = msg.get("thread_id")
                if tid and tid not in seen_thread_ids:
                    seen_thread_ids.add(tid)
                    try:
                        threads.append(client.get_thread(thread_id=tid))
                    except Exception:
                        pass
        except Exception:
            pass
    if not threads:
        return []

    llm = GoldmanLLM()
    EXTRACT_SCHEMA = {
        "type": "object",
        "properties": {
            "transfers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "date":       {"type": "string"},
                        "recipient":  {"type": "string"},
                        "amount":     {"type": "number"},
                        "currency":   {"type": "string"},
                        "is_outflow": {"type": "boolean"},
                    },
                    "required": ["amount", "currency", "is_outflow"],
                },
            },
        },
        "required": ["transfers"],
    }
    outflows = []
    SYSTEM = (
        "You parse Wise transfer confirmation emails. Extract every "
        "OUTBOUND transfer (money leaving the user's Wise account) with "
        "its recipient, amount, and currency. Skip inbound transfers and "
        "fee-only / status update emails."
    )
    for t in threads:
        body_text = "\n\n".join(
            f"From: {m.get('from')}\nSubject: {m.get('subject')}\nDate: {m.get('date')}\n\n{m.get('body_text', '')[:4000]}"
            for m in t.get("messages", [])
        )
        if not body_text.strip():
            continue
        try:
            result = llm.extract_with_tool(
                system=SYSTEM, user_text=body_text,
                tool_name="extract_transfers", tool_schema=EXTRACT_SCHEMA,
            )
            for tr in result.get("transfers", []):
                if tr.get("is_outflow"):
                    outflows.append({
                        "date": tr.get("date", ""),
                        "recipient": tr.get("recipient", ""),
                        "amount": float(tr["amount"]),
                        "currency": tr.get("currency", "USD"),
                    })
        except Exception:
            continue
    return outflows


def _hubstaff_actual_payments(start: date, stop: date) -> list:
    """Pull the AUTHORITATIVE per-recipient payment records from Hubstaff's
    own team_payments endpoint. This is Hubstaff's own record of what got
    paid (gateway, completion status, currency, recipient) — far cleaner
    than parsing Wise emails.

    Returns pending payments too, each tagged with `payment_complete`, so
    the caller can tell "paid but not settled" from "nothing here".

    ERRORS PROPAGATE ON PURPOSE. This used to swallow every exception and
    return [], which made a failed API call look exactly like a period
    nobody had been paid for — and on 2026-06-16..30 that got written to
    the database as actual_amount 0.00 against a real $3,083.23 of
    payments. A broken probe is not a measurement of zero.
    """
    from goldman.hubstaff.client import HubstaffClient
    client = HubstaffClient()
    return client.team_payments(
        start=start.isoformat(), stop=stop.isoformat(),
        only_complete=False,
    )


def _stored_member_rates(conn, entity_id) -> dict:
    """{hubstaff_user_id: MemberRate} for an entity, keyed for lookup."""
    from goldman.hubstaff.rates import MemberRateRepository
    return {r.hubstaff_user_id: r
            for r in MemberRateRepository(conn).list_for_entity(entity_id)}


# A period reconciled more than this many days after it closed is a
# back-fill. Its rates are history, not news — see _rate_drift_block.
# Reconciliation normally fires ~10 days after a period stops, so 30 leaves
# plenty of room for a late or catch-up tick without treating a months-old
# backfill as current.
STALE_PERIOD_DAYS = 30


def _rate_drift_block(drifts, *, stale: bool = False) -> list:
    """The plain-English 'Hubstaff pays X, I have Y' section.

    `stale` marks a back-dated period. Reconciling June against today's
    rate table finds a difference whenever a raise landed in between — the
    difference is real but the CURRENT rate is the right one, so offering
    to overwrite it would quietly undo the raise. Report, don't offer.
    """
    lines = ["📈 *Pay-rate change detected* — Hubstaff paid a different rate "
             "than I have on file:"]
    for d in drifts:
        observed = f"${d.observed_rate:.2f}/h"
        if len(d.observed_rates) > 1:
            observed += (" (also saw " +
                         ", ".join(f"${r:.2f}/h" for r in d.observed_rates
                                   if r != d.observed_rate) +
                         " in the same period)")
        paid = "paid" if stale else "pays"
        if d.stored_rate is None:
            suffix = ("" if stale else " — want me to save it?")
            lines.append(f"  • {d.name}: Hubstaff {paid} {observed}, I have "
                         f"nothing on file{suffix}")
        elif d.stored_unit != "hour":
            lines.append(f"  • {d.name}: Hubstaff {paid} {observed}, but I have "
                         f"a ${d.stored_rate:,.2f} per-{d.stored_unit} rate on "
                         f"file — those can't be compared. Which is right?")
        else:
            suffix = ("" if stale else " — rate changed, want me to update?")
            lines.append(f"  • {d.name}: Hubstaff {paid} {observed}, I have "
                         f"${d.stored_rate:.2f}/h{suffix}")
    if stale:
        lines.append("  This period closed a while ago, so these are most "
                     "likely rates that have changed SINCE — the rate I have "
                     "on file now is probably the right one. I'm not offering "
                     "to overwrite it; that would undo a raise.")
        return lines
    updatable = [d for d in drifts if d.stored_unit in (None, "hour")]
    if updatable:
        offer = ", ".join(f"{d.name} → ${d.observed_rate:.2f}/h"
                          for d in updatable)
        lines.append(f"  Say \"update rates\" and I'll run set_member_rate for "
                     f"{offer}. I haven't changed anything on my own.")
    return lines


def _adjustments_block(adjustments, names) -> list:
    """One-off bonuses / corrections — real money, but never predictable."""
    total = round(sum(a["amount"] for a in adjustments), 2)
    lines = [f"💵 *One-off bonuses / adjustments* — ${total:,.2f} across "
             f"{len(adjustments)} payment(s). Hubstaff logs these with no pay "
             f"rate, so they can't be predicted and they are NOT a rate problem:"]
    for a in sorted(adjustments, key=lambda x: -x["amount"]):
        uid = a.get("user_id")
        lines.append(f"  • {names.get(uid, f'user_{uid}'):28} ${a['amount']:>8,.2f}")
    return lines


def action_payroll_reconciliation(conn, reminder, today: date) -> str:
    """Compare the most recent unreconciled prediction against Hubstaff's
    own record of completed team payments. Hubstaff is the SOURCE OF TRUTH
    for what got paid (it tracks the Wise gateway calls itself), so no
    email parsing is needed.

    Hubstaff also reports the pay_rate it used per recipient, so this is where
    a raise entered in the Hubstaff dashboard gets caught — named explicitly
    instead of showing up as an unexplained dollar gap.
    """
    # 1. Find the unreconciled prediction whose period ended most recently.
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, entity_id, period_start, period_stop,
                   total_amount, currency
            FROM goldman.payroll_predictions
            WHERE reconciled_at IS NULL
              AND period_stop <= %s
            ORDER BY period_stop DESC
            LIMIT 1
            """,
            (today,),
        )
        row = cur.fetchone()
    if not row:
        return (
            f"🔍 *Reconciliation — {reminder.name}*\n"
            f"No unreconciled payroll predictions on file. "
            f"Either the payroll reminder didn't fire (so no prediction "
            f"was saved) or everything's already reconciled."
        )
    pred_id, entity_id, p_start, p_stop, p_total, p_curr = row
    p_total = float(p_total)

    # 2. Pull Hubstaff's payments whose period overlaps the predicted one.
    # Liran pays a few days after period stop, so we look at Hubstaff payment
    # records whose stop_date is within [p_stop, today].
    #
    # A fetch failure must NOT be reconciled. Reporting an unreachable API as
    # "$0 paid" is what closed 2026-06-16..30 with a fictitious -$3,083.11
    # gap while the money was sitting in Hubstaff the whole time.
    try:
        payments = _hubstaff_actual_payments(p_stop, today)
    except Exception as e:
        return (
            f"🚨 *Reconciliation could not run — {reminder.name}*\n"
            f"Period **{p_start.isoformat()} → {p_stop.isoformat()}**\n"
            f"I couldn't read Hubstaff's payment records: `{e}`\n\n"
            f"*Not reconciled* — I've left the period open and written "
            f"nothing, so the next run will do the real comparison. "
            f"I am NOT saying the team went unpaid; I'm saying I couldn't "
            f"check."
        )
    # Keep only the payments whose Hubstaff `stop_date` equals our predicted
    # period stop — that ties each actual payment to the exact period we
    # predicted (so we don't double-count or pull in an unrelated payment).
    for_period = [p for p in payments
                   if (p.get("stop_date") or "") == p_stop.isoformat()]
    # `payment_complete` is always set by the client; a row without it can
    # only be hand-built, and dropping it would hide real money.
    matching = [p for p in for_period if p.get("payment_complete", True)]
    pending = [p for p in for_period if not p.get("payment_complete", True)]

    # 2b. Zero completed payments is MISSING DATA, not $0 paid. Leave the
    # prediction row untouched and open so a later run reconciles it for real.
    if not matching:
        lines = [
            f"⏳ *Reconciliation deferred — {reminder.name}*",
            f"Period **{p_start.isoformat()} → {p_stop.isoformat()}**",
            f"Predicted: **${p_total:,.2f} {p_curr}**",
        ]
        if pending:
            pending_total = round(sum(p["amount"] for p in pending), 2)
            lines.append(
                f"Hubstaff has **${pending_total:,.2f}** across "
                f"{len(pending)} payment(s) for this period, but they are "
                f"not marked complete yet — the money looks like it's on "
                f"its way, just not settled."
            )
        else:
            lines.append(
                "Hubstaff has no payment records at all for this period yet. "
                "Either the payments haven't been pushed, or they were paid "
                "outside Hubstaff, or the period dates don't line up."
            )
        lines.append("")
        lines.append(
            "*Not reconciled* — I've deliberately written nothing and left "
            "the period open, so this gets compared properly once the "
            "payments land. I have NOT recorded $0 paid."
        )
        return "\n".join(lines)

    actual_total = round(sum(p["amount"] for p in matching), 2)
    delta = round(actual_total - p_total, 2)
    tolerance = max(5.00, p_total * 0.005)  # ±$5 or ±0.5%

    # 3. Per-VA reconciliation — pinpoint exactly who is off.
    predicted_by_user = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT breakdown FROM goldman.payroll_predictions WHERE id=%s",
            (pred_id,),
        )
        breakdown = cur.fetchone()[0] or []
    for line in breakdown:
        if line.get("amount") is not None:
            predicted_by_user[line["user_id"]] = {
                "name": line.get("name", str(line["user_id"])),
                "predicted": float(line["amount"]),
                "actual": 0.0,
            }
    for p in matching:
        uid = p["user_id"]
        rec = predicted_by_user.get(uid)
        if rec is None:
            predicted_by_user[uid] = {
                "name": f"user_{uid}",
                "predicted": 0.0,
                "actual": p["amount"],
            }
        else:
            rec["actual"] += p["amount"]

    # 4. Explain the delta rather than just reporting it.
    #    (a) one-off adjustments — real money, but inherently unpredictable;
    #    (b) pay-rate changes made in the Hubstaff dashboard.
    from goldman.hubstaff.rates import detect_rate_drift, split_adjustments
    names = {line["user_id"]: line.get("name", f"user_{line['user_id']}")
             for line in breakdown if line.get("user_id") is not None}
    _regular, adjustments = split_adjustments(matching)
    adjustments_total = round(sum(a["amount"] for a in adjustments), 2)
    try:
        stored_rates = _stored_member_rates(conn, entity_id)
        drifts = detect_rate_drift(matching, stored_rates, names)
    except Exception:
        # A rate-table hiccup must never sink the money reconciliation.
        drifts = []
    rate_change_impact = 0.0
    for d in drifts:
        if d.stored_rate is not None and d.stored_unit == "hour":
            hours = d.tracked_seconds / 3600.0
            rate_change_impact += hours * float(d.observed_rate - d.stored_rate)
    rate_change_impact = round(rate_change_impact, 2)
    # Back-dated periods get reported but never offered as a rate update —
    # the on-file rate may have moved on since, and overwriting it with a
    # months-old rate would quietly undo a raise.
    stale_period = (today - p_stop).days > STALE_PERIOD_DAYS
    unexplained = round(delta - adjustments_total - rate_change_impact, 2)
    if unexplained == 0:
        unexplained = 0.0  # kill the "-0.00" that float math leaves behind

    # 5. Persist the reconciliation result.
    note = (
        f"Hubstaff team_payments for period_stop={p_stop.isoformat()}: "
        f"{len(matching)} records summing ${actual_total:,.2f} vs predicted "
        f"${p_total:,.2f}; delta ${delta:+,.2f}."
    )
    if adjustments:
        note += (f" One-off adjustments ${adjustments_total:,.2f} "
                 f"({len(adjustments)} rows).")
    if drifts:
        note += (" Pay-rate drift: " +
                 "; ".join(
                     f"{d.name} Hubstaff {d.observed_rate}/h vs on-file "
                     f"{'none' if d.stored_rate is None else d.stored_rate}"
                     for d in drifts) +
                 f". Rate-change impact ${rate_change_impact:,.2f}.")
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE goldman.payroll_predictions
            SET reconciled_at = now(),
                actual_amount = %s,
                delta_amount = %s,
                reconciliation_note = %s
            WHERE id = %s
            """,
            (actual_total, delta, note[:1000], pred_id),
        )
    conn.commit()

    # 6. Build the user-facing message — only loud when there IS a gap, or
    #    when a pay rate moved (which is loud even if the money still fits).
    if abs(delta) <= tolerance:
        if not drifts:
            return (
                f"✅ *Reconciliation clean — {reminder.name}*\n"
                f"Period **{p_start.isoformat()} → {p_stop.isoformat()}**\n"
                f"Predicted: **${p_total:,.2f} {p_curr}**\n"
                f"Hubstaff records: **${actual_total:,.2f} {p_curr}** "
                f"across {len(matching)} completed payments\n"
                f"Delta: ${delta:+,.2f} — within ±${tolerance:,.2f} tolerance. "
                f"Nothing to do."
            )
        # Money's fine, but a rate moved — catch it now, not next period.
        lines = [
            f"📈 *Payroll money reconciles, but a rate moved — {reminder.name}*",
            f"Period **{p_start.isoformat()} → {p_stop.isoformat()}**",
            f"Predicted **${p_total:,.2f} {p_curr}**, Hubstaff paid "
            f"**${actual_total:,.2f} {p_curr}** (delta ${delta:+,.2f}, within "
            f"±${tolerance:,.2f}) — nothing missing. But my next prediction "
            f"would be wrong:",
            "",
        ]
        lines.extend(_rate_drift_block(drifts, stale=stale_period))
        if adjustments:
            lines.append("")
            lines.extend(_adjustments_block(adjustments, names))
        return "\n".join(lines)

    # A genuine mismatch: we have completed payments, they just don't add up.
    # ("no payments at all" already returned above as deferred, not as a gap.)
    lines = [
        f"⚠️ *Reconciliation MISMATCH — {reminder.name}*",
        f"Period **{p_start.isoformat()} → {p_stop.isoformat()}**",
        f"Predicted: **${p_total:,.2f} {p_curr}**",
        f"Hubstaff records: **${actual_total:,.2f} {p_curr}** "
        f"({len(matching)} completed payments)",
        f"Delta: **${delta:+,.2f}** — outside ±${tolerance:,.2f} tolerance.",
    ]
    if pending:
        lines.append(
            f"_Plus ${sum(p['amount'] for p in pending):,.2f} across "
            f"{len(pending)} payment(s) not yet marked complete — not "
            f"counted above._"
        )

    # Attribute the gap before dumping numbers on Liran.
    if drifts or adjustments:
        lines.append("")
        lines.append("*Where the gap comes from:*")
        if drifts:
            lines.append(f"  • Pay-rate changes: **${rate_change_impact:+,.2f}**")
        if adjustments:
            lines.append(f"  • One-off bonuses / adjustments: "
                         f"**${adjustments_total:+,.2f}**")
        lines.append(f"  • Still unexplained: **${unexplained:,.2f}**")
    if drifts:
        lines.append("")
        lines.extend(_rate_drift_block(drifts, stale=stale_period))
    if adjustments:
        lines.append("")
        lines.extend(_adjustments_block(adjustments, names))

    lines.append("")
    lines.append("Per-VA breakdown:")
    rows = sorted(predicted_by_user.values(),
                   key=lambda r: -abs(r["actual"] - r["predicted"]))
    for r in rows[:15]:
        d = r["actual"] - r["predicted"]
        flag = "✅" if abs(d) <= 1 else "⚠️"
        lines.append(
            f"  {flag} {r['name']:28} predicted ${r['predicted']:>8,.2f}  "
            f"actual ${r['actual']:>8,.2f}  delta ${d:+,.2f}"
        )
    lines.append("")
    if abs(unexplained) <= tolerance and (drifts or adjustments):
        lines.append("The rate changes and one-off payments above account for "
                     "the whole gap — no missing money.")
    else:
        lines.append("Please investigate. Common causes: a VA missed payment, "
                      "rate changed mid-period, FX adjustment on the Wise "
                      "transfer.")
    return "\n".join(lines)


# ---- generic_note_reminder -----------------------------------------------

def action_generic_note(conn, reminder, today: date) -> str:
    """Just remind Liran of the configured text."""
    note = (reminder.action_params or {}).get("note") or reminder.name
    return f"🔔 *Reminder — {reminder.name}*\n{note}"


# ---- saas_invoice_filing --------------------------------------------------

def action_saas_invoice_filing(conn, reminder, today: date) -> str:
    """File last month's SaaS subscription invoice PDFs from Liran's personal
    Gmail into Drive under AMZ-Expert Global Limited / <Year> / <Month>.

    Fires on the 2nd; searches from the 1st of the *previous* month through now
    so the just-closed month is captured. Idempotent — already-filed PDFs are
    skipped, so re-runs and overlapping windows are safe.
    """
    import os
    from goldman.gmail.client import build_personal_service, GoldmanGmailConfigError
    from goldman.drive.client import GoogleDriveClient, DriveConfigError
    from goldman.invoices.filing import file_invoices

    root = os.getenv("GOLDMAN_DRIVE_ROOT_FOLDER_ID", "")
    if not root:
        return "⚠️ *SaaS invoice filing skipped* — GOLDMAN_DRIVE_ROOT_FOLDER_ID not set."

    # First day of the previous calendar month.
    first_this = today.replace(day=1)
    prev_last = first_this - timedelta(days=1)
    after = prev_last.replace(day=1).strftime("%Y/%m/%d")

    try:
        gmail = build_personal_service()
        drive = GoogleDriveClient()
    except (GoldmanGmailConfigError, DriveConfigError) as e:
        return f"⚠️ *SaaS invoice filing skipped* — {e}"

    try:
        report = file_invoices(gmail, drive, root, after=after)
    except Exception as e:  # never let one bad run kill the whole tick
        return f"⚠️ *SaaS invoice filing failed* — {e}"

    uploaded = report["uploaded"]
    if not uploaded:
        return (f"🧾 *SaaS invoice filing* — checked since {after}, "
                f"nothing new to file ({report['discovered']} already on record).")
    lines = "\n".join(f"• {u}" for u in uploaded)
    return (f"🧾 *SaaS invoices filed* — {len(uploaded)} new PDF(s) into "
            f"AMZ-Expert Global Limited:\n{lines}")


ACTIONS = {
    "payroll_reminder":       action_payroll_reminder,
    "payroll_reconciliation": action_payroll_reconciliation,
    "generic_note":           action_generic_note,
    "saas_invoice_filing":    action_saas_invoice_filing,
}


def run_action(conn, reminder, today: date) -> str:
    handler = ACTIONS.get(reminder.action)
    if not handler:
        return f"⚠️ Unknown reminder action {reminder.action!r}."
    return handler(conn, reminder, today)
