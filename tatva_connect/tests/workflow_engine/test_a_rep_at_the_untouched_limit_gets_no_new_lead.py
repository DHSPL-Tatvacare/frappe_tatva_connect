# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A rep holding the pool's limit of untouched tasks gets no new lead until they close one; a pool with no limit set hands out as before (DA57).

An agent's untouched tickets count the same way, until the agent replies or changes the ticket's status (RED before: a ticket pool's limit was ignored)."""

from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_doctype_map

from tatva_connect.automation import actions
from tatva_connect.helpdesk import TICKET
from tatva_connect.lead import routing
from tatva_connect.tests.workflow_engine import fixtures as fx
from tatva_connect.workflow_engine import ENGINE_SWITCH, interpreter, wakeups


class TestARepAtTheUntouchedLimitGetsNoNewLead(fx.PoolTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.rep = fx.rep("limit-rep")
		cls.pool = fx.pool([(cls.rep, 1, None)], max_untouched=2)
		cls.first, cls.second, cls.third, cls.fourth = fx.leads(4)
		cls.free_rep = fx.rep("no-limit-rep")
		cls.free_pool = fx.pool([(cls.free_rep, 1, None)])

	def test_the_rep_waits_at_the_limit_and_gets_the_next_lead_after_closing_a_task(self):
		tasks = []
		for lead in (self.first, self.second):
			self.assertEqual(fx.distribute(self.pool, lead)[1], self.rep)
			tasks.append(fx.task(lead.name, self.rep))
		self.assertEqual(fx.distribute(self.pool, self.third)[:2], ("nobody", None))
		tasks[0].status = "Done"
		tasks[0].save(ignore_permissions=True)  # authz-ok: tier-c — test fixture, the rep closing their task
		self.assertEqual(fx.distribute(self.pool, self.fourth)[1], self.rep)

	def test_an_outbound_call_frees_the_slot_its_task_still_holds(self):
		rep = fx.rep("call-limit-rep")
		pool = fx.pool([(rep, 1, None)], max_untouched=1)
		first, second = fx.leads(2)
		self.assertEqual(fx.distribute(pool, first)[1], rep)
		fx.task(first.name, rep)
		self.assertEqual(fx.distribute(pool, second)[:2], ("nobody", None))
		frappe.get_doc({"doctype": "CRM Call Log", "id": f"probe-{frappe.generate_hash(length=10)}", "type": "Outgoing", "status": "Completed",
			"from": "+910000000000", "to": "+910000000001", "caller": rep, "reference_doctype": "CRM Lead",
			"reference_docname": first.name}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture, the rep's call
		self.assertEqual(fx.distribute(pool, fx.leads(1)[0])[1], rep, "the call is lead work, so the task left open no longer holds the slot")

	def test_every_kind_of_lead_work_is_hooked(self):
		"""A kind of work without its doc_events lines would count but never wake a pool: the declaration is locked to the hooks."""
		events = frappe.get_hooks("doc_events")
		for doctype in routing.lead_work():
			hooked = routing.lead_work()[doctype].get("saved_by", doctype)
			self.assertIn("tatva_connect.lead.routing.on_lead_work", events.get(hooked, {}).get("on_update", []), doctype)

	def test_a_pool_with_no_limit_set_keeps_handing_out(self):
		for lead in fx.leads(4):
			self.assertEqual(fx.distribute(self.free_pool, lead)[1], self.free_rep)
			fx.task(lead.name, self.free_rep)


class TestAnAgentAtTheUntouchedLimitGetsNoNewTicket(fx.PoolTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(clear_doctype_map, "Assignment Rule", TICKET)
		cls.addClassCleanup(frappe.clear_document_cache, "HD Settings", "HD Settings")
		super().setUpClass()
		settings = frappe.get_single("HD Settings")
		settings.update({"skip_email_workflow": 1, "auto_update_status": 0, "restrict_tickets_by_agent_group": 0})  # a reply sends no mail and moves no status
		settings.save(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		cls.still_open, cls.on_hold = (cls._status(category) for category in ("Open", "Paused"))

	@classmethod
	def _status(cls, category):
		"""A status no code names, so a pass proves statuses are read by category."""
		return frappe.get_doc({"doctype": "HD Ticket Status", "label_agent": f"ZZ {frappe.generate_hash(length=6)}", "category": category,
		                       "enabled": 1}).insert(ignore_permissions=True).name  # authz-ok: tier-c — test fixture

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.agent, self.other = fx.agent("ticket-limit"), fx.agent("ticket-limit")
		self.pool = fx.ticket_pool([(self.agent, 1, None)], max_untouched=1)
		self.held = fx.ticket()
		self.assertEqual(self._draw(self.held), self.agent)
		self.assertIsNone(self._draw(fx.ticket()), "one untouched ticket is the limit")

	def _draw(self, ticket):
		return fx.distribute_ticket(self.pool, ticket)

	def _move(self, user, status):
		"""`user` picks `status` on the held ticket; returns the saved ticket."""
		frappe.set_user(user)
		ticket = frappe.get_doc(TICKET, self.held)
		ticket.status = status
		ticket.save(ignore_version=False)  # frappe keeps no history in tests unless asked; a live save always does
		frappe.set_user("Administrator")
		return ticket

	def _reply(self, user):
		frappe.set_user(user)
		frappe.get_doc(TICKET, self.held).reply_via_agent(message="On it")
		frappe.set_user("Administrator")

	def test_the_agents_reply_frees_the_slot(self):
		self._reply(self.agent)
		self.assertEqual(self._draw(fx.ticket()), self.agent)

	def test_the_agents_move_to_another_open_status_frees_the_slot(self):
		self._move(self.agent, self.still_open)
		self.assertEqual(self._draw(fx.ticket()), self.agent)

	def test_another_persons_work_and_an_internal_comment_free_nothing(self):
		self._reply(self.other)
		self._move(self.other, self.still_open)
		frappe.set_user(self.agent)
		frappe.get_doc(TICKET, self.held).new_comment("Looking into it")
		frappe.set_user("Administrator")
		self.assertIsNone(self._draw(fx.ticket()))

	def test_a_ticket_anyone_takes_out_of_open_stops_counting(self):
		self._move(self.other, self.on_hold)
		self.assertEqual(self._draw(fx.ticket()), self.agent)

	def test_a_status_change_wakes_the_pool_that_has_a_ticket_waiting(self):
		run = frappe.get_doc(interpreter.JOURNEY_DT, fx.journey(fx.leads(1)[0]))
		run.update({"status": "Parked", "awaiting_signal": actions.POOL_SIGNAL, "awaiting_correlation": self.pool.name})
		run.save(ignore_permissions=True)  # authz-ok: tier-c — test fixture, a run Distribute parked
		ticket = self._move(self.other, self.on_hold)
		# On only for the handler: with the engine on, the fixture saves would start the site's own workflows, which commit.
		fx.set_switch(ENGINE_SWITCH, 1)
		self.addCleanup(fx.set_switch, ENGINE_SWITCH, 0)
		with patch.object(wakeups, "schedule_on_lane") as booked:
			routing.on_lead_work(ticket)
		self.assertEqual([c.args[2] for c in booked.call_args_list], [{"pool": self.pool.name}])

	def test_the_words_the_code_knows_are_the_schemas(self):
		def options(doctype, field):
			return frappe.get_meta(doctype).get_field(field).options.split("\n")

		self.assertIn(routing.UNTOUCHED_CATEGORY, options("HD Ticket Status", "category"))
		for field, value in routing.SENT_REPLY.items():
			self.assertIn(value, options(routing.REPLY, field))
		self.assertTrue(frappe.get_meta(TICKET).has_field(routing.STATUS_FIELD) and frappe.get_meta(TICKET).track_changes)
