# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""One piece of work on a ticket: its type, when it is due and who does it."""
import frappe
from frappe.model.document import Document

from tatva_connect.helpdesk import tasks


class HDTicketTask(Document):
	def validate(self):
		tasks.check_type(self)
		tasks.check_assignee(self)
		tasks.stamp(self)


def on_doctype_update():
	# The reminder job reads open tasks by due date every five minutes.
	frappe.db.add_index("HD Ticket Task", ["status", "due_date"])
