# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Migrate writes the four agents with their tools and skills, and writes none on a site without a Flow server."""
from unittest.mock import patch

import frappe
from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
from frappe.flow.lib.agent import sync_agents
from frappe.tests import IntegrationTestCase

AGENTS = ["tatva_connect/CRM Agent", "tatva_connect/Helpdesk Agent", "tatva_connect/Insights Agent", "tatva_connect/Platform Agent"]


class TestFlowAgents(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("Flow Model", {"enabled": 1}):
			frappe.get_doc({"doctype": "Flow Model", "title": "ZZ Flow Model", "model_id": "openai/gpt-4o-mini", "enabled": 1}).insert()

	def test_migrate_writes_each_agent_with_its_tools_and_skills(self):
		sync_skills()
		with patch.dict(frappe.local.conf, {"flow_server_secret": "site-token"}):
			sync_agents()
		crm = frappe.get_doc("Flow Agent", "tatva_connect/CRM Agent")
		self.assertEqual(crm.is_system_generated, 1)
		self.assertIn("tatva_connect/save_setup", [row.tool for row in crm.tools])
		self.assertEqual([row.skill for row in crm.skills],
		                 ["tatva_connect/grain-setup", "tatva_connect/workflow-building", "tatva_connect/goodflip-inside-sales"])
		insights = frappe.get_doc("Flow Agent", "tatva_connect/Insights Agent")
		self.assertEqual([row.skill for row in insights.skills],
		                 ["tatva_connect/dashboards", "tatva_connect/fast-dashboards", "insights/frappe-insights"])
		platform = frappe.get_doc("Flow Agent", "tatva_connect/Platform Agent")
		self.assertFalse(platform.skills)
		self.assertNotIn("tatva_connect/save_setup", [row.tool for row in platform.tools])
		self.assertEqual(frappe.get_all("Flow Agent", {"name": ("in", AGENTS)}, pluck="name", order_by="name"), AGENTS)

	def test_a_site_without_a_flow_server_gets_no_agents(self):
		with patch.dict(frappe.local.conf, {"flow_server_secret": None}):
			sync_agents()
		self.assertFalse(frappe.get_all("Flow Agent", {"name": ("in", AGENTS)}))
