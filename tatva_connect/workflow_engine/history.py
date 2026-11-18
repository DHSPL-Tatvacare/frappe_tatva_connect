# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Journey history — the read surface over what the engine already wrote.

WHY THIS EXISTS
---------------
When a lead does not get her task or her message, nobody can answer why. The engine already
records everything the answer needs: `CRM Workflow Journey` says where a journey sits and what it is
waiting for, and `CRM Workflow Step Log` says which node ran, what it decided, what it said and
how long it took. Neither had a surface, so the answer existed and was unreachable.

Five questions, five endpoints, one each — never one endpoint with a mode flag:
  `journeys_for_subject`  which journeys exist for this record, and where each one sits now
  `journey_steps`         what happened, in order
  `journey_state`         why it stopped — parked on what, failed for what reason, or done
  `stuck_journeys`        which journeys nobody will come back to, so an operator sees them unprompted
  `runs_for_workflow`     what one WORKFLOW has been doing — the only question keyed by the flow, not
                          by a record, and the one the canvas header asks

IT STORES NOTHING
-----------------
Every value here is read off the journey row or DERIVED from the step log at answer time. There is no
summary column, no step counter and no second status, because any of those could drift from the
log it claims to summarise. A failed journey's reason is the detail of its last `failed` step — the
row `interpreter._fail` wrote — not a copy of it. "Stuck" is a predicate over the journey's own park
columns, not a fifth value of `status`.

The one derived value that costs a query is the failure reason. It was deliberately kept out of
`journeys_for_subject` to avoid an N+1 on the page that loads first — and that was reversed on
2026-07-22, because the list could then say "Failed at send_welcome" and never say because what,
which is the one thing the reader opened the tab for. The cost is bounded by construction:
`_failure` returns None on every status but `Failed` before it touches the log, so a page of journeys
asks once per FAILED journey, not once per journey.

THE GATE
--------
Journey history is patient data — `state_json` holds the lead's field values and a step `detail` can
quote them. So every endpoint answers through one question, asked of the ONE brain:
`access.visibility.parent_readable(subject_doctype, subject_name)`. That is the same rule
`scoped_has_permission` applies to every other child of a lead, called directly because these
endpoints already know the parent. Missing and out-of-scope answer identically, so the surface
cannot be used to probe for record ids.

The rule is asked here rather than left to the `CRM Workflow Journey` DocPerm on purpose. The doctype
grants read to System Manager / Automation Manager / Sales Manager and to no rep, and widening it
to every Sales User would open the whole table to a report view. The endpoint is the boundary; the
lead is the thing being authorised.
"""
import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Count, Sum

from tatva_connect.access import visibility
from tatva_connect.taxonomy import labels
from tatva_connect.workflow_engine import interpreter

JOURNEY_DT = "CRM Workflow Journey"
STEP_LOG_DT = "CRM Workflow Step Log"
SIGNAL_DT = "CRM Workflow Signal"

MAX_JOURNEYS = 100
MAX_STEPS = 500
# A page filtered after it is read loads every row before it; past this depth the reader narrows the filter instead.
MAX_FILTERED_OFFSET = 2000

_JOURNEY_FIELDS = [
	"name", "workflow", "workflow_version", "status", "current_node", "stop_reason",
	"resume_at", "awaiting_signal", "awaiting_correlation", "retry_count",
	"subject_doctype", "subject_name", "trigger_doctype", "trigger_name",
	"creation", "modified",
]
_STEP_FIELDS = ["name", "node_id", "node_type", "outcome", "channel", "contact", "detail", "duration_ms", "creation"]


_EMPTY_TOTALS = {"step_count": 0, "total_ms": 0}


def _totals_for(journey_names):
	"""{journey: {step_count, total_ms}} — how big each run was, for a page of them.

	Derived at answer time like everything else here (this module stores no counter), and as an AGGREGATE in
	ONE query: the database returns one row per journey rather than every step of every one of them, so a
	page of runs costs the same whether a run logged four steps or four hundred. The step log is indexed on
	(journey, creation, name), so this is a seek per journey and not a scan of the table."""
	if not journey_names:
		return {}
	log = frappe.qb.DocType(STEP_LOG_DT)
	rows = (  # authz-ok: tier-b — every journey here came from the gated page above
		frappe.qb.from_(log)
		.select(
			log.journey,
			Count(log.name).as_("step_count"),
			Sum(Coalesce(log.duration_ms, 0)).as_("total_ms"),
		)
		.where(log.journey.isin(journey_names))
		.groupby(log.journey)
	).run(as_dict=True)
	return {
		row.journey: {"step_count": int(row.step_count or 0), "total_ms": int(row.total_ms or 0)}
		for row in rows
	}


@frappe.whitelist()
def journeys_for_subject(subject_doctype, subject_name, limit=20, start=0):
	"""Which journeys exist for one record, newest first, and where each one currently sits."""
	_assert_readable(subject_doctype, subject_name)
	size, offset = _bounded(limit, MAX_JOURNEYS), _offset(start)
	# `get_all` (not `get_list`): the caller was just authorised for this exact subject and the filter
	# pins every row to it, so the row set cannot exceed the gate. `get_list` would additionally demand
	# a `CRM Workflow Journey` DocPerm the rep whose lead this is deliberately does not have.
	rows = frappe.get_all(  # authz-ok: tier-b — gated by _assert_readable() on this exact subject, above
		JOURNEY_DT,
		filters={"subject_doctype": subject_doctype, "subject_name": subject_name},
		fields=_JOURNEY_FIELDS,
		order_by="creation desc, name desc",
		limit=size + 1,
		offset=offset,
	)
	page = rows[:size]
	totals = _totals_for([row.name for row in page])
	return {
		"journeys": [dict(_summary(row), **totals.get(row.name, _EMPTY_TOTALS)) for row in page],
		"has_more": len(rows) > size,
	}


@frappe.whitelist()
def journey_steps(journey, limit=200, start=0):
	"""What happened, in order: every node this journey executed, its outcome, its detail, its duration."""
	_readable_journey(journey)
	size, offset = _bounded(limit, MAX_STEPS), _offset(start)
	# `creation` then `name`: the doctype sorts by creation, but a whole segment is written inside one
	# transaction and can share a timestamp, so the autoincrement name is what makes the order the
	# EXECUTION order rather than an arbitrary one.
	rows = frappe.get_all(  # authz-ok: tier-b — gated by _readable_journey() on this exact journey, above
		STEP_LOG_DT,
		filters={"journey": journey},
		fields=_STEP_FIELDS,
		order_by="creation asc, name asc",
		limit=size + 1,
		offset=offset,
	)
	return {"steps": rows[:size], "has_more": len(rows) > size}


@frappe.whitelist()
def journey_state(journey):
	"""Why this journey stopped — parked on what and until when, failed for what reason, or done."""
	row = _readable_journey(journey)
	return dict(
		_summary(row),
		**_totals_for([row.name]).get(row.name, _EMPTY_TOTALS),
		failure=_failure(row),
		steps=frappe.db.count(STEP_LOG_DT, {"journey": row.name}),
	)


@frappe.whitelist()
def stuck_journeys(limit=25, start=0, workflow=None):
	"""Journeys nobody will come back to, newest activity first, so an operator sees them unprompted.

	Two disjoint sets by construction — a journey is Failed or it is Parked, never both — so they are two
	filters rather than one predicate that would have to re-derive the disjunction in SQL.
	"""
	if not frappe.has_permission(JOURNEY_DT, "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	size, offset = _bounded(limit, MAX_JOURNEYS), _offset(start, MAX_FILTERED_OFFSET)
	base = {"workflow": workflow} if workflow else {}
	window = size + offset + 1
	rows = _journey_page({**base, "status": "Failed"}, window) + _journey_page(
		{**base, "status": "Parked", "resume_at": ["is", "not set"], "awaiting_signal": ["is", "not set"]},
		window,
	)
	rows.sort(key=lambda row: row.modified, reverse=True)
	visible = [row for row in rows if visibility.parent_readable(row.subject_doctype, row.subject_name)]
	return {
		"journeys": [_summary(row) for row in visible[offset : offset + size]],
		"has_more": len(visible) > offset + size,
	}


@frappe.whitelist()
def runs_for_workflow(workflow, limit=25, start=0, status=None):
	"""Every run of ONE workflow, newest first — the header's run history.

	The fifth question, and the only one keyed by the WORKFLOW rather than by a record. The other four
	answer "what happened to this patient"; an author fixing a flow asks "what has this flow been doing",
	and until the inline lane started opening journeys there was nothing to answer it with.

	TWO GATES, because the leaks are different. `has_permission` on the WORKFLOW is what stops a caller
	enumerating the runs — and therefore the volume and the failure rate — of a flow they may not see;
	that is the same gate `node_counts` already applies for the same reason. Then every row is filtered
	by `visibility.parent_readable` on its own subject, so a reader who may see the workflow still sees
	only the patients they may see. `get_list` carries the first half in SQL through the journey table's
	registered permission_query_conditions; the per-row pass is that rule's single-row twin and is what
	keeps the answer correct while the visibility switch is still dormant — exactly as in
	`stuck_journeys`, and for exactly that reason.

	Paged AFTER filtering, never before: a page sliced first and filtered second returns short pages and
	a `has_more` that lies.
	"""
	if not frappe.has_permission("CRM Workflow", "read", workflow):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	size, offset = _bounded(limit, MAX_JOURNEYS), _offset(start, MAX_FILTERED_OFFSET)
	filters = {"workflow": workflow}
	if status:
		filters["status"] = status
	rows = _journey_page(filters, size + offset + 1, order_by="creation desc, name desc")
	visible = [row for row in rows if visibility.parent_readable(row.subject_doctype, row.subject_name)]
	return {
		"journeys": [_summary(row) for row in visible[offset : offset + size]],
		"has_more": len(visible) > offset + size,
	}


def node_counts(workflow, workflow_version=None):
	"""How many journeys are RESTING on each node — `{"waiting": {node: n}, "failed": {node: n}}`.

	A journey only comes to rest in two situations, because the interpreter walks a whole segment in one pass:
	it PARKS (at a Wait, or at a verb that declares `parks`, such as Distribute on a queued pool) or it DIES. Everywhere else it is present for milliseconds, so a
	count on a Route would read 0 for ever and be noise dressed as information. Running and Done are
	counted nowhere: one is passing through, the other is not anywhere.

	The two numbers are never added. They mean different things and they are read in different colours —
	a node carrying both must report both, or an author reads a real fault as a queue.

	Version-scoped: `b1` in v3 and `b1` in v4 may be different nodes, so a figure summed across versions
	describes no graph that ever existed. `workflow_version` is optional only so a caller may ask about the
	whole workflow deliberately; the canvas always passes the version it is showing.

	Scoped by `get_list`, exactly as `_journey_page` is, so the journey table's registered
	permission_query_conditions apply IN SQL rather than through a second rule written here.

	Counted by the database, through `get_list`'s own function syntax — `{"COUNT": "*", "as": "total"}`
	with a GROUP BY. Frappe refuses a raw `count(name) as total` string outright, and it is right to: the
	dict form is the platform's answer and it carries its own alias, so nothing here builds SQL or reads
	back N rows to length them.

	The signature is free to take a tick later (Phase P): a scheduled workflow will want these split by the
	tick that produced them, and that must be an added argument, not a rewrite.
	"""
	if not frappe.has_permission("CRM Workflow", "read", workflow):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	filters = {"workflow": workflow, "status": ("in", ("Parked", "Failed"))}
	if workflow_version:
		filters["workflow_version"] = workflow_version

	found = {"waiting": {}, "failed": {}}
	for row in frappe.get_list(
		JOURNEY_DT,
		filters=filters,
		fields=["status", "current_node", {"COUNT": "*", "as": "total"}],
		group_by="status, current_node",
	):
		if not row.current_node:
			continue  # a journey that died before it reached a node has nowhere to be counted
		bucket = found["waiting"] if row.status == "Parked" else found["failed"]
		bucket[row.current_node] = row.total
	return found


# The windows the canvas offers, in hours; anything else is refused rather than scanned.
TRAFFIC_WINDOWS = (24, 168, 720)
# First viewer pays, everyone else reads Redis for five minutes: a traffic count that is minutes old tells the same story.
_TRAFFIC_TTL = 300


@frappe.whitelist()
@frappe.read_only()
def node_traffic(workflow, workflow_version, hours=168):
	"""`{steps, waiting, failed}` for ONE version: steps per node in the last `hours` (cached, served by `ix_version_creation_node`) and the journeys resting on each node now, through `node_counts`."""
	if not frappe.has_permission("CRM Workflow", "read", workflow):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	hours = frappe.utils.cint(hours)
	if hours not in TRAFFIC_WINDOWS:
		frappe.throw(_("Pick one of the offered windows."))
	# The gate above is on the workflow, so the version must be that workflow's own or it would read another flow's traffic.
	if frappe.db.get_value("CRM Workflow Version", workflow_version, "workflow") != workflow:
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	key = f"tatva:workflow-traffic:{frappe.session.user}:{workflow_version}:{hours}"
	found = frappe.cache.get_value(key)
	if found is None:
		since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-hours)
		found = {
			row.node_id: row.total
			for row in frappe.get_list(
				STEP_LOG_DT,
				filters={"workflow_version": workflow_version, "creation": (">=", since)},
				fields=["node_id", {"COUNT": "*", "as": "total"}],
				group_by="node_id",
			)
		}
		frappe.cache.set_value(key, found, expires_in_sec=_TRAFFIC_TTL)
	# Resting counts are read live, never cached: a journey that just parked or failed must show at once.
	return {"steps": found, **node_counts(workflow, workflow_version)}


@frappe.whitelist()
def run_counts(workflow):
	"""How many runs one workflow has had, in total and per status, and when the last one started — the Run history cards.

	The `node_counts` shape: gated by `has_permission`, counted by `get_list`'s own `{"COUNT": "*"}` GROUP BY
	on the indexed `workflow` column. Every status the Journey's `status` Select declares comes back in its
	declared order, zero included, read off the meta through the one Select reader — never typed here.
	"""
	from tatva_connect.automation import describe

	if not frappe.has_permission("CRM Workflow", "read", workflow):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	found = {
		row.status: row
		for row in frappe.get_list(
			JOURNEY_DT,
			filters={"workflow": workflow},
			fields=["status", {"COUNT": "*", "as": "total"}, {"MAX": "creation", "as": "last_run_at"}],
			group_by="status",
		)
	}
	declared = describe._value_options("Select", frappe.get_meta(JOURNEY_DT).get_field("status").options)
	return {
		"total": sum(row.total for row in found.values()),
		"last_run_at": max((row.last_run_at for row in found.values()), default=None),
		"statuses": [
			{"status": status, "total": found[status].total if status in found else 0} for status in declared
		],
	}


def _journey_page(filters, window, order_by="modified desc"):
	"""One bounded page off the journey table through `get_list`, so the row-visibility brain's
	permission_query_conditions apply in SQL when the operator has switched them on. The
	`parent_readable` pass in the caller is the same rule's single-row twin, and is what keeps the
	answer correct while that switch is still dormant.

	The order is the caller's because the two questions sort differently: what is STUCK is newest
	activity first, what a workflow has RUN is newest run first."""
	return frappe.get_list(
		JOURNEY_DT,
		filters=filters,
		fields=_JOURNEY_FIELDS,
		order_by=order_by,
		limit=window,
		offset=0,
	)


def _summary(row):
	"""One journey as the UI needs it: its own columns, plus the two things that are only ever derived."""
	return {
		"journey": row.name,
		"workflow": row.workflow,
		# The workflow's current name, read through the one cached title reader, so a rename shows on every past run.
		"workflow_title": labels.title_of("CRM Workflow", row.workflow) or row.workflow,
		"workflow_version": row.workflow_version,
		"status": row.status,
		"current_node": row.current_node,
		# Without it the screen reads a killed journey as "currently at n3" — where it died, not where it is.
		"stop_reason": row.stop_reason,
		"subject_doctype": row.subject_doctype,
		"subject_name": row.subject_name,
		# WHO this run was about, as a person reads it. `subject_name` is a docname, so a surface that
		# printed it showed `otfteqi3e1` under a column headed Patient. Resolved through
		# `taxonomy.labels.title_of` — the ONE title reader this app already answers every other picker,
		# list and badge with, so a lead is named the same here as it is everywhere else.
		"subject_label": labels.title_of(row.subject_doctype, row.subject_name) or row.subject_name,
		"trigger_doctype": row.trigger_doctype,
		"trigger_name": row.trigger_name,
		"retry_count": row.retry_count or 0,
		"started": row.creation,
		"last_activity": row.modified,
		"waiting_on": _waiting_on(row),
		"stuck": _is_stuck(row),
		# The third derived answer; costs a query only for a journey that really failed.
		"failure": _failure(row),
	}


def _waiting_on(row):
	"""What a parked journey is waiting for — the three park columns `interpreter._park` wrote and the
	sweep wakes it by, plus whether a signal it named is actually buffered.

	`None` for a journey that is not parked: a finished journey waits on nothing, and reporting its last
	deadline would read as if it still might move.
	"""
	if row.status != "Parked":
		return None
	signal = row.awaiting_signal or None
	return {
		"resume_at": row.resume_at,
		"signal": signal,
		"correlation": row.awaiting_correlation or None,
		"signal_pending": _signal_pending(row) if signal else False,
	}


def _signal_pending(row):
	"""Is an inbox row buffered that this park would consume? Asked through the interpreter's own
	filter builder, so "would wake it" means here exactly what it means at the consume side."""
	filters = interpreter.pending_signal_filters(
		row.subject_doctype, row.subject_name, row.awaiting_signal, row.awaiting_correlation
	)
	return bool(frappe.db.exists(SIGNAL_DT, filters))


def _failure(row):
	"""Why a failed journey failed, DERIVED: the last `failed` step of its log, which is the row
	`interpreter._fail` wrote. Nothing is copied onto the journey, so this can never disagree with the log
	it is read from. `None` for a journey that has not failed."""
	if row.status != "Failed":
		return None
	rows = frappe.get_all(
		STEP_LOG_DT,
		filters={"journey": row.name, "outcome": "failed"},
		fields=["node_id", "detail", "creation"],
		order_by="name desc",
		limit=1,
	)
	return rows[0] if rows else None


def _is_stuck(row):
	"""A journey nobody will come back to: Failed (terminal by construction — `_fail` drops `active_key`
	and nothing re-drives it), or Parked with neither a clock to wake it nor a signal named to wake it
	by.

	A park that NAMES a signal is not called stuck even when no inbox row is buffered: the signal can
	still arrive, and only a TTL could say it never will. `waiting_on.signal_pending` reports that case
	as what it is instead of guessing — settling those is the waiting-tail sweep's job, not a read
	surface's.
	"""
	if row.status == "Failed":
		return True
	return row.status == "Parked" and not row.resume_at and not row.awaiting_signal


def _assert_readable(subject_doctype, subject_name):
	"""The gate. Delegates to the ONE row-visibility brain; missing and out-of-scope throw the same
	error, so the surface cannot be used to probe for record ids."""
	if not visibility.parent_readable(subject_doctype, subject_name):
		frappe.throw(_("Not found"), frappe.DoesNotExistError)


def _readable_journey(journey):
	"""One journey's columns, after gating on the record it is about. The row is read permission-free on
	purpose — it is read in order to find out WHICH subject to authorise, and the next line is the
	authorisation. A journey that does not exist and a journey on another rep's line throw identically."""
	row = frappe.db.get_value(JOURNEY_DT, journey, _JOURNEY_FIELDS, as_dict=True) if journey else None
	if not row:
		frappe.throw(_("Not found"), frappe.DoesNotExistError)
	_assert_readable(row.subject_doctype, row.subject_name)
	return row


def _bounded(value, ceiling):
	"""A caller's page size, clamped. Every query here takes a limit and no caller can lift it: a lead
	with 500 journeys must not be able to ask for all of them, nor for all of their steps."""
	try:
		size = int(value)
	except (TypeError, ValueError):
		size = 0
	return max(1, min(size or ceiling, ceiling))


def _offset(value, cap=None):
	"""The page start as a non-negative int; past `cap`, refused rather than read."""
	offset = max(0, frappe.utils.cint(value))
	if cap is not None and offset > cap:
		frappe.throw(_("That page is too far back to load. Filter the runs by status instead."), title=_("Too far back"))
	return offset
