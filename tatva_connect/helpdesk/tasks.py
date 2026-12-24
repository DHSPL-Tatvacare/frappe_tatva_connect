"""Ticket tasks: who may see one, what a save must hold, and what happens to them when their ticket merges or goes."""
import frappe
from frappe import _
from frappe.utils import now_datetime

from tatva_connect.access import visibility
from tatva_connect.helpdesk import TASK, TASK_TYPE, TICKET
from tatva_connect.propagate import fail_safe
from tatva_connect.taxonomy import grain, labels

OPEN, DONE = "Todo", "Done"
# The due date each reminder was last sent for; a new assignee clears both.
REMINDER_STAMPS = ("due_soon_notified_for", "overdue_notified_for")
WAITING = "awaits_next_agent"  # its agent was taken off the ticket and nobody holds it yet


# -- access: a task is seen exactly when its ticket is, by the ticket's own rule ------------------------------------

def get_task_permission_query_conditions(user=None):
	"""Not a row in `visibility.SCOPED`: that registry admits every System Manager, and helpdesk's own ticket rule does not."""
	return visibility.child_condition(TASK, "ticket", TICKET, user)


def has_task_permission(doc, ptype, user):
	return visibility.parent_readable(TICKET, doc.get("ticket"), user)


# -- the save -------------------------------------------------------------------------------------------------------

def type_filters(axes):
	"""The task types a ticket of this business line offers, as filters; the picker and the save read the same ones."""
	return {"disabled": 0, **grain.line_filters(TASK_TYPE, axes)}


def check_type(doc):
	"""A type picked or changed must be one its ticket offers; one already saved stands, however its setup changes later."""
	if not doc.task_type or not doc.has_value_changed("task_type"):
		return
	axes = grain.own_of(frappe.get_cached_doc(TICKET, doc.ticket))
	# get_all as the picker asks, never db.exists: only frappe's list engine reads a NULL line field as blank (every line).
	if not frappe.get_all(TASK_TYPE, filters={**type_filters(axes), "name": doc.task_type}, limit=1):  # authz-ok: tier-a — a line check inside the task's own save
		frappe.throw(_("{0} is not a task type this ticket offers. Pick one from its list.").format(frappe.bold(labels.title_of(TASK_TYPE, doc.task_type) or doc.task_type)))


def check_assignee(doc):
	"""Only an active agent who can open the ticket can be given its task."""
	from helpdesk.utils import is_agent

	who = doc.assigned_to
	if not who or not doc.has_value_changed("assigned_to"):
		return
	if not (frappe.db.get_value("User", who, "enabled") and is_agent(who)):
		frappe.throw(_("{0} is not an active agent. Pick another.").format(frappe.bold(who)))
	if not visibility.parent_readable(TICKET, doc.ticket, who):
		frappe.throw(_("{0} cannot open this ticket. Pick someone who can.").format(frappe.bold(who)))


def stamp(doc):
	"""When it was done, and a clean slate for a new assignee."""
	if doc.status != DONE:
		doc.completed_on = None
	elif doc.has_value_changed("status"):
		doc.completed_on = now_datetime()
	if not doc.is_new() and doc.has_value_changed("assigned_to"):
		doc.update({WAITING: 0, **dict.fromkeys(REMINDER_STAMPS)})


# -- the ticket's own life ------------------------------------------------------------------------------------------

def follow_merge(ticket, method=None):
	"""HD Ticket on_update: a merged ticket's open tasks move to the ticket that lives on, each with its type, so a merge across lines is never refused."""
	if not (ticket.is_merged and ticket.has_value_changed("is_merged")):
		return
	if target := ticket.get_merge_target():
		frappe.db.set_value(TASK, {"ticket": ticket.name, "status": OPEN}, "ticket", target)  # authz-ok: tier-a — inside the merge, which asked write on both tickets
		if holders := _holders(target):
			_give(target, holders[0], {WAITING: 1})


def _holders(ticket):
	"""Who holds the ticket now, newest first."""
	return frappe.get_all("ToDo", filters={"reference_type": TICKET, "reference_name": ticket, "status": "Open"}, pluck="allocated_to", order_by="creation desc")  # authz-ok: tier-a — inside a merge or an assignment, which asked the ticket's permission


def _give(ticket, who, which):
	"""The ticket's open tasks matching `which` become `who`'s, reminded afresh."""
	frappe.db.set_value(TASK, {"ticket": ticket, "status": OPEN, **which}, {"assigned_to": who, WAITING: 0, **dict.fromkeys(REMINDER_STAMPS)})  # authz-ok: tier-a — same


# PROPAGATE (@fail_safe): the assignment is the agent's act; a task not moved stays on the ticket, where any agent can hand it on.
@fail_safe(applies=lambda todo: todo.reference_type == TICKET and todo.status in ("Open", "Cancelled"))
def follow_holder(todo, method=None):
	"""ToDo on_update, which frappe runs on insert too: an agent taken off a ticket leaves their open tasks to its newest holder; with none, they wait for the next one (helpdesk removes, then adds). An agent added beside another moves nothing."""
	ticket, who, before = todo.reference_name, todo.allocated_to, todo.get_doc_before_save()
	if todo.status == "Open":
		if todo.has_value_changed("status"):
			_give(ticket, who, {WAITING: 1})
		return
	if not before or before.status != "Open":
		return  # frappe's `assign_to.clear` saves every ToDo of the ticket again, those of agents long gone too
	holders = _holders(ticket)
	if holders and who not in holders:
		_give(ticket, holders[0], {"assigned_to": who})
	elif not holders:
		frappe.db.set_value(TASK, {"ticket": ticket, "status": OPEN, "assigned_to": who}, WAITING, 1)  # authz-ok: tier-a — inside the assignment, which asked the ticket's permission


def drop_with(ticket, method=None):
	"""HD Ticket on_trash: a deleted ticket takes its tasks with it; frappe would otherwise refuse the delete for the link."""
	for name in frappe.get_all(TASK, filters={"ticket": ticket.name}, pluck="name"):  # authz-ok: tier-a — inside the ticket's own delete, which asked its permission
		frappe.delete_doc(TASK, name, ignore_permissions=True)  # authz-ok: tier-a — same
