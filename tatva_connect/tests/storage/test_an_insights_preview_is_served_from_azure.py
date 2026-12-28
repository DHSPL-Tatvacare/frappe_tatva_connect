# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A dashboard's preview is made, rests in Azure attached to nothing, and reaches its reader through Insights' own endpoint; a stranger is refused, and the file goes with its dashboard.

Only the Chromium screenshot is stood in for; the bytes really reach the Azure container.

Run:
    bench --site dev.localhost run-tests --app tatva_connect --module tatva_connect.tests.storage.test_an_insights_preview_is_served_from_azure
"""
from unittest.mock import patch

import frappe

from tatva_connect.storage.blob_store import blob_key_from_url
from tatva_connect.tests.storage.test_file_lifecycle_seam import _OFFLOAD, SeamCase, _real_jpeg
from tatva_connect.tests.workflow_engine import fixtures as fx

DASHBOARD = "Insights Dashboard v3"
ENDPOINT = "insights.api.view.get_dashboard_preview"


class TestAnInsightsPreviewIsServedFromAzure(SeamCase):
	def setUp(self):
		super().setUp()
		self._toggle(_OFFLOAD, 1)
		workbook = frappe.get_doc({"doctype": "Insights Workbook", "title": "Preview probe"}).insert().name
		self.dashboard = frappe.get_doc({"doctype": DASHBOARD, "title": "Preview probe", "workbook": workbook, "items": []}).insert()
		self.jpeg = _real_jpeg()
		with patch("tatva_connect.access.insights_dashboard.get_page_preview", return_value=self.jpeg):
			self.url = self.dashboard.generate_dashboard_preview()
		self._keys.append(blob_key_from_url(self.url))

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def served(self):
		frappe.local.response = frappe._dict()
		frappe.get_attr(frappe.override_whitelisted_method(ENDPOINT))(self.dashboard.name)
		return frappe.local.response.filecontent

	def test_the_preview_rests_in_azure_and_its_reader_gets_it(self):
		self.assertTrue(blob_key_from_url(self.url), "the preview never left the local disk")
		file = frappe.get_doc("File", {"file_url": self.url})
		self.assertEqual((file.is_private, file.owner, file.attached_to_doctype), (1, "Administrator", None))
		self.assertEqual(self.served(), file.get_content())

	def test_a_stranger_is_refused(self):
		frappe.set_user(fx.rep("preview-stranger", "Insights User"))
		with self.assertRaises(frappe.PermissionError):
			self.served()

	def test_the_file_goes_with_its_dashboard(self):
		frappe.delete_doc(DASHBOARD, self.dashboard.name)
		self.assertFalse(frappe.db.exists("File", {"file_url": self.url}))

	def test_a_preview_still_on_local_disk_is_served_from_an_address_with_a_cache_buster(self):
		self._toggle(_OFFLOAD, 0)
		frappe.delete_doc("File", frappe.db.exists("File", {"file_url": self.url}))
		file = frappe.get_doc({"doctype": "File", "file_name": f"{self.dashboard.name}-preview.jpeg", "content": self.jpeg, "is_private": 1}).insert()
		self.assertFalse(blob_key_from_url(file.file_url))
		self.dashboard.db_set("preview_image", f"{file.file_url}?5b70")
		self.assertEqual(self.served(), file.get_content())
