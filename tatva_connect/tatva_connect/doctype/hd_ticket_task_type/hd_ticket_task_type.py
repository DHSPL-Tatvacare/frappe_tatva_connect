# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""What a ticket task is, such as a call back; a business line keeps its own list."""
from frappe.model.document import Document

from tatva_connect.helpdesk.classification import refuse_twin


class HDTicketTaskType(Document):
	def validate(self):
		refuse_twin(self)
