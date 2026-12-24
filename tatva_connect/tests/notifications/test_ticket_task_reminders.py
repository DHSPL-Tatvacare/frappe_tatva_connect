# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Ticket task reminders, through the scheduler's own sweep, as real Notification Log rows.

  * one person's due tasks on one ticket are ONE notice, opening that ticket's Tasks tab in Helpdesk;
  * a second sweep stays quiet, and a new due date is a new warning;
  * finished and canceled tasks tell nobody;
  * Helpdesk's settings page lists only the notices an agent receives, while push is judged on every notice.
"""
import frappe
from frappe.utils import add_to_date, now_datetime

from tatva_connect.helpdesk import TASK, TASK_TYPE, TICKET
from tatva_connect.notifications import api, dispatch, events
from tatva_connect.tests.notifications import test_events as probe


class TestTicketTaskReminders(probe._Probe):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.get_doc("User", cls.user).add_roles("Agent")
		if not frappe.db.exists("HD Agent", {"user": cls.user}):
			frappe.get_doc({"doctype": "HD Agent", "user": cls.user, "agent_name": "Notif Probe"}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture

	@classmethod
	def tearDownClass(cls):
		# The probe user outlives this suite and is shared, so it goes back to being no agent.
		for name in frappe.get_all("HD Agent", filters={"user": cls.user}, pluck="name"):
			frappe.delete_doc("HD Agent", name, force=True, ignore_permissions=True)
		frappe.get_doc("User", cls.user).remove_roles("Agent")
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		probe._gates(True)
		self.kind = frappe.get_doc({"doctype": TASK_TYPE, "label": f"ZZ Reminder {frappe.generate_hash(length=6)}"}).insert(ignore_permissions=True).name  # authz-ok: tier-c — test fixture
		self.ticket = frappe.get_doc({"doctype": TICKET, "subject": "ZZ reminder probe"}).insert(ignore_permissions=True).name  # authz-ok: tier-c — test fixture

	def tearDown(self):
		# The sweep commits per person and ticket, so the fixtures outlive a rollback.
		frappe.delete_doc(TICKET, self.ticket, force=True, ignore_permissions=True)
		frappe.delete_doc(TASK_TYPE, self.kind, force=True, ignore_permissions=True)
		super().tearDown()
		frappe.db.commit()

	def a_task(self, minutes, status="Todo"):
		return frappe.get_doc({"doctype": TASK, "ticket": self.ticket, "task_type": self.kind, "assigned_to": self.user, "status": status,
		                       "due_date": add_to_date(now_datetime(), minutes=minutes)}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture

	def test_a_tickets_overdue_tasks_are_one_notice_opening_its_tasks_tab_once(self):
		for minutes in (-10, -20):
			self.a_task(minutes)
		self.a_task(-30, status="Canceled")
		events.sweep_reminders()
		events.sweep_reminders()
		rows = probe._rows(dispatch.TASK_OVERDUE)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].subject, f"Overdue: 2 tasks on ticket {self.ticket}")
		self.assertEqual((rows[0].document_type, str(rows[0].document_name)), (TICKET, str(self.ticket)))
		self.assertTrue(rows[0].link.endswith(f"/helpdesk/tickets/{self.ticket}#tasks"), rows[0].link)

	def test_a_new_due_date_is_a_new_warning(self):
		task = self.a_task(10)
		events.sweep_reminders()
		task.reload()
		task.due_date = add_to_date(now_datetime(), minutes=20)
		task.save(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		events.sweep_reminders()
		self.assertEqual(len(probe._rows(dispatch.TASK_DUE_SOON)), 2)

	def test_helpdesk_lists_only_what_an_agent_receives(self):
		frappe.set_user(self.user)
		try:
			theirs = {row["type"] for row in api.get_my_notification_settings(app="helpdesk")["grid"]}
			every = {row["type"] for row in api.get_my_notification_settings()["grid"]}
		finally:
			frappe.set_user("Administrator")
		self.assertLessEqual({dispatch.TASK_DUE_SOON, dispatch.LEAD_MOVING_SOON, dispatch.LEAD_MOVED}, theirs)
		self.assertNotIn(dispatch.MISSED_CALL, theirs)
		self.assertLess(theirs, every)
