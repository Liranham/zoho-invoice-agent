"""Goldman tool registry.

TOOL_SCHEMAS define what Claude can call. execute_tool dispatches and
returns a text result Claude can read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from goldman.decisions import decision_timeline
from goldman_db.entities import EntityRepository
from goldman.keyword_recall import keyword_recall


TOOL_SCHEMAS = [
    {
        "name": "recall",
        "description": "Search Goldman's memory (facts + uploaded documents) for relevant context. Use when the user asks about prior decisions, advice, contract clauses, EIN/BR numbers, addresses, or anything that might live in an uploaded document. By default searches BOTH entities; pass entity='amzg' or entity='seo' only when you want to scope to one company.",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "The query in natural language."},
                "entity": {"type": "string", "enum": ["amzg", "seo", "all"],
                            "description": "Which entity to scope to. Default 'all' = search across both companies.",
                            "default": "all"},
                "top_n": {"type": "integer", "default": 8},
            },
            "required": ["question"],
        },
    },
    {
        "name": "who",
        "description": "Print Goldman's company brain: every entity with tax registrations, bank accounts, top clients/vendors. Use when the user asks about the company structure.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "remember_fact",
        "description": "Record a structured fact about an entity (target/preference/constraint/commitment/event/decision/note).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["target", "preference", "constraint",
                             "commitment", "event", "decision", "note"],
                },
                "text": {"type": "string"},
            },
            "required": ["kind", "text"],
        },
    },
    {
        "name": "list_invoices",
        "description": "List recent client invoices for the current entity in Zoho Books.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string",
                            "enum": ["draft", "sent", "paid", "overdue"]},
                "limit": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "list_pending_confirmations",
        "description": "List bills waiting for the user's confirmation.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "switch_entity",
        "description": "Change the user's current focus to another entity (amzg/seo).",
        "input_schema": {
            "type": "object",
            "properties": {"slug": {"type": "string"}},
            "required": ["slug"],
        },
    },
    {
        "name": "recall_decisions",
        "description": "Return a chronological timeline of decision-kind facts whose text mentions the given topic. Use this when the user asks 'what did we decide about X' or anything implying a structured decision history. Returns most recent first.",
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Topic substring; case-insensitive match against the fact text."},
                "entity": {"type": "string", "description": "Optional entity slug (amzg/seo) to restrict the search. Omit for cross-entity."},
            },
            "required": ["topic"],
        },
    },
    # ---- Phase 8: Gmail ----
    {
        "name": "search_emails",
        "description": "Search Liran's Gmail. Use Gmail search syntax: 'from:foo@bar.com subject:invoice after:2026/01/01'. Returns up to N message summaries.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_email_thread",
        "description": "Open a Gmail thread end-to-end. Use after search_emails when you need the full body of a conversation.",
        "input_schema": {
            "type": "object",
            "properties": {"thread_id": {"type": "string"}},
            "required": ["thread_id"],
        },
    },
    {
        "name": "draft_email",
        "description": "Create a DRAFT in Liran's Gmail (he sends it himself). Use for proposed replies, payment reminders, vendor outreach. Pass thread_id to make it a reply, omit for a new email.",
        "input_schema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "thread_id": {"type": "string", "description": "Optional — for reply drafts."},
                "in_reply_to_message_id": {"type": "string", "description": "Optional — for proper threading."},
            },
            "required": ["to", "subject", "body"],
        },
    },
    # ---- Phase 8: Drive ----
    {
        "name": "list_drive_folder",
        "description": "List files + subfolders directly under a Drive folder Goldman knows about. Default: lists the configured root (GOLDMAN_DRIVE_ROOT_FOLDER_ID). Pass folder_id to dive into a subfolder.",
        "input_schema": {
            "type": "object",
            "properties": {
                "folder_id": {"type": "string", "description": "Optional. Omit to list the root."},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "read_drive_file",
        "description": (
            "Read the contents of any Drive file Liran can access. Returns "
            "text for text files, the full text of Google Docs, and cell "
            "values for Google Sheets. For a Google Sheet, pass `tab` to read "
            "a specific worksheet/tab by name; omit `tab` to list the tab "
            "names plus the first tab's contents. For other binary files, "
            "returns metadata + the webViewLink."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "file_id": {"type": "string"},
                "tab": {
                    "type": "string",
                    "description": "Google Sheets only: the tab/worksheet name to read.",
                },
            },
            "required": ["file_id"],
        },
    },
    {
        "name": "ensure_drive_folder",
        "description": (
            "Find-or-create a nested folder path under an entity's Drive backup "
            "folder (e.g. year/month), creating any missing segments. Use this "
            "instead of telling Liran to create the folder himself — you have "
            "the same folder-creation capability the automatic file-filing "
            "pipeline uses, just not a way to upload a file's bytes from chat. "
            "HARD MAPPING: amzg=AMZ-Expert Global (HK), seo=Pacific Edge (US)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "path_segments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Segments under the entity's root folder, in order, e.g. ['2026', 'July'].",
                },
            },
            "required": ["entity", "path_segments"],
        },
    },
    # ---- Phase 8/9: Zoho Books (per-entity, guardrailed) ----
    # HARD MAPPING — applied to every Zoho tool below:
    #   amzg = AMZ-Expert Global Limited (HK)     — Zoho org 876247837
    #   seo  = Pacific Edge Outsourcing LLC (US)  — Zoho org 914942331
    # Never confuse these. If a request doesn't unambiguously name the
    # company, REFUSE and ask which one. All writes require confirmed:true.
    {
        "name": "create_invoice",
        "description": (
            "Create a new invoice in Zoho Books. "
            "HARD MAPPING: amzg=AMZ-Expert Global Limited (HK, org 876247837), "
            "seo=Pacific Edge Outsourcing LLC (US Wyoming, org 914942331). "
            "Single line: pass amount (+ optional description). Multi-line: pass "
            "line_items (a list). WRITE OPERATION — first call returns a "
            "confirmation prompt; call again with confirmed:true to actually "
            "execute. NEVER pass confirmed:true on the first attempt; require "
            "explicit user 'yes'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "customer_id": {"type": "string"},
                "amount": {"type": "number", "description": "Single-line total. Ignored when line_items is given."},
                "description": {"type": "string"},
                "line_items": {
                    "type": "array",
                    "description": (
                        "Optional multi-line invoice. Each element: "
                        "{description, rate, quantity (default 1), and optionally "
                        "name, item_id, account_id}. Overrides amount/description."
                    ),
                    "items": {"type": "object"},
                },
                "notes": {"type": "string", "description": "Optional invoice notes/statement."},
                "date": {"type": "string", "description": "YYYY-MM-DD. Defaults to today."},
                "item_id": {"type": "string"},
                "confirmed": {"type": "boolean", "default": False,
                              "description": "Only set true AFTER showing the confirmation prompt to the user and getting their explicit 'yes'."},
            },
            "required": ["entity", "customer_id"],
        },
    },
    {
        "name": "mark_invoice_paid",
        "description": (
            "Record a customer payment against a Zoho Books invoice, marking it "
            "PAID. HARD MAPPING: amzg=AMZ-Expert Global (HK), seo=Pacific Edge "
            "(US). WRITE OPERATION — first call returns a confirmation prompt; "
            "call again with confirmed:true. Defaults to paying the full "
            "outstanding balance."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "invoice_id": {"type": "string"},
                "account_id": {"type": "string", "description": "Deposit/'paid through' bank or cash account id."},
                "amount": {"type": "number", "description": "Defaults to the invoice's full outstanding balance."},
                "date": {"type": "string", "description": "YYYY-MM-DD payment date. Defaults to today."},
                "payment_mode": {"type": "string", "description": "e.g. Cash, banktransfer. Default banktransfer."},
                "reference_number": {"type": "string"},
                "customer_id": {"type": "string", "description": "Optional; looked up from the invoice if omitted."},
                "confirmed": {"type": "boolean", "default": False},
            },
            "required": ["entity", "invoice_id", "account_id"],
        },
    },
    {
        "name": "notify_liran",
        "description": (
            "Tell Liran something AS GOLDMAN: the notice appears in Goldman's "
            "chat in Liran's Crew panel (not Telegram) and is recorded in "
            "Goldman's conversation memory, so a later reply ('send it', 'yes', "
            "'send the Gilad invoice') is understood in context. Optionally pin "
            "the conversation to a company via `entity` (seo/amzg) so the "
            "follow-up resolves to the right Zoho org. ALWAYS use this for "
            "autonomous/scheduled updates Liran might reply to."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The message to send to Liran."},
                "entity": {"type": "string", "enum": ["amzg", "seo"],
                            "description": "Optional. Pins the Telegram session to this company so a follow-up resolves correctly."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "list_customers",
        "description": (
            "List Zoho Books customers. HARD MAPPING: amzg=AMZ-Expert Global "
            "Limited (HK), seo=Pacific Edge Outsourcing LLC (US). Read-only; "
            "no confirmation needed. Result is stamped with [ENTITY:…]."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["entity"],
        },
    },
    {
        "name": "list_vendors",
        "description": (
            "List Zoho Books vendors (contact_type=vendor). HARD MAPPING: "
            "amzg=AMZ-Expert Global Limited (HK), seo=Pacific Edge Outsourcing "
            "LLC (US). Read-only; no confirmation needed. Result is stamped "
            "with [ENTITY:…]. Use this before guessing whether a vendor "
            "already exists — create_expense with vendor_name does this "
            "automatically, but this tool is here for a direct look."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["entity"],
        },
    },
    {
        "name": "create_customer",
        "description": (
            "Add a new customer in Zoho Books. HARD MAPPING: amzg=AMZ-Expert "
            "Global (HK), seo=Pacific Edge (US). WRITE OPERATION — first call "
            "returns a confirmation prompt; call again with confirmed:true."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "name": {"type": "string"},
                "company": {"type": "string"},
                "email": {"type": "string"},
                "phone": {"type": "string"},
                "confirmed": {"type": "boolean", "default": False},
            },
            "required": ["entity", "name"],
        },
    },
    {
        "name": "create_expense",
        "description": (
            "Record a bill/expense in Zoho Books. HARD MAPPING: amzg=AMZ-Expert "
            "Global (HK), seo=Pacific Edge (US). Pass vendor_id if you already "
            "know it. Otherwise pass vendor_name: if it matches an existing "
            "vendor exactly, that vendor is used silently; if it's similar to "
            "an existing vendor, you'll be asked to pick 'existing' or 'new' "
            "via vendor_choice (re-issue the call with that + confirmed:true); "
            "if nothing similar exists, a new vendor is created automatically. "
            "WRITE OPERATION — first call returns a confirmation prompt; call "
            "again with confirmed:true to actually execute. NEVER pass "
            "confirmed:true on the first attempt; require explicit user 'yes'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "amount": {"type": "number"},
                "currency": {"type": "string", "default": "USD"},
                "date": {"type": "string"},
                "vendor_id": {"type": "string"},
                "vendor_name": {
                    "type": "string",
                    "description": "Alternative to vendor_id — Goldman resolves or creates it.",
                },
                "vendor_choice": {
                    "type": "string", "enum": ["existing", "new"],
                    "description": "Only needed after Goldman flags a similar existing vendor.",
                },
                "description": {"type": "string"},
                "account_id": {"type": "string"},
                "confirmed": {"type": "boolean", "default": False},
            },
            "required": ["entity", "amount"],
        },
    },
    {
        "name": "send_invoice",
        "description": (
            "Email an existing Zoho invoice to its customer. IRREVERSIBLE — "
            "customer receives the email. HARD MAPPING: amzg=AMZ-Expert "
            "Global (HK), seo=Pacific Edge (US). WRITE OPERATION — first "
            "call returns a confirmation prompt; call again with confirmed:true."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo"]},
                "invoice_id": {"type": "string"},
                "confirmed": {"type": "boolean", "default": False},
            },
            "required": ["entity", "invoice_id"],
        },
    },
    {
        "name": "zoho_audit_trail",
        "description": (
            "Show Goldman's Zoho audit log — every Zoho call (executed and "
            "blocked) in reverse chronological order. Use whenever the user "
            "asks 'what did you do in Zoho', 'show me the audit trail', "
            "'have you touched the wrong company', or any question about "
            "Goldman's Zoho activity history. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "enum": ["amzg", "seo", "all"],
                            "default": "all"},
                "status": {"type": "string",
                            "enum": ["all", "executed", "blocked_unconfirmed",
                                     "blocked_ambiguous", "blocked_no_creds", "error"],
                            "default": "all"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    # ---- Phase 10: Hubstaff (Pacific Edge contractor payroll) ----
    # Hubstaff API doesn't expose per-member pay rates on the standard
    # read scope, so Goldman keeps them in goldman.hubstaff_member_rates.
    # Liran says 'Set Raquel Uy's rate to $7.50/hour' → set_member_rate
    # writes a row. Then payroll_summary reads the rates + tracked hours
    # to compute the period's payout.
    {
        "name": "list_team_members",
        "description": (
            "List Pacific Edge contractors from Hubstaff. Returns each "
            "member's Hubstaff user ID, name, role, status, and the rate "
            "Goldman has on file (if any). Use when the user asks 'who's on "
            "the team', 'what contractors do I have', 'who's tracking time'."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "hours_worked",
        "description": (
            "Tracked hours per contractor for a date range. Returns a table "
            "of {user, total_hours, billable_hours}. Use when the user asks "
            "'how many hours did the team work this week / last month / in "
            "May 2026', 'who worked the most / least', or any time-tracking "
            "question. Date format: YYYY-MM-DD, inclusive."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "YYYY-MM-DD"},
                "stop":  {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["start", "stop"],
        },
    },
    {
        "name": "set_member_rate",
        "description": (
            "Save a contractor's pay rate to Goldman's memory so payroll "
            "can be computed. Hubstaff doesn't expose rates over the API, "
            "so this is how Liran tells Goldman 'Raquel's rate is $7.50/h'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "hubstaff_user_id": {"type": "integer"},
                "full_name": {"type": "string"},
                "rate_amount": {"type": "number"},
                "rate_currency": {"type": "string", "default": "USD"},
                "rate_unit": {"type": "string",
                              "enum": ["hour", "day", "week", "month", "half_month"],
                              "default": "hour"},
                "notes": {"type": "string"},
            },
            "required": ["hubstaff_user_id", "full_name", "rate_amount"],
        },
    },
    {
        "name": "payroll_summary",
        "description": (
            "Compute payroll for a date range: hours × per-member rate per "
            "contractor + grand total. Surfaces contractors who don't have "
            "a rate on file (need set_member_rate first). Use for 'what's "
            "this week's payroll', 'how much do I owe the team for May', "
            "'draft the Wise payment list'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "YYYY-MM-DD"},
                "stop":  {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["start", "stop"],
        },
    },
    {
        "name": "payroll_anomalies",
        "description": (
            "Compare a contractor's hours for the current period against "
            "their recent baseline. Flags people significantly above or "
            "below their average (potential overtime, illness, or under-"
            "reporting). Use for 'anything unusual this week', 'who worked "
            "way more than normal', proactive payroll review."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "YYYY-MM-DD"},
                "stop":  {"type": "string", "description": "YYYY-MM-DD"},
                "baseline_weeks": {"type": "integer", "default": 4,
                                   "description": "How many recent weeks form the baseline (default 4)."},
                "threshold_pct":  {"type": "number", "default": 25.0,
                                   "description": "Flag deltas above this % off baseline."},
            },
            "required": ["start", "stop"],
        },
    },
    # ---- Phase 11: Real scheduled reminders (NOT memory-only) ----
    # CRITICAL: saving a 'commitment' fact via remember_fact does NOT cause
    # anything to happen. To actually have Goldman DM Liran on a schedule,
    # the set_reminder tool below MUST be called. Without it, no proactive
    # delivery will ever occur.
    {
        "name": "set_reminder",
        "description": (
            "Schedule a REAL recurring reminder that the daily 09:00 cron "
            "will deliver via Telegram. Use whenever Liran says 'remind me "
            "every X', 'send me a reminder on the Yth', etc. "
            "ALWAYS use this — not remember_fact — for any recurring "
            "obligation. After calling, the reply confirms the next-due "
            "date so Liran can trust the schedule.\n\n"
            "For payroll reminders covering twice-monthly Pacific Edge "
            "pay periods, use action='payroll_reminder' — the handler "
            "auto-computes the right Hubstaff period from today's date "
            "and includes the full payroll summary in the DM."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "days_of_month": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 1, "maximum": 31},
                    "description": "e.g. [4, 19] for the 4th and 19th of each month",
                },
                "action": {
                    "type": "string",
                    "enum": ["payroll_reminder", "payroll_reconciliation", "generic_note"],
                    "default": "generic_note",
                },
                "entity_slug": {"type": "string", "enum": ["amzg", "seo"]},
                "channel_id": {"type": "string",
                                "description": "Telegram chat id — defaults to the current chat if calling from Telegram."},
                "action_params": {
                    "type": "object",
                    "description": "For generic_note: {\"note\": \"...\"}. For payroll_reminder: empty.",
                },
            },
            "required": ["name", "days_of_month"],
        },
    },
    {
        "name": "list_reminders",
        "description": "List Goldman's scheduled reminders. Active rows show next-due date and last-fired timestamp.",
        "input_schema": {
            "type": "object",
            "properties": {
                "active_only": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "disable_reminder",
        "description": "Disable a scheduled reminder by name.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "fire_reminder_now",
        "description": (
            "Manually fire a scheduled reminder right now (delivery test). "
            "Useful to verify the message format + Telegram delivery without "
            "waiting for the next scheduled day."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    # ---- Phase 13: Wise (Pacific Edge cash + payments — read-only) ----
    # The Wise integration is intentionally READ ONLY. The Personal Token
    # has access to read endpoints + create unfunded transfer shells, but
    # the SCA private key required to actually move money was deliberately
    # NEVER uploaded. Funding/debit endpoints will fail at Wise's side.
    {
        "name": "wise_balances",
        "description": (
            "Current Wise balances across every currency for the Pacific "
            "Edge business profile. Returns one row per currency: amount, "
            "reserved, available. Use for 'how much USD/EUR/etc do we have', "
            "'show me my Wise balance', cash-runway questions."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "wise_transactions",
        "description": (
            "List Wise transfers (in/out) over a date range. Filterable by "
            "status (outgoing_payment_sent, funds_converted, etc.). Use for "
            "'show me last month's outflows', 'what did Wise send for "
            "payroll on the 23rd', 'list all transfers to Raquel in 2026'. "
            "Dates accept either YYYY-MM-DD or full ISO-8601."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start":  {"type": "string", "description": "YYYY-MM-DD"},
                "stop":   {"type": "string", "description": "YYYY-MM-DD"},
                "status": {"type": "string", "description": "Optional Wise status filter."},
                "limit":  {"type": "integer", "default": 50},
            },
            "required": ["start", "stop"],
        },
    },
    {
        "name": "wise_recipients",
        "description": (
            "List Wise recipient accounts (everyone you've ever sent money "
            "to). Use for 'who's on my Wise contacts', 'do I have Raquel set "
            "up as a recipient', cross-checking against the Hubstaff team."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 100}},
        },
    },
    {
        "name": "wise_cash_dashboard",
        "description": (
            "One-shot CFO snapshot: every Wise balance + last 14 days of net "
            "flow + count of outgoing transfers + the largest 5 outflows in "
            "that window. Use for 'give me a Wise overview', daily standup-"
            "style summary, runway checks."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "wise_archive_statement",
        "description": (
            "Pull a Wise CSV statement for a balance + month, upload it to "
            "the Pacific Edge / <year> / Statements Drive folder for "
            "accountant prep. Use for monthly close-out: 'archive May 2026 "
            "Wise USD statement', 'file last month's Wise statement'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "balance_id": {"type": "string",
                                "description": "Wise balance ID — see wise_balances output."},
                "currency":   {"type": "string",
                                "description": "e.g. USD. Used in the filename."},
                "start":      {"type": "string",
                                "description": "YYYY-MM-DD start of period."},
                "stop":       {"type": "string",
                                "description": "YYYY-MM-DD end of period."},
            },
            "required": ["balance_id", "currency", "start", "stop"],
        },
    },
    {
        "name": "wise_diagnose",
        "description": (
            "DIAGNOSTIC ONLY — dumps Wise /v1/profiles and probes balance "
            "endpoints so we can debug why wise_balances comes back empty. "
            "Use only when troubleshooting; reveals raw profile metadata."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]


@dataclass
class ToolContext:
    """Everything an executed tool needs."""
    conn: object
    entity_slug: Optional[str]
    chat_id: str
    embedder: object   # EmbeddingClient or None
    bot_session_repo: object


def execute_tool(*, ctx: ToolContext, name: str, arguments: dict) -> str:
    """Run the tool and return a text summary Claude can read."""
    if name == "recall":
        return _recall(ctx, arguments)
    if name == "who":
        return _who(ctx)
    if name == "remember_fact":
        return _remember_fact(ctx, arguments)
    if name == "list_invoices":
        return _list_invoices(ctx, arguments)
    if name == "list_pending_confirmations":
        return _list_pending(ctx)
    if name == "switch_entity":
        return _switch_entity(ctx, arguments)
    if name == "recall_decisions":
        return _recall_decisions(ctx, arguments)
    # Phase 8: Gmail
    if name == "search_emails":
        return _search_emails(ctx, arguments)
    if name == "read_email_thread":
        return _read_email_thread(ctx, arguments)
    if name == "draft_email":
        return _draft_email(ctx, arguments)
    # Phase 8: Drive
    if name == "list_drive_folder":
        return _list_drive_folder(ctx, arguments)
    if name == "read_drive_file":
        return _read_drive_file(ctx, arguments)
    if name == "ensure_drive_folder":
        return _ensure_drive_folder(ctx, arguments)
    # Phase 8: Zoho
    if name == "create_invoice":
        return _create_invoice(ctx, arguments)
    if name == "list_customers":
        return _list_customers(ctx, arguments)
    if name == "list_vendors":
        return _list_vendors(ctx, arguments)
    if name == "create_customer":
        return _create_customer(ctx, arguments)
    if name == "create_expense":
        return _create_expense(ctx, arguments)
    if name == "send_invoice":
        return _send_invoice(ctx, arguments)
    if name == "mark_invoice_paid":
        return _mark_invoice_paid(ctx, arguments)
    if name == "notify_liran":
        return _notify_liran(ctx, arguments)
    if name == "zoho_audit_trail":
        return _zoho_audit_trail(ctx, arguments)
    # Phase 10: Hubstaff
    if name == "list_team_members":
        return _hubstaff_list_members(ctx, arguments)
    if name == "hours_worked":
        return _hubstaff_hours_worked(ctx, arguments)
    if name == "set_member_rate":
        return _hubstaff_set_rate(ctx, arguments)
    if name == "payroll_summary":
        return _hubstaff_payroll_summary(ctx, arguments)
    if name == "payroll_anomalies":
        return _hubstaff_payroll_anomalies(ctx, arguments)
    # Phase 11: scheduled reminders
    if name == "set_reminder":
        return _set_reminder(ctx, arguments)
    if name == "list_reminders":
        return _list_reminders(ctx, arguments)
    if name == "disable_reminder":
        return _disable_reminder(ctx, arguments)
    if name == "fire_reminder_now":
        return _fire_reminder_now(ctx, arguments)
    # Phase 13: Wise (read-only)
    if name == "wise_balances":
        return _wise_balances(ctx, arguments)
    if name == "wise_transactions":
        return _wise_transactions(ctx, arguments)
    if name == "wise_recipients":
        return _wise_recipients(ctx, arguments)
    if name == "wise_cash_dashboard":
        return _wise_cash_dashboard(ctx, arguments)
    if name == "wise_archive_statement":
        return _wise_archive_statement(ctx, arguments)
    if name == "wise_diagnose":
        return _wise_diagnose(ctx, arguments)
    raise ValueError(f"Unknown tool: {name}")


def _recall(ctx, args) -> str:
    question = args["question"]
    top_n = int(args.get("top_n", 8))
    requested_entity = (args.get("entity") or "all").lower()

    entity_id = None
    if requested_entity not in ("all", ""):
        ent = EntityRepository(ctx.conn).get_by_slug(requested_entity)
        if ent:
            entity_id = ent.id

    results = keyword_recall(
        ctx.conn, query_text=question,
        entity_id=entity_id, top_n=top_n,
    )
    if not results:
        return f"No memory entries match: {question!r}."
    lines = [f"Top {len(results)} matches:"]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. [{r.source_type}] score={r.score:.1f} :: {r.excerpt[:200]}")
    return "\n".join(lines)


def _who(ctx) -> str:
    from goldman.who import build_who_view, render_who
    from goldman_db.bank_accounts import BankAccountRepository
    from goldman_db.clients import ClientRepository
    from goldman_db.tax_registrations import TaxRegistrationRepository
    from goldman_db.vendors import VendorRepository

    summaries = build_who_view(
        entities_repo=EntityRepository(ctx.conn),
        tax_repo=TaxRegistrationRepository(ctx.conn),
        bank_repo=BankAccountRepository(ctx.conn),
        clients_repo=ClientRepository(ctx.conn),
        vendors_repo=VendorRepository(ctx.conn),
        conn=ctx.conn,
    )
    return render_who(summaries)


def _remember_fact(ctx, args) -> str:
    from goldman_db.facts import FactRepository

    entity_id = None
    if ctx.entity_slug:
        ent = EntityRepository(ctx.conn).get_by_slug(ctx.entity_slug)
        entity_id = ent.id if ent else None

    new_id = FactRepository(ctx.conn).upsert(
        entity_id=entity_id,
        kind=args["kind"], fact=args["text"],
        source="user_explicit",
    )
    return f"Stored fact {new_id} (kind={args['kind']})."


def _list_invoices(ctx, args) -> str:
    # Phase 9: route through the guardrail so entity is banner-stamped + audited.
    # Take entity from explicit arg first, fall back to session.
    if "entity" not in args and ctx.entity_slug:
        args = {**args, "entity": ctx.entity_slug}

    def work(info):
        from goldman.zoho import invoice_service_for
        svc = invoice_service_for(
            info.slug, entity_repo=EntityRepository(ctx.conn),
        )
        status = args.get("status", "")
        invoices = svc.list_invoices(status=status)
        invoices = invoices[: int(args.get("limit", 10))]
        if not invoices:
            return "No invoices found."
        lines = []
        for inv in invoices:
            lines.append(
                f"{inv.invoice_number} | {inv.status} | {inv.date} | "
                f"{inv.total:.2f} {inv.currency_code} | {inv.customer_name}"
            )
        return "\n".join(lines)
    return _zoho_guardrail("list_invoices", ctx, args, work)


def _list_pending(ctx) -> str:
    from goldman_db.pending_confirmations import PendingConfirmationRepository
    rows = PendingConfirmationRepository(ctx.conn).list_open(limit=20)
    if not rows:
        return "No pending confirmations."
    return "\n".join(f"- {r.prompt}" for r in rows)


def _switch_entity(ctx, args) -> str:
    slug = args["slug"].lower()
    ent = EntityRepository(ctx.conn).get_by_slug(slug)
    if not ent:
        return f"Unknown entity slug: {slug}."
    ctx.bot_session_repo.set_current_entity(
        "telegram", ctx.chat_id, slug,
    )
    ctx.entity_slug = slug
    return f"Switched to {ent.legal_name} ({slug})."


def _recall_decisions(ctx, args) -> str:
    topic = args["topic"].strip()
    entity_slug = args.get("entity") or ctx.entity_slug
    try:
        results = decision_timeline(
            conn=ctx.conn, topic=topic, entity_slug=entity_slug,
        )
    except ValueError as e:
        return f"Cannot run recall_decisions: {e}"

    if not results:
        scope = f" for {entity_slug}" if entity_slug else ""
        return f"No prior decisions{scope} matching {topic!r}."

    header = f"Decision timeline for {topic!r}:"
    lines = [header]
    for r in results:
        date_part = (r["created_at"] or "")[:10] or "(unknown date)"
        ent_part = f" ({r['entity_slug']})" if r["entity_slug"] else ""
        lines.append(f"  {date_part}: {r['fact']}{ent_part}")
    return "\n".join(lines)


# =====================================================================
# Phase 8 — Gmail / Drive / Zoho agent tools
# =====================================================================

def _gmail_client():
    from goldman.gmail.client import GoldmanGmailClient
    return GoldmanGmailClient()


def _search_emails(ctx, args) -> str:
    query = (args.get("query") or "").strip()
    if not query:
        return "search_emails error: empty query."
    limit = int(args.get("limit", 10))
    try:
        results = _gmail_client().search(query=query, limit=limit)
    except Exception as e:
        return f"Gmail unavailable: {e}"
    if not results:
        return f"No emails matched {query!r}."
    lines = [f"Top {len(results)} matches:"]
    for i, m in enumerate(results, 1):
        lines.append(
            f"{i}. [{m['date']}] {m['from']} — {m['subject']}\n"
            f"   thread_id={m['thread_id']}  preview: {m['snippet'][:140]}"
        )
    return "\n".join(lines)


def _read_email_thread(ctx, args) -> str:
    tid = (args.get("thread_id") or "").strip()
    if not tid:
        return "read_email_thread error: thread_id required."
    try:
        thread = _gmail_client().get_thread(thread_id=tid)
    except Exception as e:
        return f"Gmail unavailable: {e}"
    lines = [f"Thread {tid}:"]
    for m in thread["messages"]:
        body = m.get("body_text", "")[:1500]
        lines.append(
            f"\n--- {m['date']} | {m['from']} --- subject: {m['subject']}\n{body}"
        )
    return "\n".join(lines)


def _draft_email(ctx, args) -> str:
    to = (args.get("to") or "").strip()
    subject = (args.get("subject") or "").strip()
    body = args.get("body") or ""
    if not to or not subject or not body:
        return "draft_email error: to, subject, body all required."
    try:
        result = _gmail_client().create_draft_reply(
            thread_id=args.get("thread_id") or "",
            to=to, subject=subject, body=body,
            in_reply_to_message_id=args.get("in_reply_to_message_id"),
        )
    except Exception as e:
        return f"Gmail unavailable: {e}"
    return (
        f"Draft created. Open Gmail → Drafts to review + send.\n"
        f"  draft_id: {result['draft_id']}\n"
        f"  message_id: {result.get('message_id')}\n"
        f"  thread_id: {result.get('thread_id')}"
    )


# --- Drive ---

def _drive_client():
    import os
    from goldman.drive.client import GoogleDriveClient
    return GoogleDriveClient(), os.getenv("GOLDMAN_DRIVE_ROOT_FOLDER_ID", "")


def _list_drive_folder(ctx, args) -> str:
    folder_id = (args.get("folder_id") or "").strip()
    limit = int(args.get("limit", 50))
    try:
        client, root = _drive_client()
        target = folder_id or root
        if not target:
            return "Drive unavailable: no folder_id and no root folder configured."
        files = client.list_children(parent_id=target, limit=limit)
    except Exception as e:
        return f"Drive unavailable: {e}"
    if not files:
        return "(empty folder)"
    lines = [f"{len(files)} item(s):"]
    for f in files:
        icon = "📁" if f.get("mimeType") == "application/vnd.google-apps.folder" else "📄"
        size = f" ({int(f['size']):,}b)" if f.get("size") else ""
        lines.append(f"  {icon} {f['name']}{size}  id={f['id']}")
    return "\n".join(lines)


def _read_drive_file(ctx, args) -> str:
    file_id = (args.get("file_id") or "").strip()
    tab = (args.get("tab") or "").strip()
    if not file_id:
        return "read_drive_file error: file_id required."
    try:
        client, _ = _drive_client()
        meta = client.get_file_metadata(file_id=file_id)
        mime = meta.get("mimeType", "")
        name = meta.get("name", file_id)
        if mime == "application/vnd.google-apps.folder":
            return f"That is a folder, not a file. Use list_drive_folder with folder_id={file_id}."
        # Google Sheets: read cell values via the Sheets API.
        if mime == "application/vnd.google-apps.spreadsheet":
            return _read_google_sheet(client, file_id, name, tab)
        # Google Docs / Slides: export as plain text.
        if mime in ("application/vnd.google-apps.document",
                    "application/vnd.google-apps.presentation"):
            text = client.export_text(file_id=file_id, mime="text/plain")
            return f"{name} (Google {mime.rsplit('.', 1)[-1]}):\n{text[:6000]}"
        # Text-shaped files: download + decode.
        TEXTY = ("text/", "application/json", "application/xml")
        if mime.startswith(TEXTY) or any(mime.startswith(t) for t in TEXTY):
            data = client.download_file_bytes(file_id=file_id)
            return f"{name} ({mime}):\n{data.decode('utf-8', errors='replace')[:4000]}"
        # Binary — return metadata + view link.
        return (
            f"{name} — {mime}\n"
            f"Size: {meta.get('size', 'unknown')} bytes\n"
            f"Modified: {meta.get('modifiedTime', '?')}\n"
            f"Open: {meta.get('webViewLink', '(no link)')}"
        )
    except Exception as e:
        return f"Drive unavailable: {e}"


def _ensure_drive_folder(ctx, args) -> str:
    entity_slug = (args.get("entity") or "").strip().lower()
    segments = [s for s in (args.get("path_segments") or []) if s]
    if not entity_slug or not segments:
        return "ensure_drive_folder error: entity and path_segments are required."
    ent = EntityRepository(ctx.conn).get_by_slug(entity_slug)
    if not ent or not ent.legal_name:
        return f"ensure_drive_folder error: unknown entity {entity_slug!r}."
    try:
        from goldman.drive.folders import ensure_path
        client, root = _drive_client()
        folder_id = ensure_path(client, [ent.legal_name, *segments], root_id=root or None)
    except Exception as e:
        return f"Drive unavailable: {e}"
    return (
        f"Folder ready: {ent.legal_name} / {' / '.join(segments)} "
        f"(folder_id={folder_id})."
    )


def _format_sheet_rows(rows) -> str:
    """Render rows as a compact tab-separated grid (capped width)."""
    lines = []
    for row in rows:
        cells = ["" if c is None else str(c) for c in row]
        lines.append("\t".join(cells))
    out = "\n".join(lines)
    return out[:6000]


def _read_google_sheet(client, file_id, name, tab) -> str:
    tabs = client.list_sheet_tabs(file_id=file_id)
    if not tabs:
        return f"{name}: this Google Sheet has no readable tabs."
    if tab:
        # Case-insensitive match so 'june26' finds 'June26'.
        match = next((t for t in tabs if t.strip().lower() == tab.lower()), None)
        if match is None:
            return (
                f"{name}: no tab named '{tab}'. "
                f"Available tabs: {', '.join(tabs)}."
            )
        rows = client.read_sheet_values(file_id=file_id, tab=match)
        if not rows:
            return f"{name} — tab '{match}' is empty."
        return f"{name} — tab '{match}' ({len(rows)} rows):\n{_format_sheet_rows(rows)}"
    # No tab requested: list tabs + show the first one's contents.
    first = tabs[0]
    rows = client.read_sheet_values(file_id=file_id, tab=first)
    body = _format_sheet_rows(rows) if rows else "(empty)"
    return (
        f"{name} — tabs: {', '.join(tabs)}\n"
        f"Showing first tab '{first}' ({len(rows)} rows):\n{body}"
    )


# --- Zoho Books ---

def _zoho_services_for(ctx, entity_slug: str):
    """Return (invoice_svc, contact_svc, item_svc, expense_svc) or raise."""
    from goldman.zoho import (
        invoice_service_for, contact_service_for,
        item_service_for, expense_service_for,
    )
    repo = EntityRepository(ctx.conn)
    inv = invoice_service_for(entity_slug, entity_repo=repo)
    contact = contact_service_for(entity_slug, entity_repo=repo)
    item = item_service_for(entity_slug, entity_repo=repo)
    expense = expense_service_for(entity_slug, entity_repo=repo)
    return inv, contact, item, expense


def _zoho_guardrail(tool_name: str, ctx, args: dict, work):
    """Wrap a Zoho tool with the Phase 9 safety guardrail.

    1. Resolve the entity (refuses if slug missing / unknown / no Zoho).
    2. Block writes that aren't confirmed.
    3. Run the underlying work.
    4. Prefix with the entity banner.
    5. Audit log every call (executed or blocked).
    """
    from goldman.zoho_safety import (
        resolve_entity, banner, needs_confirmation,
        confirmation_prompt, log_audit, log_blocked_no_entity,
        UnknownEntityError,
    )
    channel_id = getattr(ctx, "chat_id", "") or ""
    try:
        info = resolve_entity(ctx.conn, args.get("entity") or "")
    except UnknownEntityError as e:
        log_blocked_no_entity(
            ctx.conn, tool_name=tool_name, arguments=args,
            reason=str(e), channel_id=channel_id,
        )
        return (
            f"⚠️  Zoho call refused — {e}.\n"
            f"Specify exactly which company: 'amzg' = AMZ-Expert Global "
            f"Limited (HK), 'seo' = Pacific Edge Outsourcing LLC (US, WY)."
        )

    if needs_confirmation(tool_name, args):
        prompt = confirmation_prompt(info, tool_name, args)
        log_audit(
            ctx.conn, info=info, tool_name=tool_name, arguments=args,
            status="blocked_unconfirmed",
            result_summary="awaiting confirmation",
            channel_id=channel_id,
        )
        return prompt

    try:
        body = work(info)
        log_audit(
            ctx.conn, info=info, tool_name=tool_name, arguments=args,
            status="executed", result_summary=body[:500],
            channel_id=channel_id,
        )
        return f"{banner(info)}\n{body}"
    except Exception as e:
        msg = f"Zoho {tool_name} failed: {e}"
        log_audit(
            ctx.conn, info=info, tool_name=tool_name, arguments=args,
            status="error", result_summary=str(e)[:500],
            channel_id=channel_id,
        )
        return f"{banner(info)}\n{msg}"


def _create_invoice(ctx, args) -> str:
    customer_id = args.get("customer_id")
    amount = args.get("amount")
    raw_line_items = args.get("line_items")
    if not customer_id:
        return "create_invoice error: customer_id is required."
    if not raw_line_items and amount is None:
        return "create_invoice error: provide either line_items or amount."

    def work(info):
        inv_svc, _, _, _ = _zoho_services_for(ctx, info.slug)
        if raw_line_items:
            line_items = []
            for li in raw_line_items:
                rate = li.get("rate", li.get("amount"))
                item = {
                    "rate": float(rate if rate is not None else 0),
                    "quantity": float(li.get("quantity", 1)),
                    "description": li.get("description") or li.get("name") or "",
                }
                if li.get("name"):
                    item["name"] = li["name"]
                if li.get("item_id"):
                    item["item_id"] = li["item_id"]
                if li.get("account_id"):
                    item["account_id"] = li["account_id"]
                line_items.append(item)
        else:
            line_items = [{
                "rate": float(amount), "quantity": 1,
                "description": args.get("description") or "",
            }]
            if args.get("item_id"):
                line_items[0]["item_id"] = args["item_id"]
        invoice = inv_svc.create_invoice(
            customer_id=customer_id,
            line_items=line_items,
            date=args.get("date", ""),
            notes=args.get("notes", ""),
            invoice_number=args.get("invoice_number", ""),
        )
        return (
            f"Created invoice {invoice.invoice_number} for "
            f"{invoice.customer_name} — total {invoice.total} {invoice.currency_code or ''} "
            f"[invoice_id={invoice.invoice_id}]."
        )
    return _zoho_guardrail("create_invoice", ctx, args, work)


def _mark_invoice_paid(ctx, args) -> str:
    invoice_id = args.get("invoice_id")
    if not invoice_id:
        return "mark_invoice_paid error: invoice_id is required."
    account_id = args.get("account_id")
    if not account_id:
        return "mark_invoice_paid error: account_id (the deposit/bank account) is required."

    def work(info):
        inv_svc, _, _, _ = _zoho_services_for(ctx, info.slug)
        resolved_id = _resolve_invoice_id(inv_svc, str(invoice_id))
        if not resolved_id:
            return f"mark_invoice_paid error: no invoice matching {invoice_id!r} found."
        invoice = inv_svc.get_invoice(resolved_id)
        if invoice is None:
            return f"invoice {invoice_id} not found."
        if (invoice.status or "").lower() == "paid" or (invoice.balance or 0) <= 0:
            return (
                f"Invoice {invoice.invoice_number} is already settled "
                f"(status {invoice.status}, balance {invoice.balance}) — no payment recorded."
            )
        customer_id = args.get("customer_id") or invoice.customer_id
        if not customer_id:
            return "mark_invoice_paid error: could not determine customer_id for the payment."
        amt = args.get("amount")
        amount = float(amt) if amt is not None else float(invoice.balance or invoice.total)
        payment = inv_svc.record_payment(
            invoice_id=resolved_id,
            customer_id=customer_id,
            amount=amount,
            account_id=account_id,
            date=args.get("date", ""),
            payment_mode=args.get("payment_mode", "banktransfer"),
            reference_number=args.get("reference_number", ""),
        )
        return (
            f"Recorded {amount} {invoice.currency_code or ''} payment against "
            f"invoice {invoice.invoice_number} → marked paid "
            f"(payment_id {payment.get('payment_id')})."
        )
    return _zoho_guardrail("mark_invoice_paid", ctx, args, work)


# The Crew panel's conversation with Goldman: ask_goldman calls from the panel
# use channel "crew", so notices recorded in this session are part of the same
# thread and a reply in the panel keeps the context.
CREW_FRONT_DOOR = "claude_code"
CREW_CHANNEL = "claude-ai-crew"
# Notices share the panel's thread (front door claude_code) so replies keep the
# context; this tag at the start of the text tells them apart from Goldman's
# answers. The database only allows its existing front doors.
CREW_NOTICE_TAG = "[notice] "


def crew_session_id(now=None) -> str:
    from datetime import datetime
    return f"{CREW_FRONT_DOOR}-{CREW_CHANNEL}-{(now or datetime.utcnow()):%Y%m%d}"


def _notify_liran_in_crew(ctx, text: str, entity) -> str:
    """Record a notice for Liran's Crew panel: the panel collects it with the
    crew_notices tool and shows it in Goldman's chat."""
    from goldman_db.bot_sessions import BotSessionRepository
    from goldman_db.conversation_turns import ConversationTurnRepository
    from goldman_db.entities import EntityRepository

    try:
        bot_sessions = BotSessionRepository(ctx.conn)
        sess = bot_sessions.get_or_create(
            front_door=CREW_FRONT_DOOR, chat_id=CREW_CHANNEL,
            default_entity=(entity or "amzg"), session_id=crew_session_id(),
        )
        if entity:
            bot_sessions.set_current_entity(CREW_FRONT_DOOR, CREW_CHANNEL, entity)
        ent = EntityRepository(ctx.conn).get_by_slug(entity) if entity else None
        ConversationTurnRepository(ctx.conn).insert(
            entity_id=(ent.id if ent else None),
            session_id=sess.session_id,
            front_door=CREW_FRONT_DOOR, role="assistant", text=CREW_NOTICE_TAG + text,
        )
    except Exception as e:
        return f"notify_liran error: could not record the notice for Liran's Crew panel: {e}"
    pin = f" (pinned to {entity})" if entity else ""
    return f"Recorded for Liran: it shows in Goldman's chat in his Crew panel{pin}."


def crew_notices(conn, since_iso: str, limit: int = 20) -> list:
    """Goldman's notices newer than `since_iso`, oldest first, for the Crew panel."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id::text, text, created_at FROM goldman.conversation_turns "
            "WHERE front_door = %s AND role = 'assistant' AND session_id LIKE %s "
            "AND left(text, %s) = %s AND created_at > %s "
            "ORDER BY created_at LIMIT %s",
            (CREW_FRONT_DOOR, f"{CREW_FRONT_DOOR}-{CREW_CHANNEL}-%", len(CREW_NOTICE_TAG), CREW_NOTICE_TAG, since_iso, limit),
        )
        return [
            {"id": r[0], "text": r[1][len(CREW_NOTICE_TAG):], "at": r[2].isoformat()}
            for r in cur.fetchall()
        ]


def _notify_liran(ctx, args) -> str:
    """Send Liran a Telegram message AS GOLDMAN and record it in Goldman's
    conversation memory, so that when Liran replies ('send it', 'yes',
    'send the Gilad invoice') Goldman has the full context of what he just
    told him. Optional `entity` pins the Telegram session to that company
    (seo/amzg) so the follow-up resolves to the right Zoho org instead of the
    amzg default. Use this for any autonomous/scheduled Telegram update that
    Liran might reply to — never post via the raw Bot API for those, or Goldman
    won't remember sending it."""
    text = (args.get("text") or "").strip()
    if not text:
        return "notify_liran error: text is required."
    entity = args.get("entity") or None

    import os

    # Liran's decision (2026-11-30): Goldman's notices live in his chat in the
    # Crew panel, not on Telegram. GOLDMAN_NOTIFY_CHANNEL=telegram brings the
    # old path back.
    if os.getenv("GOLDMAN_NOTIFY_CHANNEL", "crew").lower() != "telegram":
        return _notify_liran_in_crew(ctx, text, entity)

    from datetime import datetime

    token = os.getenv("GOLDMAN_TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("GOLDMAN_TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return ("notify_liran error: GOLDMAN_TELEGRAM_BOT_TOKEN / "
                "GOLDMAN_TELEGRAM_CHAT_ID are not configured.")

    from tg_notify.notifier import TelegramNotifier
    if not TelegramNotifier(token, chat_id).send_message(text):
        return "notify_liran error: Telegram send failed."

    # Record the message as an assistant turn so a reply carries context.
    # Delivery already happened; memory write is best-effort.
    try:
        from goldman_db.bot_sessions import BotSessionRepository
        from goldman_db.conversation_turns import ConversationTurnRepository
        from goldman_db.entities import EntityRepository

        session_id = f"tg-{chat_id}-{datetime.utcnow().strftime('%Y%m%d')}"
        bot_sessions = BotSessionRepository(ctx.conn)
        sess = bot_sessions.get_or_create(
            front_door="telegram", chat_id=str(chat_id),
            default_entity=(entity or "amzg"), session_id=session_id,
        )
        if entity:
            bot_sessions.set_current_entity("telegram", str(chat_id), entity)
        ent = EntityRepository(ctx.conn).get_by_slug(entity) if entity else None
        ConversationTurnRepository(ctx.conn).insert(
            entity_id=(ent.id if ent else None),
            session_id=sess.session_id,
            front_door="telegram", role="assistant", text=text,
        )
    except Exception as e:
        return ("Sent to Liran on Telegram (as Goldman), but could NOT record it "
                f"in conversation memory (a reply may lack context): {e}")

    pin = f" (session pinned to {entity})" if entity else ""
    return f"Sent to Liran on Telegram as Goldman and recorded it in his memory{pin}."


def _list_customers(ctx, args) -> str:
    limit = int(args.get("limit", 50))

    def work(info):
        _, contact_svc, _, _ = _zoho_services_for(ctx, info.slug)
        contacts = contact_svc.list_contacts(per_page=min(limit, 200), contact_type="customer")
        if not contacts:
            return f"No customers found."
        lines = [f"{len(contacts)} customer(s):"]
        for c in contacts[:limit]:
            lines.append(f"  {c.contact_id} | {c.contact_name} | {c.email}")
        return "\n".join(lines)
    return _zoho_guardrail("list_customers", ctx, args, work)


def _list_vendors(ctx, args) -> str:
    limit = int(args.get("limit", 50))

    def work(info):
        _, contact_svc, _, _ = _zoho_services_for(ctx, info.slug)
        contacts = contact_svc.list_contacts(per_page=min(limit, 200), contact_type="vendor")
        if not contacts:
            return "No vendors found."
        lines = [f"{len(contacts)} vendor(s):"]
        for c in contacts[:limit]:
            lines.append(f"  {c.contact_id} | {c.contact_name} | {c.email}")
        return "\n".join(lines)
    return _zoho_guardrail("list_vendors", ctx, args, work)


def _create_customer(ctx, args) -> str:
    name = (args.get("name") or "").strip()
    if not name:
        return "create_customer error: name is required."

    def work(info):
        _, contact_svc, _, _ = _zoho_services_for(ctx, info.slug)
        contact = contact_svc.create_contact(
            contact_name=name,
            company_name=args.get("company", ""),
            email=args.get("email", ""),
            phone=args.get("phone", ""),
        )
        return f"Created customer {contact.contact_id} — {contact.contact_name} ({contact.email})."
    return _zoho_guardrail("create_customer", ctx, args, work)


def _create_expense(ctx, args) -> str:
    amount = args.get("amount")
    if amount is None:
        return "create_expense error: amount is required."

    args = dict(args)
    vendor_id = (args.get("vendor_id") or "").strip()
    vendor_name = (args.get("vendor_name") or "").strip()
    pending_vendor_name = ""

    if not vendor_id and vendor_name:
        from goldman.zoho_safety import banner, log_audit, resolve_entity, UnknownEntityError
        try:
            info = resolve_entity(ctx.conn, args.get("entity") or "")
        except UnknownEntityError:
            info = None
        if info is not None:
            from goldman.vendor_match import match_vendor
            _, contact_svc, _, _ = _zoho_services_for(ctx, info.slug)
            try:
                candidates = contact_svc.list_contacts(contact_type="vendor")
            except Exception as e:
                return (
                    f"{banner(info)}\n"
                    f"Couldn't check Zoho's vendor list ({e}) — pass vendor_id "
                    f"directly this time, or try again in a moment."
                )
            match = match_vendor(vendor_name, candidates)
            if match.kind == "exact":
                vendor_id = match.candidates[0].contact_id
            elif match.kind == "similar":
                choice = (args.get("vendor_choice") or "").strip().lower()
                if choice == "existing":
                    vendor_id = match.candidates[0].contact_id
                elif choice == "new":
                    pending_vendor_name = vendor_name
                else:
                    names = ", ".join(
                        f"'{c.contact_name}' ({c.contact_id})" for c in match.candidates
                    )
                    log_audit(
                        ctx.conn, info=info, tool_name="create_expense",
                        arguments=args, status="blocked_ambiguous",
                        result_summary=f"vendor name {vendor_name!r} similar to: {names}",
                        channel_id=getattr(ctx, "chat_id", "") or "",
                    )
                    return (
                        f"{banner(info)}\n"
                        f"⚠️  VENDOR NEEDS A DECISION before I log this "
                        f"{amount} {args.get('currency', 'USD')} expense "
                        f"({args.get('description', 'no description')!r}).\n"
                        f"   You said: '{vendor_name}'\n"
                        f"   Existing similar vendor(s): {names}\n\n"
                        f"Reply 'existing' to use {match.candidates[0].contact_name}, "
                        f"or 'new' to create '{vendor_name}' as a separate vendor. "
                        f"Say 'confirmed' too and I'll log the expense in the same step."
                    )
            else:
                pending_vendor_name = vendor_name

    args["vendor_id"] = vendor_id

    def work(info):
        nonlocal vendor_id
        _, contact_svc, _, expense_svc = _zoho_services_for(ctx, info.slug)
        if not expense_svc:
            return "create_expense not yet supported in this build."
        created_vendor_note = ""
        if not vendor_id and pending_vendor_name:
            new_vendor = contact_svc.create_contact(
                contact_name=pending_vendor_name, contact_type="vendor",
            )
            vendor_id = new_vendor.contact_id
            created_vendor_note = (
                f" Note: vendor '{pending_vendor_name}' ({vendor_id}) was "
                f"already created in Zoho before this failed — reuse that "
                f"vendor_id next time instead of creating a duplicate."
            )
        try:
            result = expense_svc.create_expense(
                amount=float(amount),
                date=args.get("date", ""),
                description=args.get("description", ""),
                vendor_id=vendor_id or "",
                account_id=args.get("account_id", ""),
                currency=args.get("currency", "USD"),
            )
        except Exception as e:
            if created_vendor_note:
                raise RuntimeError(f"{e}.{created_vendor_note}") from e
            raise
        vendor_note = f" (new vendor {vendor_id})" if pending_vendor_name else ""
        return f"Recorded expense {result.expense_id} ({amount} {args.get('currency', 'USD')}){vendor_note}."
    return _zoho_guardrail("create_expense", ctx, args, work)


def _resolve_invoice_id(inv_svc, ref: str) -> str | None:
    """Accept either a Zoho internal invoice_id (all digits) or a human
    invoice number ('INV-22') and return the internal id. Zoho's per-invoice
    endpoints 404 when handed the display number, so anything that isn't a
    bare digit string is looked up by number first."""
    ref = (ref or "").strip()
    if not ref:
        return None
    if ref.isdigit():
        return ref
    inv = inv_svc.find_by_number(ref)
    return inv.invoice_id if inv else None


def _send_invoice(ctx, args) -> str:
    ref = (args.get("invoice_id") or "").strip()
    if not ref:
        return "send_invoice error: invoice_id is required."

    def work(info):
        inv_svc, contact_svc, _, _ = _zoho_services_for(ctx, info.slug)
        invoice_id = _resolve_invoice_id(inv_svc, ref)
        if not invoice_id:
            return (
                f"send_invoice error: no invoice matching {ref!r} found in this "
                f"company — check the number/id and the entity."
            )
        # Zoho's /email 400s with no recipients — attach the customer's
        # contact persons + email addresses so the send succeeds.
        recipients: dict = {}
        try:
            inv = inv_svc.get_invoice(invoice_id)
            customer_id = inv.customer_id if inv else None
            if customer_id:
                recipients = contact_svc.get_send_recipients(customer_id)
        except Exception:
            recipients = {}
        ok = inv_svc.send_invoice(
            invoice_id,
            contact_persons=recipients.get("contact_persons"),
            to_mail_ids=recipients.get("to_mail_ids"),
        )
        who = ", ".join(recipients.get("to_mail_ids") or []) or "the customer on file"
        return (
            f"Emailed invoice {ref} to {who} ✓" if ok
            else f"Zoho rejected the send request for invoice {ref}."
        )
    return _zoho_guardrail("send_invoice", ctx, args, work)


def _zoho_audit_trail(ctx, args) -> str:
    entity = (args.get("entity") or "all").lower()
    status = (args.get("status") or "all").lower()
    limit = max(1, min(int(args.get("limit", 20)), 200))

    clauses = []
    params = []
    if entity not in ("all", ""):
        clauses.append("entity_slug = %s")
        params.append(entity)
    if status not in ("all", ""):
        clauses.append("status = %s")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with ctx.conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT created_at, entity_legal_name, zoho_organization_id,
                   tool_name, status, result_summary, channel_id
            FROM goldman.zoho_audit
            {where}
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (*params, limit),
        )
        rows = cur.fetchall()

    if not rows:
        return "No Zoho audit entries match those filters."

    icon = {
        "executed": "✓", "blocked_unconfirmed": "⏸️",
        "blocked_ambiguous": "⚠️", "blocked_no_creds": "🔒", "error": "✗",
    }
    lines = [f"Last {len(rows)} Zoho action(s):"]
    for created, legal, org, tool, st, summary, channel in rows:
        ts = created.strftime("%Y-%m-%d %H:%M") if created else "?"
        lines.append(
            f"  {icon.get(st, '·')} {ts} | {legal[:24]:24} | org {org} | "
            f"{tool:18} | {st:22} | {(summary or '')[:60]}"
        )
    return "\n".join(lines)


# =====================================================================
# Phase 10 — Hubstaff tools
# =====================================================================

def _seo_entity_id(ctx):
    """Pacific Edge is the only entity with Hubstaff today. Cached lookup."""
    with ctx.conn.cursor() as cur:
        cur.execute("SELECT id FROM goldman.entities WHERE slug='seo'")
        row = cur.fetchone()
        if not row:
            raise RuntimeError("Pacific Edge (seo) entity missing from goldman.entities")
        return row[0]


def _hs_log(ctx, *, tool_name: str, args: dict, status: str,
            result_summary: str = "") -> None:
    import json
    try:
        with ctx.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO goldman.hubstaff_audit
                  (entity_slug, org_id, tool_name, arguments, status,
                   result_summary, channel_id)
                VALUES ('seo', %s, %s, %s::jsonb, %s, %s, %s)
                """,
                (
                    __import__("os").getenv("HUBSTAFF_ORG_ID", ""),
                    tool_name, json.dumps(args, default=str), status,
                    result_summary[:500] if result_summary else None,
                    getattr(ctx, "chat_id", "") or None,
                ),
            )
    except Exception:
        pass


def _hubstaff_list_members(ctx, args) -> str:
    try:
        from goldman.hubstaff.client import HubstaffClient
        from goldman.hubstaff.rates import MemberRateRepository
        client = HubstaffClient()
        members, users = client.members()
        eid = _seo_entity_id(ctx)
        rates = {r.hubstaff_user_id: r
                  for r in MemberRateRepository(ctx.conn).list_for_entity(eid)}
    except Exception as e:
        _hs_log(ctx, tool_name="list_team_members", args=args,
                status="blocked_no_creds" if "PAT" in str(e) else "error",
                result_summary=str(e))
        return f"Hubstaff unavailable: {e}"

    lines = [f"[ENTITY: Pacific Edge Outsourcing LLC | Hubstaff org {client.org_id}]",
             f"{len(members)} team member(s):"]
    for m in members:
        uid = m["user_id"]
        u = users.get(uid, {})
        rate = rates.get(uid)
        rate_str = (f"${float(rate.rate_amount):.2f}/{rate.rate_unit} {rate.rate_currency}"
                    if rate else "no rate on file")
        lines.append(
            f"  {uid:>9} | {(u.get('name') or u.get('email') or '?'):28} | "
            f"role={m.get('membership_role'):<5} | status={m.get('membership_status'):<8} | {rate_str}"
        )
    _hs_log(ctx, tool_name="list_team_members", args=args,
            status="executed", result_summary=f"{len(members)} members")
    return "\n".join(lines)


def _parse_date_range(args):
    start = (args.get("start") or "").strip()
    stop = (args.get("stop") or "").strip()
    if not start or not stop:
        raise ValueError("start and stop are required (YYYY-MM-DD).")
    return start, stop


def _seconds_to_hours(secs) -> float:
    return round(int(secs or 0) / 3600.0, 2)


def _aggregate_hours_per_user(rows):
    """Return {user_id: (tracked_hours, billable_hours)} from daily rows."""
    agg = {}
    for r in rows:
        uid = r["user_id"]
        t = int(r.get("tracked") or 0)
        b = int(r.get("billable") or 0)
        cur = agg.get(uid, (0, 0))
        agg[uid] = (cur[0] + t, cur[1] + b)
    return {uid: (round(t/3600.0, 2), round(b/3600.0, 2))
             for uid, (t, b) in agg.items()}


def _hubstaff_hours_worked(ctx, args) -> str:
    try:
        start, stop = _parse_date_range(args)
        from goldman.hubstaff.client import HubstaffClient
        client = HubstaffClient()
        rows = client.daily_activities(start=start, stop=stop)
        _, users = client.members()
    except Exception as e:
        _hs_log(ctx, tool_name="hours_worked", args=args,
                status="error", result_summary=str(e))
        return f"Hubstaff unavailable: {e}"

    by_user = _aggregate_hours_per_user(rows)
    if not by_user:
        return f"No tracked time between {start} and {stop}."

    lines = [f"[ENTITY: Pacific Edge | Hubstaff org {client.org_id}]",
             f"Hours tracked {start} → {stop}:"]
    total_t = 0.0
    total_b = 0.0
    # Sort by total hours desc.
    for uid, (t, b) in sorted(by_user.items(), key=lambda x: -x[1][0]):
        name = users.get(uid, {}).get("name", f"user_{uid}")
        lines.append(f"  {name:28} | tracked {t:>6.2f}h | billable {b:>6.2f}h")
        total_t += t
        total_b += b
    lines.append(f"  {'TOTAL':28} | tracked {total_t:>6.2f}h | billable {total_b:>6.2f}h")
    _hs_log(ctx, tool_name="hours_worked", args=args,
            status="executed",
            result_summary=f"{len(by_user)} users, {total_t:.0f}h tracked")
    return "\n".join(lines)


def _hubstaff_set_rate(ctx, args) -> str:
    try:
        from goldman.hubstaff.rates import MemberRateRepository
        uid = int(args.get("hubstaff_user_id"))
        name = (args.get("full_name") or "").strip()
        amount = args.get("rate_amount")
        currency = (args.get("rate_currency") or "USD").upper()
        unit = (args.get("rate_unit") or "hour").lower()
        if amount is None or not name:
            return "set_member_rate error: hubstaff_user_id, full_name, rate_amount are required."
        eid = _seo_entity_id(ctx)
        MemberRateRepository(ctx.conn).upsert(
            entity_id=eid, hubstaff_user_id=uid, full_name=name,
            rate_amount=amount, rate_currency=currency, rate_unit=unit,
            notes=args.get("notes", "") or "",
        )
    except Exception as e:
        _hs_log(ctx, tool_name="set_member_rate", args=args,
                status="error", result_summary=str(e))
        return f"set_member_rate failed: {e}"
    _hs_log(ctx, tool_name="set_member_rate", args=args,
            status="executed",
            result_summary=f"{name} = {amount} {currency}/{unit}")
    return (f"[ENTITY: Pacific Edge] Recorded {name} (Hubstaff user {uid}) "
            f"at ${float(amount):.2f}/{unit} {currency}.")


def _hubstaff_payroll_summary(ctx, args) -> str:
    try:
        start, stop = _parse_date_range(args)
        from goldman.hubstaff.client import HubstaffClient
        from goldman.hubstaff.rates import MemberRateRepository
        client = HubstaffClient()
        rows = client.daily_activities(start=start, stop=stop)
        _, users = client.members()
        eid = _seo_entity_id(ctx)
        rates = {r.hubstaff_user_id: r
                  for r in MemberRateRepository(ctx.conn).list_for_entity(eid)}
    except Exception as e:
        _hs_log(ctx, tool_name="payroll_summary", args=args,
                status="error", result_summary=str(e))
        return f"Hubstaff unavailable: {e}"

    by_user = _aggregate_hours_per_user(rows)
    if not by_user:
        return f"No tracked time between {start} and {stop}."

    # Mobile-friendly Markdown — Telegram wraps long monospace tables
    # awkwardly on phones, so we use plain one-line-per-VA text.
    lines = [
        f"Pacific Edge · Hubstaff org {client.org_id}",
        f"Payroll {start} → {stop}",
        "",
    ]
    missing_rates = []
    grand_total = 0.0
    for uid, (t, b) in sorted(by_user.items(), key=lambda x: -x[1][0]):
        name = users.get(uid, {}).get("name", f"user_{uid}")
        rate = rates.get(uid)
        if not rate:
            lines.append(f"{name}: {t:.2f}h — no rate on file")
            missing_rates.append((uid, name))
            continue
        if rate.rate_unit == "hour":
            pay = round(t * float(rate.rate_amount), 2)
            lines.append(
                f"{name}: {t:.2f}h × ${float(rate.rate_amount):.2f} "
                f"= ${pay:,.2f}"
            )
            grand_total += pay
        elif rate.rate_unit == "half_month":
            pay = round(float(rate.rate_amount), 2)
            lines.append(
                f"{name}: ${pay:,.2f} (half-month fixed; "
                f"{t:.2f}h tracked)"
            )
            grand_total += pay
        else:
            lines.append(
                f"{name}: {t:.2f}h — non-hourly rate "
                f"({rate.rate_amount} {rate.rate_currency}/{rate.rate_unit})"
            )

    lines.append("")
    lines.append(f"*GRAND TOTAL: ${grand_total:,.2f}*")
    if missing_rates:
        lines.append("")
        lines.append("_Missing rates — set them with set_member_rate:_")
        for uid, n in missing_rates:
            lines.append(f"  • set_member_rate hubstaff_user_id={uid} full_name='{n}' rate_amount=<$/h>")
    _hs_log(ctx, tool_name="payroll_summary", args=args,
            status="executed",
            result_summary=f"total ${grand_total:.2f}, {len(missing_rates)} missing rates")
    return "\n".join(lines)


def _hubstaff_payroll_anomalies(ctx, args) -> str:
    try:
        from datetime import datetime, timedelta
        start, stop = _parse_date_range(args)
        baseline_weeks = max(1, int(args.get("baseline_weeks", 4)))
        threshold_pct = float(args.get("threshold_pct", 25.0))
        d_start = datetime.strptime(start, "%Y-%m-%d").date()
        d_stop = datetime.strptime(stop, "%Y-%m-%d").date()
        period_days = max(1, (d_stop - d_start).days + 1)
        baseline_start = (d_start - timedelta(days=baseline_weeks * 7)).isoformat()
        baseline_stop = (d_start - timedelta(days=1)).isoformat()
        from goldman.hubstaff.client import HubstaffClient
        client = HubstaffClient()
        current = _aggregate_hours_per_user(
            client.daily_activities(start=start, stop=stop))
        baseline = _aggregate_hours_per_user(
            client.daily_activities(start=baseline_start, stop=baseline_stop))
        _, users = client.members()
    except Exception as e:
        _hs_log(ctx, tool_name="payroll_anomalies", args=args,
                status="error", result_summary=str(e))
        return f"Hubstaff unavailable: {e}"

    baseline_days = max(1, baseline_weeks * 7)
    lines = [f"[ENTITY: Pacific Edge | Hubstaff org {client.org_id}]",
             f"Anomalies {start} → {stop} vs baseline {baseline_start} → {baseline_stop} "
             f"(threshold {threshold_pct:.0f}%):"]
    flagged = 0
    for uid, (t, _) in sorted(current.items(), key=lambda x: x[0]):
        name = users.get(uid, {}).get("name", f"user_{uid}")
        base_total = baseline.get(uid, (0.0, 0.0))[0]
        # Normalize to same-length period.
        expected = base_total * (period_days / baseline_days)
        if expected <= 0:
            if t > 0:
                lines.append(f"  🆕 {name:28} | {t:.2f}h this period | no baseline data")
                flagged += 1
            continue
        delta_pct = (t - expected) / expected * 100
        if abs(delta_pct) >= threshold_pct:
            sign = "⬆️" if delta_pct > 0 else "⬇️"
            lines.append(
                f"  {sign} {name:28} | {t:.2f}h vs expected {expected:.2f}h "
                f"({delta_pct:+.0f}%)"
            )
            flagged += 1
    if flagged == 0:
        lines.append("  All within ±{:.0f}% of baseline. No anomalies.".format(threshold_pct))
    _hs_log(ctx, tool_name="payroll_anomalies", args=args,
            status="executed", result_summary=f"{flagged} flagged")
    return "\n".join(lines)


# =====================================================================
# Phase 11 — Scheduled reminders (real, not memory-only)
# =====================================================================

def _set_reminder(ctx, args) -> str:
    """Create or update a recurring reminder. Returns the actual saved row."""
    from goldman.reminders.repository import ReminderRepository
    name = (args.get("name") or "").strip()
    days = args.get("days_of_month") or []
    action = (args.get("action") or "generic_note").strip()
    channel_id = (args.get("channel_id") or "").strip() or (ctx.chat_id or "")
    entity_slug = args.get("entity_slug")
    action_params = args.get("action_params") or {}

    if not name:
        return "set_reminder error: name is required."
    if not isinstance(days, list) or not days:
        return "set_reminder error: days_of_month must be a non-empty list of integers."
    try:
        days = [int(d) for d in days if 1 <= int(d) <= 31]
    except Exception:
        return "set_reminder error: every day_of_month must be 1..31."
    if not channel_id:
        return ("set_reminder error: channel_id (Telegram chat id) is required. "
                "I don't have your chat_id in this context — please pass it explicitly.")

    if action == "generic_note" and not action_params.get("note"):
        action_params = {**action_params, "note": name}

    try:
        repo = ReminderRepository(ctx.conn)
        r = repo.upsert_by_name(
            name=name, days_of_month=days, action=action,
            channel_id=channel_id, channel="telegram",
            entity_slug=entity_slug, action_params=action_params,
        )
        ctx.conn.commit()
    except Exception as e:
        return f"set_reminder failed: {e}"

    days_str = ", ".join(str(d) for d in r.days_of_month)
    return (
        f"✅ Reminder SCHEDULED (this is a real cron, not just a memory note).\n"
        f"  Name:        {r.name}\n"
        f"  Fires on:    days {days_str} of each month (09:00 UTC)\n"
        f"  Action:      {r.action}\n"
        f"  Channel:     {r.channel} chat_id={r.channel_id}\n"
        f"  Next due:    {r.next_due_date.isoformat()}\n"
        f"  ID:          {r.id}\n"
        f"To cancel: disable_reminder name={r.name!r}."
    )


def _list_reminders(ctx, args) -> str:
    from goldman.reminders.repository import ReminderRepository
    active_only = bool(args.get("active_only", False))
    rs = ReminderRepository(ctx.conn).list_all(active_only=active_only)
    if not rs:
        return "No reminders set." + ("" if active_only else " (And none disabled.)")
    lines = [f"{len(rs)} reminder(s):"]
    for r in rs:
        status = "✅ active" if r.active else "⏸️ disabled"
        days_str = "/".join(str(d) for d in r.days_of_month)
        last = r.last_fired_at.strftime("%Y-%m-%d %H:%M") if r.last_fired_at else "(never)"
        lines.append(
            f"  {status} | days {days_str} | next {r.next_due_date.isoformat()} | "
            f"last fired {last} | {r.action} | {r.name}"
        )
    return "\n".join(lines)


def _disable_reminder(ctx, args) -> str:
    from goldman.reminders.repository import ReminderRepository
    name = (args.get("name") or "").strip()
    if not name:
        return "disable_reminder error: name is required."
    repo = ReminderRepository(ctx.conn)
    matches = [r for r in repo.list_all() if r.name.lower() == name.lower()]
    if not matches:
        return f"No reminder named {name!r}."
    for r in matches:
        repo.disable(r.id)
    ctx.conn.commit()
    return f"Disabled {len(matches)} reminder(s) named {name!r}."


def _fire_reminder_now(ctx, args) -> str:
    """Manual trigger — runs the action handler and delivers via Telegram.
    Useful to test that a configured reminder will work without waiting
    until the scheduled day."""
    from goldman.reminders.repository import ReminderRepository
    from goldman.reminders.actions import run_action
    from goldman.reminders.tick import _deliver_telegram
    from datetime import date as _date
    name = (args.get("name") or "").strip()
    if not name:
        return "fire_reminder_now error: name is required."
    repo = ReminderRepository(ctx.conn)
    matches = [r for r in repo.list_all() if r.name.lower() == name.lower()]
    if not matches:
        return f"No reminder named {name!r}."
    r = matches[0]
    text = run_action(ctx.conn, r, _date.today())
    delivered = False
    if r.channel == "telegram":
        delivered = _deliver_telegram(r.channel_id, text)
    return ("✓ Fired and delivered." if delivered
            else "✗ Generated message but Telegram delivery failed.") + \
           f"\nPreview (first 800 chars):\n{text[:800]}"


# =====================================================================
# Phase 13 — Wise tools (read-only)
# =====================================================================

def _wise_log(ctx, *, tool_name: str, args: dict, status: str,
              result_summary: str = "", profile_id: str = "") -> None:
    import json
    try:
        with ctx.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO goldman.wise_audit
                  (profile_id, tool_name, arguments, status,
                   result_summary, channel_id)
                VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                """,
                (
                    profile_id or None, tool_name,
                    json.dumps(args, default=str),
                    status,
                    result_summary[:500] if result_summary else None,
                    getattr(ctx, "chat_id", "") or None,
                ),
            )
    except Exception:
        pass


def _norm_date(s: str) -> str:
    """Accept YYYY-MM-DD or full ISO-8601. Always return ISO-8601 with Z."""
    s = (s or "").strip()
    if not s:
        return s
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s}T00:00:00.000Z"
    return s


def _wise_balances(ctx, args) -> str:
    try:
        from goldman.wise.client import WiseClient
        client = WiseClient()
        balances = client.balances()
    except Exception as e:
        _wise_log(ctx, tool_name="wise_balances", args=args,
                  status="blocked_no_creds" if "WISE_API_TOKEN" in str(e) else "error",
                  result_summary=str(e))
        return f"Wise unavailable: {e}"

    if not balances:
        return "No Wise balances found."
    lines = ["Wise balances (Pacific Edge):"]
    for b in balances:
        cur = b.get("currency", "?")
        amt = b.get("amount", {})
        val = amt.get("value", 0) if isinstance(amt, dict) else amt
        reserved = b.get("reservedAmount", {})
        rv = reserved.get("value", 0) if isinstance(reserved, dict) else 0
        lines.append(f"  {cur}: {float(val):,.2f}"
                     + (f"  (reserved {float(rv):,.2f})" if rv else "")
                     + f"  id={b.get('id')}")
    _wise_log(ctx, tool_name="wise_balances", args=args, status="executed",
              result_summary=f"{len(balances)} currencies",
              profile_id=client._profile_id or "")
    return "\n".join(lines)


def _wise_transactions(ctx, args) -> str:
    try:
        from goldman.wise.client import WiseClient
        client = WiseClient()
        rows = client.transfers(
            created_after=_norm_date(args.get("start", "")),
            created_before=_norm_date(args.get("stop", "")),
            status=args.get("status", ""),
            limit=int(args.get("limit", 50)),
        )
    except Exception as e:
        _wise_log(ctx, tool_name="wise_transactions", args=args,
                  status="error", result_summary=str(e))
        return f"Wise unavailable: {e}"
    if not rows:
        return f"No Wise transfers between {args.get('start')} and {args.get('stop')}."

    lines = [f"{len(rows)} Wise transfer(s) {args.get('start')} → {args.get('stop')}:"]
    for t in rows[: int(args.get("limit", 50))]:
        src = t.get("sourceCurrency", "?")
        src_amt = t.get("sourceValue", 0) or 0
        tgt = t.get("targetCurrency", "?")
        tgt_amt = t.get("targetValue", 0) or 0
        status = t.get("status", "?")
        created = (t.get("created") or "")[:10]
        ref = t.get("reference", "") or ""
        tid = t.get("id", "")
        lines.append(
            f"  {created} {tid} | {status:24} | "
            f"{src_amt:,.2f} {src} → {tgt_amt:,.2f} {tgt}"
            + (f" | {ref[:40]}" if ref else "")
        )
    _wise_log(ctx, tool_name="wise_transactions", args=args, status="executed",
              result_summary=f"{len(rows)} transfers",
              profile_id=client._profile_id or "")
    return "\n".join(lines)


def _wise_recipients(ctx, args) -> str:
    try:
        from goldman.wise.client import WiseClient
        client = WiseClient()
        recs = client.recipients(limit=int(args.get("limit", 100)))
    except Exception as e:
        _wise_log(ctx, tool_name="wise_recipients", args=args,
                  status="error", result_summary=str(e))
        return f"Wise unavailable: {e}"
    if not recs:
        return "No Wise recipients on file."

    lines = [f"{len(recs)} Wise recipient(s):"]
    for r in recs:
        name = (r.get("name", {}).get("fullName")
                or r.get("accountHolderName", "?"))
        cur = r.get("currency", "?")
        country = r.get("country", "")
        lines.append(f"  {r.get('id')} | {name} | {cur}"
                     + (f" | {country}" if country else ""))
    _wise_log(ctx, tool_name="wise_recipients", args=args, status="executed",
              result_summary=f"{len(recs)} recipients",
              profile_id=client._profile_id or "")
    return "\n".join(lines)


def _wise_cash_dashboard(ctx, args) -> str:
    from datetime import datetime, timedelta, timezone
    try:
        from goldman.wise.client import WiseClient
        client = WiseClient()
        balances = client.balances()
        stop = datetime.now(timezone.utc)
        start = stop - timedelta(days=14)
        transfers = client.transfers(
            created_after=start.isoformat().replace("+00:00", "Z"),
            created_before=stop.isoformat().replace("+00:00", "Z"),
            limit=200,
        )
    except Exception as e:
        _wise_log(ctx, tool_name="wise_cash_dashboard", args=args,
                  status="error", result_summary=str(e))
        return f"Wise unavailable: {e}"

    lines = ["Wise CFO dashboard — Pacific Edge:"]
    lines.append("")
    lines.append("Balances:")
    if not balances:
        lines.append("  (no balances)")
    for b in balances:
        cur = b.get("currency", "?")
        amt = b.get("amount", {})
        val = amt.get("value", 0) if isinstance(amt, dict) else amt
        lines.append(f"  {cur}: {float(val):,.2f}")

    outflows = [t for t in transfers if t.get("status") in
                ("outgoing_payment_sent", "funds_converted",
                 "incoming_payment_waiting", "processing")]
    out_count = len([t for t in transfers if "out" in (t.get("status") or "").lower()
                      or t.get("sourceCurrency") and t.get("targetCurrency")])
    lines.append("")
    lines.append(f"Last 14 days: {len(transfers)} transfers total, "
                 f"~{out_count} outflows.")

    big = sorted(transfers, key=lambda t: -(t.get("sourceValue") or 0))[:5]
    if big:
        lines.append("")
        lines.append("Largest 5 transfers in window:")
        for t in big:
            src = float(t.get("sourceValue") or 0)
            scur = t.get("sourceCurrency", "")
            lines.append(
                f"  {(t.get('created') or '')[:10]} | "
                f"{src:,.2f} {scur} | {t.get('status','?')}"
            )
    _wise_log(ctx, tool_name="wise_cash_dashboard", args=args, status="executed",
              result_summary=f"{len(balances)} balances, {len(transfers)} transfers",
              profile_id=client._profile_id or "")
    return "\n".join(lines)


def _wise_archive_statement(ctx, args) -> str:
    import os
    from datetime import datetime
    from pathlib import Path
    bal_id = (args.get("balance_id") or "").strip()
    currency = (args.get("currency") or "").upper()
    start = (args.get("start") or "").strip()
    stop = (args.get("stop") or "").strip()
    if not (bal_id and currency and start and stop):
        return "wise_archive_statement error: balance_id, currency, start, stop required."

    try:
        from goldman.wise.client import WiseClient
        client = WiseClient()
        csv_bytes = client.statement_csv(
            balance_id=bal_id,
            start=_norm_date(start), stop=_norm_date(stop),
        )
    except Exception as e:
        _wise_log(ctx, tool_name="wise_archive_statement", args=args,
                  status="error", result_summary=str(e))
        return f"Wise statement fetch failed: {e}"

    filename = f"Wise_{currency}_{start}_to_{stop}.csv"
    # Drive upload (best effort; falls back to status reply on failure).
    drive_url = ""
    try:
        from goldman.drive.client import GoogleDriveClient
        from goldman.drive.folders import ensure_path
        dc = GoogleDriveClient()
        root = os.getenv("GOLDMAN_DRIVE_ROOT_FOLDER_ID")
        year = start[:4]
        folder = ensure_path(dc, ["Pacific Edge Outsourcing LLC", year, "Statements"],
                              root_id=root)
        result = dc.upload_file(name=filename, parent_id=folder,
                                 content=csv_bytes, mime_type="text/csv")
        drive_url = result.get("url", "")
    except Exception as e:
        _wise_log(ctx, tool_name="wise_archive_statement", args=args,
                  status="error",
                  result_summary=f"drive upload failed: {e}",
                  profile_id=client._profile_id or "")
        return (f"Statement pulled ({len(csv_bytes):,} bytes) but Drive upload "
                f"failed: {e}")

    _wise_log(ctx, tool_name="wise_archive_statement", args=args,
              status="executed",
              result_summary=f"{filename} → {drive_url}",
              profile_id=client._profile_id or "")
    return (f"Filed {filename} → Pacific Edge / {start[:4]} / Statements\n"
            f"  size: {len(csv_bytes):,} bytes\n"
            f"  link: {drive_url}")


def _wise_diagnose(ctx, args) -> str:
    """Read-only diagnostic: lists profiles + probes balance endpoints."""
    try:
        from goldman.wise.client import WiseClient, WiseConfigError
    except ImportError:
        return "Wise client unavailable."
    try:
        client = WiseClient()
    except WiseConfigError as e:
        return f"Wise unavailable: {e}"
    try:
        data = client.diagnose()
    except Exception as e:
        return f"Wise diagnose error: {e}"

    lines = []
    profs = data.get("profiles") or []
    if data.get("profiles_error"):
        lines.append(f"profiles_error: {data['profiles_error']}")
    lines.append(f"profiles ({len(profs)}):")
    for p in profs:
        pid = p.get("id")
        ptype = p.get("type")
        details = p.get("details") or {}
        biz = p.get("businessName") or details.get("name") or ""
        first = details.get("firstName", "")
        last = details.get("lastName", "")
        nm = biz or f"{first} {last}".strip()
        lines.append(f"  - id={pid} type={ptype} name={nm}")
    if data.get("selected_profile_id"):
        lines.append(f"selected: {data['selected_profile_id']}")
    if data.get("profile_id_error"):
        lines.append(f"profile_id_error: {data['profile_id_error']}")
    lines.append("balance probes:")
    for a in data.get("balance_attempts", []):
        if "error" in a:
            lines.append(f"  - {a['path']} params={a.get('params')} → ERROR {a['error']}")
        else:
            preview = a.get("preview", "")[:300]
            lines.append(f"  - {a['path']} params={a.get('params')} → {a.get('kind')}: {preview}")

    _wise_log(ctx, tool_name="wise_diagnose", args=args,
              status="executed", result_summary=f"profiles={len(profs)}",
              profile_id=str(data.get("selected_profile_id") or ""))
    return "\n".join(lines)
