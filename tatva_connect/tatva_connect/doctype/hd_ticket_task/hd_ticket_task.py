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

	@staticmethod
	def default_list_data():
		"""The columns helpdesk's own list page opens with, asked as it asks HD Ticket; a Data cell opens the row and any other filters by itself."""
		columns = [
			{"label": "Task", "type": "Data", "key": "task_type", "width": "14rem"},
			{"label": "Ticket", "type": "Data", "key": "ticket", "width": "18rem"},
			{"label": "Due", "type": "Datetime", "key": "due_date", "width": "11rem"},
			{"label": "Status", "type": "Select", "key": "status", "width": "7rem"},
			{"label": "Assigned To", "type": "Link", "options": "User", "key": "assigned_to", "width": "11rem"},
			{"label": "Notes", "type": "Data", "key": "notes", "width": "18rem"},
		]
		return {"columns": columns, "rows": ["name", "completed_on", *(c["key"] for c in columns)]}


def on_doctype_update():
	# The reminder job reads open tasks by due date every five minutes.
	frappe.db.add_index("HD Ticket Task", ["status", "due_date"])
