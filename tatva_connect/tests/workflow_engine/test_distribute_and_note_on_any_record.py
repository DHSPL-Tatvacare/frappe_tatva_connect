# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Distribute and Create Note act on any record the run holds; a blank Write to is still the lead.

What is asserted:

  * Distribute gives a ticket the run holds to its pool (RED before: Distribute only ever acted on the lead);
  * publish takes Reassign after on a lead or a ticket, refuses it on any other record, and refuses a graph that
    reassigns both kinds, since a run keeps one check (RED before: a ticket was refused);
  * Reassign after with a blank Write to still publishes, so every saved Distribute on prod is judged as before;
  * Create Note writes onto a ticket the run holds (RED before: it only ever wrote on the lead).

Run:
    bench --site dev.localhost run-tests --app tatva_connect \\
        --module tatva_connect.tests.workflow_engine.test_distribute_and_note_on_any_record
"""
import frappe
from frappe.cache_manager import clear_doctype_map
from frappe.tests.utils import FrappeTestCase

from tatva_connect.automation import actions
from tatva_connect.lead import assignment
from tatva_connect.workflow_engine import graph, refs, registry
from tatva_connect.workflow_engine.tests import fixtures as fx

_MEMBER = "wf-dist-member@example.invalid"


class TestOnATicketTheRunHolds(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		fx.roll_back_pools(self)
		self.addCleanup(clear_doctype_map, "Assignment Rule", "HD Ticket")
		fx.make_user(_MEMBER)
		self.ticket = frappe.get_doc({"doctype": "HD Ticket", "subject": "ZZ distribute probe"}).insert()
		self.context = {}
		actions.remember_wrote(self.context, "HD Ticket", self.ticket.name)

	def test_distribute_gives_the_ticket_to_its_pool(self):
		rule = fx.make_pool([{"user": _MEMBER}], rule="Round Robin", document_type="HD Ticket",
		                    grain_vertical="", grain_group="", grain_program="").name
		action = frappe._dict(action_type="Distribute", assignment_rule=rule, target_doctype="HD Ticket")
		said = actions._action_distribute(action, None, self.context, (), None)
		self.assertEqual(assignment.current_assignees("HD Ticket", self.ticket.name), [_MEMBER], said)
		self.assertEqual(self.context[refs.OUTPUT], "assigned")

	def test_create_note_writes_on_the_ticket(self):
		action = frappe._dict(action_type="Create Note", comment_mode=refs.LITERAL, comment_text="Missed call 14:07",
		                      target_doctype="HD Ticket")
		actions._action_add_comment(action, None, self.context, (), None)
		self.assertTrue(frappe.db.exists("Comment", {"reference_doctype": "HD Ticket", "reference_name": self.ticket.name,
		                                             "comment_type": "Comment", "content": "Missed call 14:07"}))


class TestWhatReassignAfterMayMove(FrappeTestCase):
	def _codes(self, **config):
		found = registry.validate_node("Distribute", {"assignment_rule": "", "reassign_after": "{\"hours\": 1}", **config}, [])
		return {p["code"] for p in found if p["field"] == "reassign_after"}

	def test_a_lead_or_a_ticket_passes_and_any_other_record_is_refused(self):
		for target in ({}, {"target_doctype": "CRM Lead"}, {"target_doctype": "HD Ticket"}):
			self.assertNotIn("field.wrong-target", self._codes(**target))
		self.assertIn("field.wrong-target", self._codes(target_doctype="CRM Task"))

	def _refused(self, *targets):
		nodes = [{"node_id": f"d{i}", "node_type": "Distribute", "config": {"reassign_after": after, "target_doctype": target}, "edges": []}
		         for i, (target, after) in enumerate(targets)]
		return [p["node_id"] for p in graph.problems(nodes) if p["code"] == "field.reassign-one-kind"]

	def test_one_graph_reassigns_one_kind_of_record(self):
		hour = "{\"hours\": 1}"
		self.assertEqual(self._refused(("", hour), ("CRM Lead", hour), ("HD Ticket", None)), [])
		self.assertEqual(self._refused(("", hour), ("HD Ticket", hour)), ["d1"])
