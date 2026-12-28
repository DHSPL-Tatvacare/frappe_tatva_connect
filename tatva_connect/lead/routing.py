# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""Pool routing (DA54, DA57): untouched limits for leads and tickets, waiting records woken by events, and untouched records reassigned."""
import time

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime
from frappe.utils.data import evaluate_filters

from tatva_connect import automation
from tatva_connect.helpdesk import TICKET
from tatva_connect.notifications import batch
from tatva_connect.taxonomy import labels
from tatva_connect.utils import book_drain, hold_drain, read_committed, release_drain, rollback
from tatva_connect.workflow_engine import ENGINE_SWITCH, as_system

LEAD, TASK, CALL_LOG = "CRM Lead", "CRM Task", "CRM Call Log"
REPLY, VERSION = "Communication", "Version"
# A record reassigned this many times stays with its last holder, unless its Distribute node sets its own limit.
MAX_REASSIGNS = 3
# A task of the holder's still in these statuses is untouched; the kinds of work that end it are `lead_work`.
UNTOUCHED = ("Backlog", "Todo")
OUTBOUND_CALL = "Outgoing"
# A ticket is untouched only in this status category (`HD Ticket Status.category`), so a status added later needs no code.
UNTOUCHED_CATEGORY = "Open"
STATUS_FIELD = "status"
SENT_REPLY = {"communication_type": "Communication", "sent_or_received": "Sent"}
# The pool's waiting order that reverses the queue; blank and "Oldest first" go oldest first.
NEWEST_FIRST = "Newest first"
_DRIVE = "tatva_connect.lead.routing.drive_parked"
_REASSIGN = "tatva_connect.lead.routing.reassign_if_untouched"


def wake_pool(pool, at=None):
	"""Book one pass over the pool's waiting leads (now, after commit); a booking already due keeps it, so a burst of wakes makes one job."""
	from tatva_connect.workflow_engine import interpreter, wakeups

	if frappe.db.exists(interpreter.JOURNEY_DT, _waiting(pool)):
		wakeups.schedule_on_lane(at or now_datetime(), _DRIVE, {"pool": pool}, f"pool:{pool}", only_if_earlier=True)


def drive_parked(pool):
	"""One paced pass over the pool's waiting leads, in the pool's order: each re-enters Distribute and draws again, or waits again.

	Sized like a workflow drain pass, from the site pace: at most a batch of leads and a slice of time, one pass per pool
	at a time. Leads left over book the next pass one interval out, so a shift opening on thousands of waiting leads
	hands them out in steady passes instead of one job that outlives its timeout.
	"""
	as_system()
	read_committed()
	from tatva_connect.access.doctype.tatva_platform_settings import tatva_platform_settings as pace
	from tatva_connect.workflow_engine import drain, interpreter, wakeups

	if not automation.is_enabled(ENGINE_SWITCH):
		return
	size, interval = pace.site_pace()
	later = add_to_date(now_datetime(), seconds=interval)
	key, lease = f"pool-drive:{pool}", drain.lease_for(interval)
	token = book_drain(key, lease)
	if not token:
		wake_pool(pool, at=later)  # another pass holds this pool; look again once it is done
		frappe.db.commit()
		return
	until, full = time.monotonic() + interval, False
	try:
		newest = frappe.db.get_value("Assignment Rule", pool, "waiting_order") == NEWEST_FIRST
		order = f"creation {'desc' if newest else 'asc'}"
		for name in frappe.get_all(interpreter.JOURNEY_DT, filters=_waiting(pool), order_by=order, limit=size, pluck="name"):
			if time.monotonic() >= until:
				break
			hold_drain(key, lease, token)
			# Each claim reads its own snapshot, as `wakeups.wake_due` does.
			frappe.db.commit()
			wakeups.drive_journey(name, skip_locked=True)
			frappe.db.commit()
			# A lead that waits again means nobody has room; the leads behind it would only wait again too.
			if frappe.db.exists(interpreter.JOURNEY_DT, {"name": name, **_waiting(pool)}):
				full = True
				break
	finally:
		release_drain(key, token)
	if not full:
		wake_pool(pool, at=later)  # leads left past this batch or slice; `wake_pool` books nothing once none wait
	frappe.db.commit()


def wake_pools_for(user):
	"""A rep checked in: wake every enabled pool that requires check-in and lists them."""
	from tatva_connect.lead import checkin

	for pool in sorted({row.parent for row in checkin._member_rows(user)}):
		wake_pool(pool)


def open_shifts():
	"""Runs at each shift start (`checkin.sync_shift_jobs`): ask the reps now on shift to check in, and wake every pool with waiting leads that is open now."""
	from tatva_connect.lead import checkin

	checkin.ask_at_shift_open()
	wake_open_pools()


def wake_open_pools():
	"""Wake every open pool with waiting leads: at a shift's opening, and from the */15 sweep for a pass that was lost (a restart, or killed at its job limit)."""
	from tatva_connect.workflow_engine import interpreter

	pools = frappe.get_all(
		interpreter.JOURNEY_DT, filters={"status": "Parked", "awaiting_signal": _signal()}, pluck="awaiting_correlation", distinct=True
	)
	for pool in pools:
		rule = frappe.get_cached_doc("Assignment Rule", pool) if pool and frappe.db.exists("Assignment Rule", pool) else None
		if rule and not rule.disabled and rule.open_window()[0]:
			wake_pool(pool)


def has_room(rule, user):
	"""Does `user` hold fewer untouched records from this pool than its limit; a pool with no limit set always has room (DA57)."""
	limit = cint(rule.get("max_untouched"))
	return not limit or untouched_count(rule.name, user) < limit


def untouched_count(pool, user):
	"""Records the pool gave `user` that they still hold and have not worked."""
	return untouched_counts(pool, [user]).get(user, 0)


def untouched_counts(pool, users):
	"""`untouched_count` for many reps at once."""
	counts = {}
	for user, _record in untouched_pairs(pool, users):
		counts[user] = counts.get(user, 0) + 1
	return counts


def untouched_pairs(pool, users, records=None):
	"""`(user, record)` the pool gave `users` that they still hold and have not worked: what they hold of the pool's Document Type, less any with their `lead_work` on it."""
	kind = frappe.get_cached_value("Assignment Rule", pool, "document_type")
	if not users or kind not in UNTOUCHED_OF:
		return set()
	held = {(r.allocated_to, r.reference_name): r.creation for r in UNTOUCHED_OF[kind](pool, users, records).run(as_dict=True)}
	if not held:
		return set()
	names = list({record for _user, record in held})
	worked = set()
	for doctype, work in lead_work().items():
		if work["of"] != kind:
			continue
		for row in frappe.get_all(doctype, filters={**work["worked"], work["record"]: ["in", names], work["by"]: ["in", list(users)]},
		                          fields=[f"{work['by']} as user", f"{work['record']} as record", "creation"]):
			pair = (row.user, row.record)
			if pair in held and (not work["since_held"] or row.creation >= held[pair]):
				worked.add(pair)
	return set(held) - worked


def _held_leads(pool, users, leads=None):
	"""The pool's leads `users` hold with a task of theirs on it still Backlog or Todo."""
	# This pool's open ToDos joined to the holder's untouched tasks: ToDo (allocated_to, assignment_rule, creation), then CRM Task by reference_docname.
	todo, task = frappe.qb.DocType("ToDo"), frappe.qb.DocType(TASK)
	query = (
		frappe.qb.from_(todo).join(task).on((task.reference_docname == todo.reference_name) & (task.assigned_to == todo.allocated_to))
		.select(todo.allocated_to, todo.reference_name, todo.creation).distinct()
		.where(todo.allocated_to.isin(list(users)) & (todo.assignment_rule == pool) & (todo.status == "Open") & (todo.reference_type == LEAD))
		.where((task.reference_doctype == LEAD) & task.status.isin(UNTOUCHED))
	)
	return query.where(todo.reference_name.isin(list(leads))) if leads else query


def _held_tickets(pool, users, tickets=None):
	"""The pool's tickets `users` hold that are still in the untouched status category."""
	# ToDo (allocated_to, assignment_rule, creation), then HD Ticket by primary key.
	todo, ticket = frappe.qb.DocType("ToDo"), frappe.qb.DocType(TICKET)
	query = (
		frappe.qb.from_(todo).join(ticket).on(ticket.name == todo.reference_name)
		.select(todo.allocated_to, todo.reference_name, todo.creation)
		.where(todo.allocated_to.isin(list(users)) & (todo.assignment_rule == pool) & (todo.status == "Open") & (todo.reference_type == TICKET))
		.where(ticket.status_category == UNTOUCHED_CATEGORY)
	)
	return query.where(todo.reference_name.isin(list(tickets))) if tickets else query


# The untouched records a person holds from a pool, by the pool's Document Type; a type not named here has no limit and no Reassign after.
UNTOUCHED_OF = {LEAD: _held_leads, TICKET: _held_tickets}


def lead_work():
	"""What counts as working a record a pool gave someone, by doctype: the record type it works, that record's field, who did it, the filters that mean worked, and whether only work after they got the record counts; a new kind is one entry here plus its on_update line in hooks.py (frappe runs on_update on insert too, and `saved_by` names the doctype hooked when it is another), locked by a test."""
	return {
		TASK: {"of": LEAD, "record": "reference_docname", "by": "assigned_to", "worked": {"reference_doctype": LEAD, "status": ["not in", UNTOUCHED]}, "since_held": False},
		CALL_LOG: {"of": LEAD, "record": "reference_docname", "by": "caller", "worked": {"reference_doctype": LEAD, "type": OUTBOUND_CALL}, "since_held": True},
		REPLY: {"of": TICKET, "record": "reference_name", "by": "user", "worked": {"reference_doctype": TICKET, **SENT_REPLY}, "since_held": True},
		# A Version row holds each changed field as ["field",old,new]; its owner is who changed it.
		VERSION: {"of": TICKET, "record": "docname", "by": "owner", "worked": {"ref_doctype": TICKET, "data": ["like", f'%["{STATUS_FIELD}",%']},
		          "since_held": True, "saved_by": TICKET},
	}


def movable(rule):
	"""Would the move act on this pool's records at all: the engine is on and the pool is Credit Weighted; the move and its warning both ask."""
	from tatva_connect.lead.assignment_rule import CREDIT_WEIGHTED

	return automation.is_enabled(ENGINE_SWITCH) and rule.rule == CREDIT_WEIGHTED


def on_lead_work(doc, method=None):
	"""on_update of every `lead_work` doctype (insert included): a row that just became someone's work on a record changes their card and gives the pools that gave it them room; wake those pools' waiting records."""
	if doc.doctype == TICKET:
		return _on_ticket_status(doc)
	work = lead_work().get(doc.doctype)
	if not work or not _is_work(doc, work):
		return
	before = doc.get_doc_before_save()
	if before and _is_work(before, work) and before.get(work["by"]) == doc.get(work["by"]):
		return  # counted when it first became their work
	_give_room(work["of"], doc.get(work["record"]), [doc.get(work["by"])])


def _on_ticket_status(doc):
	"""A ticket's status changed: its holder worked it, or it left the untouched category whoever moved it, so its holders may have room."""
	before = doc.get_doc_before_save()
	if not before or before.get(STATUS_FIELD) == doc.get(STATUS_FIELD):
		return
	holders = frappe.get_all("ToDo", filters=_from_a_pool(TICKET, doc.name), pluck="allocated_to")  # authz-ok: tier-a — engine read on the ticket's own save
	_give_room(TICKET, doc.name, set(holders))


def _give_room(doctype, name, users):
	"""`users` just worked, or no longer owe, the record: refresh their cards and wake the pools that gave it them."""
	from tatva_connect.lead import checkin

	for user in users:
		checkin.tell_card(user)  # a record just worked may lift their untouched-limit pause
	if not users or not automation.is_enabled(ENGINE_SWITCH):
		return
	pools = frappe.get_all("ToDo", filters={**_from_a_pool(doctype, name), "allocated_to": ["in", list(users)]}, pluck="assignment_rule")
	for pool in set(pools):
		wake_pool(pool)


def _from_a_pool(doctype, name):
	"""ToDo filters: the record's open assignments that a pool made."""
	return {"reference_type": doctype, "reference_name": name, "status": "Open", "assignment_rule": ["is", "set"]}


def _is_work(doc, work):
	return bool(doc.get(work["by"]) and doc.get(work["record"])) and evaluate_filters(doc, work["worked"])


def reassign_record(journey):
	"""`(doctype, name)` a journey row's check is about; a check booked before the two columns existed names neither and is its lead's."""
	return journey.reassign_doctype or LEAD, journey.reassign_name or journey.subject_name


def book_reassign(journey, doctype, name, seconds, at=None, limit=None):
	"""Save on the journey which record to check and when (and, on the first booking, its node's move limit) and book that job; the 15-minute sweep runs it if Redis loses the job."""
	from tatva_connect.workflow_engine import interpreter, wakeups

	seconds = cint(seconds)
	if not journey or seconds <= 0:
		return
	# Whole seconds, as RQ keeps a job's time: a fraction would let the job wake a moment early and find the check not yet due.
	at = get_datetime(at or add_to_date(now_datetime(), seconds=seconds)).replace(microsecond=0)
	values = {"reassign_doctype": doctype, "reassign_name": name, "reassign_at": at, "reassign_after": seconds, **({"reassign_limit": limit} if limit else {})}
	frappe.db.set_value(interpreter.JOURNEY_DT, journey, values, update_modified=False)  # authz-ok: tier-a — workflow engine, queue context
	wakeups.schedule_on_lane(at, _REASSIGN, {"journey": journey}, f"reassign:{name}")


def reassign_if_untouched(journey):
	"""Move the record to the pool's next member if its holder has not worked it, at most its node's limit (`MAX_REASSIGNS` when blank) times."""
	as_system()
	if not automation.is_enabled(ENGINE_SWITCH):
		return
	# A hand-off is the engine's own write, as a draw inside a journey is, so it starts no other workflow.
	frappe.flags.in_workflow = True
	try:
		_reassign(journey)
	finally:
		frappe.flags.in_workflow = False


def _reassign(journey):
	from tatva_connect.lead import assignment
	from tatva_connect.workflow_engine import interpreter

	# Locks the journey row, so the job and the sweep never both move the record.
	due = frappe.db.get_value(interpreter.JOURNEY_DT, journey, ["subject_name", "reassign_doctype", "reassign_name", "reassign_at", "reassign_after", "reassign_limit", "batch_doctype", "batch_name"], as_dict=True, for_update=True)
	if not (due and due.reassign_at and due.reassign_at <= now_datetime()):
		return
	(doctype, name), seconds = reassign_record(due), due.reassign_after
	# Locks the holder's ToDo, so a manual reassign at the same moment waits for this check.
	held = frappe.db.get_value(
		"ToDo", _from_a_pool(doctype, name),
		["allocated_to", "assignment_rule"], as_dict=True, for_update=True,
	)
	if not held or assignment.current_assignees(doctype, name) != [held.allocated_to] or not untouched_pairs(held.assignment_rule, [held.allocated_to], [name]):
		return _stop_reassign(journey)
	pool = held.assignment_rule
	limit = cint(due.reassign_limit) or MAX_REASSIGNS
	if _reassigns(pool, doctype, name) >= limit or not frappe.db.exists("Assignment Rule", pool):
		return _stop_reassign(journey)
	rule = frappe.get_doc("Assignment Rule", pool)
	if not movable(rule):
		return _stop_reassign(journey)
	is_open, opens_at = rule.open_window() if rule.keeps_hours() else (True, None)
	if not is_open:
		# If no shift will open the pool, the checks stop.
		return book_reassign(journey, doctype, name, seconds, at=opens_at) if opens_at else _stop_reassign(journey)
	doc = frappe.get_doc(doctype, name).as_dict()
	user = None if rule.is_rule_not_applicable_today() else rule.get_credit_weighted_user(doc, exclude=held.allocated_to)
	if not user:
		return book_reassign(journey, doctype, name, seconds)
	# Written as core's `do_assignment` writes a pick; `tasks.on_lead_reassignment_handover` moves a lead's open tasks with it.
	note = frappe.render_template(rule.description, doc, restrict_globals=True) if rule.description else _("Reassigned: not worked in time")
	with batch.holding(due.batch_doctype, due.batch_name):  # a hand-off is a step of the journey, so its bulk action tells it
		assignment.assign_for_system(doctype, name, user, replace=True, note=note, assignment_rule=pool)
		_tell_moved(held.allocated_to, doctype, name)
	# The owner moves with the lead only when the pool chose it, so an owner a person chose stays.
	if doctype == LEAD and doc.lead_owner == held.allocated_to and automation.is_enabled(assignment.OWNER_FROM_RULE):
		assignment.move_owner(name, user, displaced=True)
	if _reassigns(pool, doctype, name) >= limit:
		return _stop_reassign(journey)
	book_reassign(journey, doctype, name, seconds)


def reassign_due():
	"""Run past-due reassign checks, oldest first, each committing on its own so one failure never stops the rest; stops at the sweep's slice so the steps after it still run."""
	from tatva_connect.utils import due_now
	from tatva_connect.workflow_engine import interpreter, thresholds

	until = time.monotonic() + thresholds.DRAIN_INTERVAL_SECONDS
	for journey in due_now(interpreter.JOURNEY_DT, "reassign_at", order_by="reassign_at asc", limit=thresholds.SWEEP_PAGE, pluck="name"):
		if time.monotonic() >= until:
			return  # the next sweep takes the rest, oldest first
		frappe.db.commit()
		try:
			reassign_if_untouched(journey)
			frappe.db.commit()
		except Exception:
			rollback()
			frappe.log_error(title="routing: reassign check failed", reference_doctype=interpreter.JOURNEY_DT, reference_name=journey)


def _stop_reassign(journey):
	"""Clear the check, so it never runs again."""
	from tatva_connect.workflow_engine import interpreter

	frappe.db.set_value(interpreter.JOURNEY_DT, journey, "reassign_at", None, update_modified=False)  # authz-ok: tier-a — workflow engine, queue context


def _tell_moved(holder, doctype, name):
	"""The person the record was taken from hears it once, or once per wave inside a batch, as an assignment is told; a failed notice never undoes the move."""
	from tatva_connect.notifications import dispatch

	frappe.db.savepoint("lead_moved_notice")
	try:
		if batch.covers():
			return batch.count(holder, doctype, name, kind=dispatch.LEAD_MOVED)
		dispatch.notify(dispatch.LEAD_MOVED, [holder], actor="Administrator", text=_("Moved to another {1}, not worked in time: {0}").format(labels.title_of(doctype, name) or name, batch.member(doctype)),
		                source=(doctype, name), target=(doctype, name))
	except Exception:
		frappe.db.rollback(save_point="lead_moved_notice")
		frappe.log_error(title="routing: lead moved notice failed", reference_doctype=doctype, reference_name=name)


def _reassigns(pool, doctype, name):
	"""How often the pool's record changed hands: its ToDos from this pool that were cancelled. Derived, never stored."""
	return frappe.db.count("ToDo", {"reference_type": doctype, "reference_name": name, "assignment_rule": pool, "status": "Cancelled"})


def _waiting(pool=None):
	"""Runs parked in a Distribute step until someone in `pool` (any pool when None) can take their record."""
	return {"status": "Parked", "awaiting_signal": _signal(), **({"awaiting_correlation": pool} if pool else {})}


def _signal():
	from tatva_connect.automation.actions import POOL_SIGNAL

	return POOL_SIGNAL
