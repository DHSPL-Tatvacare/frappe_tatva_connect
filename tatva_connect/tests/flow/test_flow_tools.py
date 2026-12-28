# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The Flow tools give an agent what the canvas gives the same person, and never save over steps it has not read."""
from unittest.mock import patch

import frappe
from frappe.flow import ToolContext
from frappe.tests import IntegrationTestCase

from tatva_connect.access.visibility import WORKFLOW_SWITCH
from tatva_connect.flow import tools
from tatva_connect.smart_setup import api, bundle
from tatva_connect.smart_setup import flow_tools as setup
from tatva_connect.tests.workflow_engine.fixtures import set_switch
from tatva_connect.workflows import flow_tools as workflows

MANAGER = "flow.manager@example.test"
MINE, THEIRS = "Goodflip", "Goodflip-Care"
LINE = ("ZZ-Flow", "ZZ-Flow-Group", "ZZ-Onboarding")
DESIGN = [
	{"doctype": "CRM Lead Stage", "stage": "Contacted"},
	{"doctype": "CRM Lead Stage", "stage": "Interested", "substage_of": "ZZ-Onboarding::Contacted", "selectable": 1},
	{"doctype": "CRM Lead API Mapping", "contract_name": "Internal Visibility", "is_internal": 1, "enabled": 1, "allowed_fields": [{"field": "lead:first_name"}]},
	{"doctype": "Assignment Rule", "name": "ZZ Flow Pool", "description": "New doctor", "rule": "Round Robin", "assign_condition": "not lead_owner",
	 "assignment_days": [{"day": "Monday"}]},
]


def _nodes(vertical=None, days=2):
	return [{"node_id": "start", "node_type": "Trigger", "config": {"subject_doctype": "CRM Lead", "event": "Created", "vertical": vertical}, "edges": [{"from_output": "next", "to_node": "wait"}]},
	        {"node_id": "wait", "node_type": "Wait", "config": {"mode": "For Duration", "duration": {"days": days}}, "edges": []}]


def _days(name):
	"""How long the saved workflow's Wait lasts."""
	return frappe.parse_json(workflows.read_workflow.func(name, ctx=None)["nodes"][1]["config"]["duration"])["days"]


def _chat(mode="Ask"):
	"""The context Flow hands a tool in a chat on this approval mode."""
	session = frappe.get_doc({"doctype": "Flow Session", "agent": "frappe/Flow", "approval_mode": mode}).insert(ignore_links=True, ignore_permissions=True)
	return ToolContext(session_id=session.name, agent=session.agent, user=frappe.session.user)


class TestFlowTools(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "CRM Tatva Automation")
		super().setUpClass()
		set_switch(WORKFLOW_SWITCH, 1)
		set_switch(api._TOGGLE, 1)
		frappe.get_doc({"doctype": "User", "email": MANAGER, "first_name": "Flow Manager", "send_welcome_email": 0,
		                "roles": [{"role": "Automation Manager"}]}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "User Permission", "user": MANAGER, "allow": "CRM Vertical", "for_value": MINE}).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_a_manager_of_one_line_is_offered_only_that_line(self):
		other = workflows.save_workflow_draft.func(f"ZZ-FLOW-{frappe.generate_hash(length=6)}", _nodes(THEIRS), ctx=_chat())["name"]
		frappe.set_user(MANAGER)
		self.assertFalse(frappe.get_list("CRM Workflow Node", {"workflow": other}), "a node is listed whose workflow is not")
		self.assertNotIn(other, [row["name"] for row in workflows.find_workflows.func(other, ctx=None)])
		lines = {frappe.db.get_value("CRM Task Type", row["name"], "vertical") for row in workflows.find_setup_records.func("CRM Task Type", vertical=MINE, ctx=None)}
		self.assertLessEqual(lines, {MINE, None, ""})
		with self.assertRaises(frappe.PermissionError):
			workflows.find_setup_records.func("CRM Task Type", vertical=THEIRS, ctx=None)

	def test_a_draft_with_steps_is_saved_only_over_the_copy_that_was_read(self):
		name = f"ZZ-FLOW-{frappe.generate_hash(length=6)}"
		workflows.save_workflow_draft.func(name, _nodes(), ctx=_chat())
		with self.assertRaises(frappe.ValidationError):
			workflows.save_workflow_draft.func(name, _nodes()[:1], ctx=_chat())
		read = workflows.read_workflow.func(name, ctx=None)
		self.assertEqual(len(read["nodes"]), 2)
		nodes = _nodes(days=3)
		card = workflows._draft_card({"workflow_name": name, "nodes": nodes}).replace(" ", "")
		self.assertIn('duration:{"days":2}→{"days":3}', card)
		workflows.save_workflow_draft.func(name, nodes, modified=read["modified"], ctx=_chat())

	def test_smart_setup_is_closed_to_someone_who_may_not_use_it(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			setup.check_grain.func("ZZ::ZZ::ZZ", ctx=None)

	def test_every_tool_that_asks_is_answered_by_a_person_only(self):
		asking = [tool for tool in map(frappe.get_attr, frappe.get_hooks("flow_tools", app_name="tatva_connect")) if tool.requires_confirmation]
		self.assertTrue(asking)
		self.assertFalse([tool.name for tool in asking if not tool.needs_user], "Flow's reviewer may approve these in Auto")
		self.assertIn("do not approve", tools.save_setup.confirm_prompt({"records": 1}), "a card that failed left Flow to show its own")
		for mode in ("Auto", "Auto-approve"):
			with self.subTest(mode), self.assertRaisesRegex(frappe.ValidationError, "to Ask"):
				workflows.save_workflow_draft.func("ZZ-FLOW-UNSEEN", _nodes(), ctx=_chat(mode))
		self.assertFalse(frappe.db.exists("CRM Workflow", "ZZ-FLOW-UNSEEN"))

	def test_a_whole_line_is_tried_with_nothing_left_then_saved_as_an_import_that_lands_switched_off(self):
		args = {"grain": "::".join(LINE), "records": [*DESIGN, {"doctype": "CRM Workflow", "workflow_name": "ZZ Flow Line", "nodes": _nodes()}]}
		tried = tools.try_setup.func(**args, ctx=_chat())
		self.assertTrue(tried["ok"], tried)
		self.assertIn("ZZ Flow Line", tried["problems"], "a workflow that cannot publish was not named")
		self.assertFalse(frappe.db.exists("CRM Program", LINE[2]))
		self.assertIn("ZZ-Onboarding::Interested", tools.save_setup.confirm_prompt(args))
		doc = frappe.get_doc(api.DOCTYPE, tools.save_setup.func(**args, ctx=_chat())["read_next"]["name"])
		self.assertEqual((doc.direction, doc.status), ("Import", "Checking"))
		with patch.object(frappe.db, "commit"):  # the engine's own commit, held so the class can roll back
			results = bundle.apply(bundle.read(doc.file_text("bundle_file")))
		self.assertEqual({row["action"] for row in results}, {bundle.CREATED}, results)
		self.assertEqual(frappe.db.get_value("CRM Lead API Mapping", "::".join((*LINE, "Internal Visibility")), "enabled"), 0)
		pool = frappe.get_doc("Assignment Rule", "ZZ Flow Pool")
		self.assertEqual((pool.disabled, pool.users, pool.grain_program), (1, [], LINE[2]))

	def test_only_setup_is_written_and_a_mistake_is_refused_by_name(self):
		same = frappe.get_all("CRM Grain", pluck="name", limit=1)[0]
		pool = {**DESIGN[-1], "users": [{"user": "Administrator"}]}
		for said, records in (("cannot write CRM Lead", [{"doctype": "CRM Lead", "first_name": "ZZ"}]), ("cannot write HD Ticket", [{"doctype": "HD Ticket"}]),
		                      ("cannot write User", [{"doctype": "User"}]), ("one group", [DESIGN[0], {"doctype": "HD Ticket Priority", "name": "ZZ"}]),
		                      ("Name no person", [pool]), ("sub_stage_of", [{"doctype": "CRM Lead Stage", "stage": "New", "sub_stage_of": "x"}]),
		                      ("Leave out default_sla", [{"doctype": "HD Service Level Agreement", "service_level": "ZZ", "default_sla": 1}]),
		                      ("cannot write a script", [{"doctype": "Insights Workbook", "title": "ZZ", "queries": {"q": {"operations": '[{"type": "code", "code": "1"}]'}}}]),
		                      ("other than the source", [{"doctype": api.DOCTYPE, "source_grain": same, "target_grain": same}])):
			with self.subTest(said), self.assertRaisesRegex(frappe.ValidationError, said):
				tools.try_setup.func(records, "::".join(LINE), ctx=_chat())

	def test_setup_records_are_closed_while_smart_setup_is_off(self):
		set_switch(api._TOGGLE, 0)
		self.addCleanup(set_switch, api._TOGGLE, 1)
		for records in ([DESIGN[0]], [{"doctype": "HD Ticket Type", "name": "ZZ Off"}]):
			for tool in (tools.try_setup, tools.save_setup):
				with self.subTest(tool.name, records=records), self.assertRaisesRegex(frappe.ValidationError, "Smart Setup"):
					tool.func(records, "::".join(LINE), ctx=_chat())

	def test_helpdesk_setup_is_tried_with_nothing_left_then_created_and_an_existing_one_is_not_changed(self):
		grain, taken = "::".join((MINE, "", "")), frappe.get_all("HD Ticket Priority", fields=["name", "level", "description"], limit=1)[0]
		records = [{"doctype": "HD Ticket Sub Type", "label": "ZZ Late", "ticket_type": "ZZ Delivery"}, {"doctype": "HD Ticket Type", "name": "ZZ Delivery"},
		           {"doctype": "HD Ticket Priority", "name": taken.name, "level": taken.level, "description": "ZZ changed"}]
		self.assertTrue(tools.try_setup.func(records, grain, ctx=_chat())["ok"])
		self.assertFalse(frappe.db.exists("HD Ticket Type", "ZZ Delivery"))
		sla = {"doctype": "HD Service Level Agreement", "service_level": "ZZ SLA", "condition": "doc.subject == 'ZZ' " * 20, "priorities": [{"priority": taken.name, "response_time": 60 * n} for n in range(1, 6)]}
		card = tools.save_setup.confirm_prompt({"records": [*records, sla], "grain": grain})
		for live in ("ticket_type: ZZ Delivery", sla["condition"], '"response_time":300'):
			self.assertIn(live.replace(" ", ""), card.replace(" ", ""), "a live value was not shown")
		with patch.object(frappe.db, "commit"):  # the engine's own commit, held so the class can roll back
			saved = tools.save_setup.func(records, grain, ctx=_chat())
		self.assertTrue(saved["ok"], saved)
		self.assertEqual(frappe.db.get_value("HD Ticket Sub Type", {"label": "ZZ Late"}, ["vertical", "ticket_type"]), (MINE, "ZZ Delivery"))
		self.assertEqual(frappe.db.get_value("HD Ticket Priority", taken.name, "description"), taken.description)

	def test_a_draft_workflow_is_changed_only_by_save(self):
		name = f"ZZ-FLOW-{frappe.generate_hash(length=6)}"
		with patch.object(frappe.db, "rollback", side_effect=lambda **_kw: frappe.db.sql("rollback to savepoint zz_try")):
			workflows.write_draft(name, _nodes())
			change = [{"doctype": "CRM Workflow", "workflow_name": name, "nodes": _nodes(days=5), "modified": workflows.read_workflow.func(name, ctx=None)["modified"]}]
			frappe.db.savepoint("zz_try")
			self.assertIn("wait", tools.try_setup.func(change, ctx=_chat())["workflows"][0]["outputs"])
		self.assertEqual(_days(name), 2)
		tools.save_setup.func(change, "::".join((MINE, "", "")), ctx=_chat())
		self.assertEqual(_days(name), 5)
		self.assertEqual(workflows.read_workflow.func(name, ctx=None)["nodes"][0]["config"].get("vertical"), MINE, "the grain asked for was dropped")
