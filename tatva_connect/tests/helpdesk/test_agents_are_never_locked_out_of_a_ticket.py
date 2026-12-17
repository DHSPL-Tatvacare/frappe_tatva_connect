# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Helpdesk's ticket locks are a portal customer's alone: an agent changes any field, description included, and a customer cannot."""

import frappe
from frappe.tests import set_user

from tatva_connect.access import lockdown
from tatva_connect.helpdesk import TICKET
from tatva_connect.tests.workflow_engine import fixtures as fx


class TestAgentsAreNeverLockedOutOfATicket(fx.PoolTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.agent, cls.customer = fx.rep("tkt-free", "Agent"), fx.rep("tkt-portal", "HD Customer")
		fx.pool([(cls.agent, 1, None)])
		frappe.get_doc({"doctype": "HD Agent", "user": cls.agent, "agent_name": cls.agent}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture

	def setUp(self):
		super().setUp()
		with set_user(self.customer):
			self.ticket = frappe.get_doc({"doctype": TICKET, "subject": "ZZ lock", "description": "As the customer typed it"}).insert().name
		self.priority = frappe.get_all("HD Ticket Priority", filters={"name": ["!=", frappe.db.get_value(TICKET, self.ticket, "priority") or ""]},
		                               pluck="name", limit=1)[0]

	def change(self, user, **values):
		with set_user(user):
			doc = frappe.get_doc(TICKET, self.ticket)
			doc.update(values)
			doc.save()
		return frappe.db.get_value(TICKET, self.ticket, list(values), as_dict=True)

	def test_an_agent_changes_every_level_and_the_description_after_a_permission_rebuild(self):
		frappe.db.set_default(f"ledger_hash:{TICKET}", "")  # the next apply rebuilds this doctype from the ledger
		lockdown.apply()
		values = {"priority": self.priority, "summary": "An agent's note", "description": "Corrected by the agent"}
		saved = self.change(self.agent, **values)
		self.assertEqual((saved.priority, saved.summary), (values["priority"], values["summary"]))
		self.assertIn("Corrected by the agent", saved.description)

	def test_a_customer_cannot_change_the_priority(self):
		before = frappe.db.get_value(TICKET, self.ticket, "priority")
		with self.assertRaises(frappe.PermissionError):
			self.change(self.customer, priority=self.priority)
		self.assertEqual(frappe.db.get_value(TICKET, self.ticket, "priority"), before)

	def reply(self, **values):
		with set_user(self.customer):
			doc = frappe.get_doc(TICKET, self.ticket)
			doc.update(values)
			doc.create_communication_via_contact("Any news?")

	def test_a_customer_reply_carries_no_other_change(self):
		before = frappe.db.get_value(TICKET, self.ticket, ["priority", "via_customer_portal"])
		self.reply(priority=self.priority, via_customer_portal=0)
		self.assertEqual(frappe.db.get_value(TICKET, self.ticket, ["priority", "via_customer_portal"]), before)

	def test_a_plain_customer_reply_is_accepted(self):
		self.reply()
		self.assertTrue(frappe.db.exists("Communication", {"reference_doctype": TICKET, "reference_name": self.ticket, "content": ["like", "%Any news?%"]}))
