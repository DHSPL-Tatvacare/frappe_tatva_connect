"""Ticket task reminders: the lead task reminder's own job, notices and lead times, read off HD Ticket Task; one notice per person and ticket, opening its Tasks tab."""
from itertools import groupby

import frappe
from frappe import _

from tatva_connect.helpdesk import TASK, TASK_TYPE, TICKET, tasks
from tatva_connect.notifications import deep_link, dispatch, events
from tatva_connect.taxonomy import labels

_STAMPS = dict(zip((dispatch.TASK_DUE_SOON, dispatch.TASK_OVERDUE), tasks.REMINDER_STAMPS, strict=True))
_PHRASES = {
	dispatch.TASK_DUE_SOON: ("Due soon: {0} on ticket {1}", "Due soon: {0} tasks on ticket {1}"),
	dispatch.TASK_OVERDUE: ("Overdue: {0} on ticket {1}", "Overdue: {0} tasks on ticket {1}"),
}
TAB = "#tasks"  # the Tasks tab's hash on a Helpdesk ticket


def sweep():
	"""Both reminders; a failure is logged and never reaches the lead reminders that share this job."""
	for bell_type in _STAMPS:
		try:
			for person, due, _until, _after in events.due_by_person(bell_type, _pending):
				for ticket, rows in groupby(sorted(due, key=lambda t: t.ticket), key=lambda t: t.ticket):
					_tell(bell_type, person, ticket, list(rows))
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="Notifications: ticket task reminders", message=f"{bell_type}\n{frappe.get_traceback()}")


def _pending(bell_type, before, after):
	return events.unstamped(TASK, _STAMPS[bell_type], before, after, [["status", "=", tasks.OPEN]], ["name", "ticket", "task_type", "assigned_to", "due_date"])


def _tell(bell_type, person, ticket, rows):
	"""One notice for the person's tasks on this ticket, then their stamps, in one transaction so one bad ticket never stops the run."""
	single, many = _PHRASES[bell_type]
	one = rows[0] if len(rows) == 1 else None
	text = _(single).format(labels.title_of(TASK_TYPE, one.task_type) or one.task_type, ticket) if one else _(many).format(len(rows), ticket)
	try:
		dispatch.notify(
			bell_type, [person], actor="Administrator", text=text,
			source=(TASK, one.name if one else None), target=(TICKET, ticket), link=deep_link.app_url(TICKET, ticket) + TAB,
		)
		# Stamped whether or not the person ticked it, as lead tasks are, so an unticked person's tasks never crowd the capped read.
		for row in rows:
			frappe.db.set_value(TASK, row.name, _STAMPS[bell_type], row.due_date, update_modified=False)  # authz-ok: tier-a — scheduler, the reminder's own stamp
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Notifications: ticket task reminder", message=f"{bell_type} person={person} ticket={ticket}\n{frappe.get_traceback()}")
