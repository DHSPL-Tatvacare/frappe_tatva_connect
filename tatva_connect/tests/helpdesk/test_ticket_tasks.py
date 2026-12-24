# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A ticket's tasks live and die with the ticket, and are seen exactly by whoever sees it.

What is asserted:

  * with tickets restricted, only an agent who can open the ticket lists, opens, adds or is given its task; a rep and a portal customer see none;
  * a task takes only a type its ticket's business line offers, and only an active agent who can open the ticket;
  * Done records when, and reopening clears it;
  * a merge moves open tasks to the ticket that lives on, across business lines, and leaves finished ones;
  * a ticket with tasks can be deleted, and its tasks go with it;
  * a separation hands a leaver's open ticket tasks to the next agent.

Run:
    bench --site dev.localhost run-tests --app tatva_connect \\
        --module tatva_connect.tests.helpdesk.test_ticket_tasks
"""
import frappe
from frappe.tests import IntegrationTestCase, set_user
from frappe.utils import add_to_date, now_datetime

from tatva_connect.access import separation
from tatva_connect.helpdesk import TASK, TASK_TYPE, TICKET
from tatva_connect.helpdesk.pickers import ticket_pickers
from tatva_connect.lead import assignment
from tatva_connect.tests.workflow_engine import fixtures as fx

GOODFLIP = ("Goodflip", "India", "Inside-Sales")
ANAYA = ("Goodflip-Care", "Anaya", "Nivolumab")


def an_agent(label):
	user = fx.rep(label, "Agent")
	frappe.get_doc({"doctype": "HD Agent", "user": user, "agent_name": user}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture
	return user


class _TicketTaskCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for axes in (GOODFLIP, ANAYA):
			if not frappe.db.exists("CRM Grain", "::".join(axes)):
				raise cls.skipTest(cls, f"this bench has no grain {'::'.join(axes)}")
		cls.agent, cls.other = an_agent("task-one"), an_agent("task-two")

	def setUp(self):
		self.any_line, self.goodflip, self.anaya = (self.a_type(axes) for axes in (("", "", ""), GOODFLIP, ANAYA))
		self.ticket = self.a_ticket(GOODFLIP)
		assignment.assign(TICKET, self.ticket, self.agent)  # so the agent opens it whether or not tickets are restricted

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def a_type(self, axes):
		vertical, group, program = axes
		return frappe.get_doc({"doctype": TASK_TYPE, "label": "ZZ Call back", "vertical": vertical, "group": group, "program": program}).insert().name

	def a_ticket(self, axes):
		return frappe.get_doc({"doctype": TICKET, "subject": "ZZ task probe", "raised_by": "task.probe@example.test",
		                       "custom_vertical": axes[0], "custom_group": axes[1], "custom_current_program": axes[2]}).insert().name

	def a_task(self, **values):
		return frappe.get_doc({"doctype": TASK, "ticket": self.ticket, "task_type": self.goodflip, "assigned_to": self.agent,
		                       "due_date": add_to_date(now_datetime(), days=1), **values}).insert()


class TestTicketTasks(_TicketTaskCase):
	def restrict_tickets(self):
		"""Each agent opens only their own and their team's tickets, through HD Settings' own save."""
		for clear in (lambda: frappe.clear_document_cache("HD Settings", "HD Settings"), lambda: frappe.db.value_cache.clear()):
			self.addCleanup(clear)
		settings = frappe.get_single("HD Settings")
		settings.update({"restrict_tickets_by_agent_group": 1, "do_not_restrict_tickets_without_an_agent_group": 0})
		settings.save()

	def seen_by(self, user, name):
		task = frappe.get_doc(TASK, name)
		with set_user(user):
			opened = bool(frappe.has_permission(TASK, "read", doc=task))
			listed = bool(frappe.has_permission(TASK, "read") and frappe.get_list(TASK, filters={"name": name}, pluck="name"))
		self.assertEqual(listed, opened, "the list and the record give one answer")
		return opened

	def test_only_who_opens_the_ticket_sees_adds_or_is_given_its_task(self):
		self.restrict_tickets()
		task = self.a_task().name
		self.assertTrue(self.seen_by(self.agent, task))
		self.assertFalse(self.seen_by(self.other, task), "an agent of no team on this ticket")
		for user in (fx.rep("task-rep"), fx.rep("task-portal", "HD Customer")):
			self.assertFalse(self.seen_by(user, task), user)
		with set_user(self.other):
			self.assertRaises(frappe.PermissionError, self.a_task)
		self.assertRaises(frappe.ValidationError, self.a_task, assigned_to=self.other)
		with set_user(self.agent):
			self.a_task()

	def test_the_picker_and_the_save_offer_the_same_types(self):
		offered = set(frappe.get_all(TASK_TYPE, filters={**ticket_pickers(self.ticket)["task_type"], "label": "ZZ Call back"}, pluck="name"))
		self.assertEqual(offered, {self.goodflip, self.any_line})
		self.a_task(task_type=self.any_line)
		self.assertRaises(frappe.ValidationError, self.a_task, task_type=self.anaya)

	def test_only_an_active_agent_who_can_open_the_ticket_is_given_its_task(self):
		self.assertRaises(frappe.ValidationError, self.a_task, assigned_to=fx.rep("task-not-agent"))
		self.assertRaises(frappe.MandatoryError, self.a_task, due_date=None)

	def test_done_records_when_and_reopening_clears_it(self):
		task = self.a_task()
		task.status = "Done"
		task.save()
		self.assertIsNotNone(task.completed_on)
		task.status = "Todo"
		task.save()
		self.assertIsNone(task.completed_on)

	def test_a_merge_across_lines_moves_open_tasks_and_leaves_finished_ones(self):
		from helpdesk.helpdesk.doctype.hd_ticket.api import merge_ticket

		still_open, finished = self.a_task().name, self.a_task(status="Done").name
		target = self.a_ticket(ANAYA)
		merge_ticket(self.ticket, target)
		self.assertEqual(str(frappe.db.get_value(TASK, still_open, "ticket")), str(target))
		self.assertEqual(str(frappe.db.get_value(TASK, finished, "ticket")), str(self.ticket))
		moved = frappe.get_doc(TASK, still_open)
		moved.status = "Done"
		moved.save()  # its old line's type still stands, so the moved task can be finished

	def test_a_ticket_with_tasks_can_be_deleted(self):
		task = self.a_task().name
		frappe.delete_doc(TICKET, self.ticket)
		self.assertFalse(frappe.db.exists(TASK, task))


class TestASeparationHandsOverTicketTasks(_TicketTaskCase):
	def tearDown(self):
		# Each hand-over row commits alone, so every fixture is deleted, never rolled back.
		frappe.set_user("Administrator")
		frappe.delete_doc(TICKET, self.ticket, force=True)
		for kind in (self.any_line, self.goodflip, self.anaya):
			frappe.delete_doc(TASK_TYPE, kind, force=True)
		frappe.db.delete("ToDo", {"allocated_to": ["in", (self.agent, self.other)]})
		for user in (self.agent, self.other):
			frappe.delete_doc("HD Agent", user, force=True)
			frappe.delete_doc("User", user, force=True)
		frappe.db.commit()

	def test_a_leavers_open_tasks_go_to_the_next_agent_and_finished_ones_stay(self):
		task, finished = self.a_task().name, self.a_task(status="Done").name
		self.assertEqual(separation.held(self.agent).get(TASK), {task})
		assignment.assign(TICKET, self.ticket, self.other)  # the ticket moves first, as a separation orders it
		frappe.db.commit()
		out = separation._DOORS[TASK](TASK, [task], self.other, self.agent)
		self.assertEqual((out["succeeded"], out["failed"]), (1, 0))
		self.assertEqual(frappe.db.get_value(TASK, task, "assigned_to"), self.other)
		self.assertEqual(frappe.db.get_value(TASK, finished, "assigned_to"), self.agent)
