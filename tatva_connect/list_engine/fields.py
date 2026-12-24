"""Derived fields declared in CODE. There is one, `due_state` on HD Ticket Task: Helpdesk's Tasks page opens on it, so it must exist before any row can.

A derived field is OPERATOR DATA: a `CRM Derived Field` row authored in Desk, proven by `verify()` at
Save and live the moment it is enabled — no deploy, no migrate, no restart. Task Status (`due_state` on
CRM Task) was the first citizen and moved here-to-there on 2026-07-31; it ships as a row, from
`go-live/3-seed/db-seeds/1-before-load/2026-07-31-6b7cb13-derived-fields.sql`.

This module stays because the registry takes two sources and the SECOND one is still legitimate: a
declaration that must exist before any database row can (a bootstrap), or one an operator must not be
able to retire. Register it here exactly as a row declares itself — `derived.register(DerivedField(...))`
— and it wins the merge, because `CRM Derived Field.validate` refuses a row that would shadow it.

Whichever source a declaration comes from, it lands in the ONE registry and nothing downstream — the
engine, the five menus, the renderers, the wire contract — ever learns which one it was.

Plan: docs/plans/tasks-ui/2026-07-31-derived-field-head.md
"""

from tatva_connect.helpdesk import TASK
from tatva_connect.list_engine import derived

_OPEN = ("status", "=", "Todo")

# Task Status, by the buckets and colours of CRM Task's own row; a due date is mandatory here, so there is no bucket for none.
derived.register(
	derived.DerivedField(
		doctype=TASK,
		fieldname="due_state",
		label="Task Status",
		order_by="due_date",
		surfaces=(derived.COLUMN, derived.FILTER, derived.QUICK_FILTER),
		default_column=1,
		buckets=[
			derived.Bucket("Overdue", [_OPEN, ("due_date", "<", derived.NOW)], "red"),
			derived.Bucket("Due Today", [_OPEN, ("due_date", ">=", derived.NOW), ("due_date", "<", derived.TOMORROW_START)], "orange"),
			derived.Bucket("Upcoming", [_OPEN, ("due_date", ">=", derived.TOMORROW_START)], "blue"),
			derived.Bucket("Completed", [("status", "=", "Done")], "green"),
			derived.Bucket("Cancelled", [("status", "=", "Canceled")], "gray"),
		],
	)
)
