# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A rep holding the pool's limit of untouched tasks gets no new lead until they close one; a pool with no limit set hands out as before (DA57).

An agent's untouched tickets count the same way, until the agent replies or changes the ticket's status (RED before: a ticket pool's limit was ignored)."""

from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_doctype_map

from tatva_connect.automation import actions
from tatva_connect.helpdesk import TICKET
from tatva_connect.lead import assignment, checkin, routing
from tatva_connect.taxonomy import grain
from tatva_connect.tests.workflow_engine import fixtures as fx
from tatva_connect.workflow_engine import ENGINE_SWITCH, interpreter, refs, wakeups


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

	def test_being_given_a_ticket_refreshes_the_agents_card(self):
		ticket = fx.ticket()
		agent = fx.agent("ticket-card")
		with patch.object(checkin, "tell_card") as told:
			fx.distribute_ticket(fx.ticket_pool([(agent, 1, None)], max_untouched=1), ticket)
		self.assertIn(agent, [call.args[0] for call in told.call_args_list])

	def test_a_limit_is_refused_on_a_record_nobody_can_judge(self):
		"""RED before: it saved, and nobody was ever limited."""
		with self.assertRaises(frappe.ValidationError):
			fx.pool([(self.agent, 1, None)], document_type="CRM Deal", max_untouched=1)


	def test_the_words_the_code_knows_are_the_schemas(self):
		def options(doctype, field):
			return frappe.get_meta(doctype).get_field(field).options.split("\n")

		self.assertIn(routing.UNTOUCHED_CATEGORY, options("HD Ticket Status", "category"))
		for field, value in routing.SENT_REPLY.items():
			self.assertIn(value, options(routing.REPLY, field))
		self.assertTrue(frappe.get_meta(TICKET).has_field(routing.STATUS_FIELD) and frappe.get_meta(TICKET).track_changes)


class TestATicketPoolKeepsToItsLine(fx.PoolTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(clear_doctype_map, "Assignment Rule", TICKET)
		super().setUpClass()
		cls.outsider, cls.entitled = fx.agent("ticket-line-out"), fx.agent("ticket-line-in")
		fx.pool([(cls.entitled, 1, None)])  # membership of a pool on the line is what entitles
		cls.line = tuple(fx.GRAIN[axis] for axis in grain.AXES)

	def setUp(self):
		super().setUp()
		for name in frappe.get_all("Assignment Rule", {"document_type": TICKET, "disabled": 0}, pluck="name"):
			frappe.get_doc("Assignment Rule", name).update({"disabled": 1}).save(ignore_permissions=True)  # authz-ok: tier-c — test fixture, so no rule of the site's or of the test before takes the ticket on its save

	def _ticket(self, axes):
		doc = frappe.get_doc(TICKET, fx.ticket())
		grain.stamp(doc, axes)
		return doc

	def test_a_scoped_rule_assigns_only_its_own_lines_tickets_on_save(self):
		"""RED before: only a lead's line was checked."""
		rule = fx.ticket_pool([(self.outsider, 1, None)], assigned_by_workflow=0, assign_condition="True",
		                      **{f"grain_{axis}": fx.GRAIN[axis] for axis in grain.AXES})
		self.assertFalse(rule.apply_assign(self._ticket(("", "", "")).as_dict()))
		self.assertTrue(rule.apply_assign(self._ticket(self.line).as_dict()))

	def test_a_scoped_rule_on_a_record_type_with_no_line_still_assigns(self):
		self.assertFalse(any(grain.own_columns("FCRM Note")))
		rule = fx.ticket_pool([(self.outsider, 1, None)], document_type="FCRM Note", assigned_by_workflow=0, assign_condition="True",
		                      grain_vertical=fx.GRAIN["vertical"])
		note = frappe.get_doc({"doctype": "FCRM Note", "title": "ZZ pool probe"}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		self.assertTrue(rule.apply_assign(note.as_dict()))

	def test_a_workflow_draw_skips_an_agent_not_entitled_whatever_the_rule_type_and_tick(self):
		"""RED before: the draw read no line, picked the outsider, and the step failed."""
		for strategy in ("Credit Weighted", "Weighted Distribution", "Round Robin", "Load Balancing"):
			with self.subTest(strategy):
				rule = fx.ticket_pool([(self.outsider, 100, None), (self.entitled, 1, None)], assigned_by_workflow=0, rule=strategy)
				self.assertEqual(assignment.draw_from_pool(rule.name, TICKET, self._saved(self.line), self.line)[0], self.entitled)

	def test_a_tickets_own_line_decides_and_its_runs_line_only_when_it_has_none(self):
		"""RED before: the draw read the ticket's line and the check read the run's, so a valid pick failed the step."""
		rule = fx.ticket_pool([(self.outsider, 100, None), (self.entitled, 1, None)])
		elsewhere = ("ZZ no such line", "", "")
		for own, run in ((self.line, elsewhere), (("", "", ""), self.line)):
			with self.subTest(own=own):
				self.assertEqual(assignment.draw_from_pool(rule.name, TICKET, self._saved(own), run)[0], self.entitled)

	def test_a_ticket_no_member_may_hold_leaves_by_nobody_and_never_waits(self):
		"""RED before: it waited for ever, first in a queue whose pass stops at the first record that waits again."""
		pool = fx.ticket_pool([(self.outsider, 1, None)], rule="Round Robin", require_checkin=1)
		for axes, output in ((self.line, "nobody"), (("", "", ""), actions.POOL_WAITING)):
			with self.subTest(axes=axes):
				context = {}
				actions.remember_wrote(context, TICKET, self._saved(axes))
				params = frappe._dict(action_type="Distribute", assignment_rule=pool.name, target_doctype=TICKET, wait_for_checkin=1)
				actions.handler_of("Distribute")(params, None, context, (), None)
				self.assertEqual(context[refs.OUTPUT], output)

	def _saved(self, axes):
		return self._ticket(axes).save(ignore_permissions=True).name  # authz-ok: tier-c — test fixture
