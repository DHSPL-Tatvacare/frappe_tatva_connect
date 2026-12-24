# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A team save reaches a Credit Weighted rule's members, and each one who stays keeps their settings (RED before: helpdesk wrote them to a grid that rule never reads)."""
import frappe
from frappe.cache_manager import clear_doctype_map

from tatva_connect.lead.assignment_rule import CREDIT_WEIGHTED
from tatva_connect.tests.workflow_engine import fixtures as fx


class TestATeamSaveKeepsItsCreditWeightedPool(fx.PoolTestCase):
	def test_one_joins_one_leaves_and_the_one_who_stays_keeps_their_settings(self):
		self.addCleanup(clear_doctype_map, "Assignment Rule", "HD Ticket")
		leaves, stays, joins = (fx.rep(f"team-{label}", "Agent") for label in ("leaves", "stays", "joins"))
		team = frappe.get_doc({"doctype": "HD Team", "team_name": f"ZZ {frappe.generate_hash(length=6)}",
		                       "users": [{"user": leaves}, {"user": stays}]}).insert(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		rule, shift = frappe.get_doc("Assignment Rule", team.assignment_rule), fx.shift("09:00:00", "18:00:00", {})
		settings = {"weight": 3, "daily_cap": 5, "paused": 1, "work_shift": shift}
		rule.update({"rule": CREDIT_WEIGHTED, "users": [], "weighted_users": [{"user": leaves, "weight": 1}, {"user": stays, **settings}]})
		rule.save(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		team.reload()
		team.set("users", [{"user": stays}, {"user": joins}])
		team.save(ignore_permissions=True)  # authz-ok: tier-c — test fixture
		rule.reload()
		self.assertEqual([(row.idx, row.user) for row in rule.weighted_users], [(1, stays), (2, joins)])
		self.assertEqual({key: rule.weighted_users[0].get(key) for key in settings}, settings)
