# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A ticket's tasks live and die with the ticket, and are seen exactly by whoever sees it.

What is asserted:

  * with tickets restricted, only an agent who can open the ticket lists, opens, adds or is given its task; a rep and a portal customer see none;
  * a task takes only a type its ticket's business line offers, and only an active agent who can open the ticket;
  * Done records when, and reopening clears it;
  * a merge moves open tasks to the ticket that lives on, across business lines, and leaves finished ones;
  * a ticket with tasks can be deleted, and its tasks go with it;
  * a ticket handed to another agent takes the open tasks of the agent taken off, by helpdesk's own two calls; a second agent moves nothing;
  * helpdesk's list page gets its columns, and each task's type and ticket by name; Task Status shows and filters the same tasks;
  * a separation hands over a leaver's open tasks, with their ticket or on their own.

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
LABEL = f"ZZ Task type {frappe.generate_hash(length=6)}"  # its own name, so a bench with a type of the same name does not collide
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

	def setUp(self):
		self.agent, self.other = an_agent("task-one"), an_agent("task-two")  # per test: the rollback takes them too
		self.any_line, self.goodflip, self.anaya = (self.a_type(axes) for axes in (("", "", ""), GOODFLIP, ANAYA))
		self.ticket = self.a_ticket(GOODFLIP)
		assignment.assign(TICKET, self.ticket, self.agent)  # so the agent opens it whether or not tickets are restricted

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def a_type(self, axes):
		vertical, group, program = axes
		return frappe.get_doc({"doctype": TASK_TYPE, "label": LABEL, "vertical": vertical, "group": group, "program": program}).insert().name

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
		offered = set(frappe.get_all(TASK_TYPE, filters={**ticket_pickers(self.ticket)["task_type"], "label": LABEL}, pluck="name"))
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

		frappe.db.set_single_value("HD Settings", "skip_email_workflow", 1)  # helpdesk's own switch: a merge replies to the customer by email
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


class TestTicketTasksFollowTheTicketsAgent(_TicketTaskCase):
	def holder_of(self, task):
		return frappe.db.get_value(TASK, task, "assigned_to")

	def test_swapping_the_agent_moves_their_open_tasks_and_a_second_agent_moves_none(self):
		from frappe.desk.form import assign_to
		from helpdesk.api.doc import remove_assignments

		third = an_agent("task-three")
		task, finished = self.a_task().name, self.a_task(status="Done").name
		specialist = self.a_task(assigned_to=third).name if not frappe.db.get_single_value("HD Settings", "restrict_tickets_by_agent_group") else None
		frappe.db.set_value(TASK, task, "due_soon_notified_for", now_datetime())
		assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [self.other]})
		self.assertEqual(self.holder_of(task), self.agent, "a second agent beside the first moves nothing")
		remove_assignments(TICKET, self.ticket, [self.agent])
		self.assertEqual(self.holder_of(task), self.other)
		self.assertIsNone(frappe.db.get_value(TASK, task, "due_soon_notified_for"), "the new agent is reminded afresh")
		self.assertEqual(self.holder_of(finished), self.agent)
		if specialist:
			self.assertEqual(self.holder_of(specialist), third, "given to someone who never held the ticket")
			given_back = self.a_task(assigned_to=self.agent).name
			assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [third]})
			self.assertEqual(self.holder_of(given_back), self.agent, "a task given to a former agent is not taken by one added beside")
			remove_assignments(TICKET, self.ticket, [third])
		else:
			given_back = self.a_task(assigned_to=self.agent).name
		remove_assignments(TICKET, self.ticket, [self.other])  # the desk removes first, then adds
		self.assertEqual(self.holder_of(task), self.other, "nobody holds the ticket yet")
		assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [third]})
		self.assertEqual(self.holder_of(task), third)
		self.assertEqual(self.holder_of(given_back), self.agent, "given to a former agent since they left, so a later swap leaves it")

	def test_a_pool_that_clears_the_ticket_then_assigns_moves_only_what_its_agent_left(self):
		from frappe.desk.form import assign_to

		assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [self.other]})
		assign_to.remove(TICKET, self.ticket, self.agent)
		given_back, theirs = self.a_task(assigned_to=self.agent).name, self.a_task(assigned_to=self.other).name
		third = an_agent("task-three")
		assign_to.clear(TICKET, self.ticket)  # frappe saves the first agent's long cancelled ToDo again here
		assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [third]})
		self.assertEqual((self.holder_of(theirs), self.holder_of(given_back)), (third, self.agent))

	def test_a_waiting_task_merged_into_a_held_ticket_goes_to_its_holder(self):
		from frappe.desk.form import assign_to
		from helpdesk.helpdesk.doctype.hd_ticket.api import merge_ticket

		frappe.db.set_single_value("HD Settings", "skip_email_workflow", 1)  # a merge replies to the customer by email
		task, target = self.a_task().name, self.a_ticket(GOODFLIP)
		for held in frappe.get_all("ToDo", filters={"reference_type": TICKET, "reference_name": target, "status": "Open"}, pluck="allocated_to"):
			assign_to.remove(TICKET, target, held)
		assign_to.add({"doctype": TICKET, "name": target, "assign_to": [self.other]})
		assign_to.remove(TICKET, self.ticket, self.agent)
		self.assertEqual(self.holder_of(task), self.agent, "it waits: nobody holds the ticket")
		merge_ticket(self.ticket, target)
		self.assertEqual(self.holder_of(task), self.other)

	def test_a_failed_handover_never_fails_the_assignment(self):
		from unittest.mock import patch

		from frappe.desk.form import assign_to
		from helpdesk.api.doc import remove_assignments

		remove_assignments(TICKET, self.ticket, [self.agent])
		with patch("tatva_connect.helpdesk.tasks.WAITING", "no_such_column"):
			assign_to.add({"doctype": TICKET, "name": self.ticket, "assign_to": [self.other]})
		self.assertTrue(frappe.db.exists("ToDo", {"reference_type": TICKET, "reference_name": self.ticket, "allocated_to": self.other, "status": "Open"}))

	def test_helpdesks_list_page_opens_with_its_columns_and_names(self):
		from tatva_connect.helpdesk.lists import get_list_data

		task = self.a_task().name
		answer = frappe.call(get_list_data, doctype=TASK, filters={"name": task}, is_default=True)
		self.assertEqual([c["key"] for c in answer["columns"]], ["task_type", "ticket", "due_date", "due_state", "assigned_to", "notes"])
		self.assertEqual([r["name"] for r in answer["data"]], [task])
		self.assertEqual(answer["_link_titles"][f"{TASK_TYPE}::{self.goodflip}"], LABEL)


	def test_task_status_reads_and_filters_the_same_tasks(self):
		from tatva_connect.helpdesk.lists import get_list_data
		from tatva_connect.list_engine import derived

		field = derived.get(TASK, "due_state")
		self.assertEqual(derived.verify(field, defaults={"ticket": self.ticket, "task_type": self.goodflip, "assigned_to": self.agent}), [])
		late, later, done = self.a_task(due_date=add_to_date(now_datetime(), hours=-1)).name, self.a_task(due_date=add_to_date(now_datetime(), days=3)).name, self.a_task(status="Done").name
		columns = [{"label": "Task Status", "type": "Select", "key": "due_state", "width": "9rem"}, {"label": "Task", "type": "Data", "key": "task_type", "width": "9rem"}]

		def listed(operator, value, **asked):
			answer = frappe.call(get_list_data, doctype=TASK, filters=[["ticket", "=", self.ticket], ["due_state", operator, value]], **(asked or {"is_default": True}))
			self.assertEqual(answer["total_count"], len(answer["data"]))
			return {r["name"]: r["due_state"] for r in answer["data"]}

		self.assertEqual(listed("=", "Overdue"), {late: "Overdue"})
		self.assertEqual(listed("in", ["Overdue", "Completed"]), {late: "Overdue", done: "Completed"})
		self.assertEqual(listed("!=", "Overdue", columns=columns), {later: "Upcoming", done: "Completed"}, "and with a reader's own saved columns")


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
		self.assertNotIn(TASK, separation.held(self.agent), "a ticket of theirs carries its tasks")
		assignment.assign(TICKET, self.ticket, self.other)
		frappe.db.set_value("ToDo", {"reference_type": TICKET, "reference_name": self.ticket, "allocated_to": self.agent}, "status", "Closed")  # a task left on a ticket they no longer hold
		self.assertEqual(separation.held(self.agent).get(TASK), {task})
		frappe.db.commit()
		out = separation._DOORS[TASK](TASK, [task], self.other, self.agent)
		self.assertEqual((out["succeeded"], out["failed"]), (1, 0))
		self.assertEqual(frappe.db.get_value(TASK, task, "assigned_to"), self.other)
		self.assertEqual(frappe.db.get_value(TASK, finished, "assigned_to"), self.agent)
