# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The Flow tools give an agent what the canvas gives the same person, and never save over steps it has not read."""
import frappe
from frappe.tests import IntegrationTestCase

from tatva_connect.access.visibility import WORKFLOW_SWITCH
from tatva_connect.smart_setup import flow_tools as setup
from tatva_connect.tests.workflow_engine.fixtures import set_switch
from tatva_connect.workflows import flow_tools as tools

MANAGER = "flow.manager@example.test"
MINE, THEIRS = "Goodflip", "Goodflip-Care"


def _nodes(vertical=None, days=2):
	return [{"node_id": "start", "node_type": "Trigger", "config": {"subject_doctype": "CRM Lead", "event": "Created", "vertical": vertical}, "edges": [{"from_output": "next", "to_node": "wait"}]},
	        {"node_id": "wait", "node_type": "Wait", "config": {"mode": "For Duration", "duration": {"days": days}}, "edges": []}]


class TestFlowTools(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "CRM Tatva Automation")
		super().setUpClass()
		set_switch(WORKFLOW_SWITCH, 1)
		frappe.get_doc({"doctype": "User", "email": MANAGER, "first_name": "Flow Manager", "send_welcome_email": 0,
		                "roles": [{"role": "Automation Manager"}]}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "User Permission", "user": MANAGER, "allow": "CRM Vertical", "for_value": MINE}).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_a_manager_of_one_line_is_offered_only_that_line(self):
		other = tools.save_workflow_draft.func(f"ZZ-FLOW-{frappe.generate_hash(length=6)}", _nodes(THEIRS), ctx=None)["name"]
		frappe.set_user(MANAGER)
		self.assertFalse(frappe.get_list("CRM Workflow Node", {"workflow": other}), "a node is listed whose workflow is not")
		self.assertNotIn(other, [row["name"] for row in tools.find_workflows.func(other, ctx=None)])
		lines = {frappe.db.get_value("CRM Task Type", row["name"], "vertical") for row in tools.find_setup_records.func("CRM Task Type", vertical=MINE, ctx=None)}
		self.assertLessEqual(lines, {MINE, None, ""})
		with self.assertRaises(frappe.PermissionError):
			tools.find_setup_records.func("CRM Task Type", vertical=THEIRS, ctx=None)

	def test_a_draft_with_steps_is_saved_only_over_the_copy_that_was_read(self):
		name = f"ZZ-FLOW-{frappe.generate_hash(length=6)}"
		tools.save_workflow_draft.func(name, _nodes(), ctx=None)
		with self.assertRaises(frappe.ValidationError):
			tools.save_workflow_draft.func(name, _nodes()[:1], ctx=None)
		read = tools.read_workflow.func(name, ctx=None)
		self.assertEqual(len(read["nodes"]), 2)
		nodes = _nodes(days=3)
		card = tools._draft_card({"workflow_name": name, "nodes": nodes}).replace(" ", "")
		self.assertIn('duration:{"days":2}→{"days":3}', card)
		tools.save_workflow_draft.func(name, nodes, modified=read["modified"], ctx=None)

	def test_smart_setup_is_closed_to_someone_who_may_not_use_it(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			setup.check_grain.func("ZZ::ZZ::ZZ", ctx=None)
