# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A task moving to Done records when, to the second; reopened, it clears; an import's own completion is kept."""
import random

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime


class TestCompletedOnStamp(IntegrationTestCase):
	def setUp(self):
		self.lead = frappe.get_doc({
			"doctype": "CRM Lead", "first_name": "ZZ Completed", "mobile_no": f"+9190{random.randint(10_000_000, 99_999_999)}",
		}).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "CRM Lead", self.lead.name, force=True, ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "CRM Task", {"reference_docname": self.lead.name})

	def _task(self, **extra):
		return frappe.get_doc({
			"doctype": "CRM Task", "title": "ZZ completed probe", "status": "Todo",
			"reference_doctype": "CRM Lead", "reference_docname": self.lead.name, **extra,
		}).insert(ignore_permissions=True)

	def test_done_stamps_the_moment_and_reopen_clears_it(self):
		task = self._task()
		self.assertIsNone(task.custom_completed_on)

		task.status = "Done"
		task.save(ignore_permissions=True)
		stamped = frappe.db.get_value("CRM Task", task.name, "custom_completed_on")
		self.assertIsNotNone(stamped)
		self.assertNotEqual(get_datetime(stamped).time().isoformat(), "00:00:00")

		task.status = "Todo"
		task.save(ignore_permissions=True)
		self.assertIsNone(frappe.db.get_value("CRM Task", task.name, "custom_completed_on"))

	def test_an_import_keeps_its_own_completion(self):
		task = self._task(status="Done", custom_completed_on="2025-03-04 10:00:00")
		self.assertEqual(get_datetime(task.custom_completed_on), get_datetime("2025-03-04 10:00:00"))
