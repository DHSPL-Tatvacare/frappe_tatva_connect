# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A provider's post to /webhooks/lead/<token>, read through the row's grid, lands one lead once, with its Source and no secret stored.

Driven through the guest endpoint and the spine's own worker (`_work`), which commits, so this case cleans up
explicitly the way the crawl suite does. The drain is not queued: `kick` is patched and each row is worked here.

Run:
    bench --site dev.localhost run-tests --app tatva_connect \
        --module tatva_connect.tests.lead_sync.test_lead_provider
"""
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from tatva_connect.lead_sync import channel
from tatva_connect.tests.api import partner_fixture
from tatva_connect.webhooks import spine

PROVIDER = "zz-lead-provider"
SOURCE = "zz-lead-provider-source"
TOKEN = "zz-lead-provider-token-0001"
PHONE = "6100040001"

# payload field -> lead field, as an operator fills the grid.
GRID = {
	"phone": "lead:mobile_no", "customer.firstname": "lead:first_name", "created_at": "acq:touch_at",
	"mkt_source": "acq:utm_source", "mkt_campaign": "acq:utm_campaign",
	"stage": "acq:stage_reached", "total": "acq:amount",
}


def _post_body(**overrides):
	"""A post in a provider's own shape, with made-up values."""
	return {
		"origin": "live", "stage": "Payment Page", "phone": PHONE, "total": 1499,
		"customer": {"firstname": "Zz"}, "mkt_source": "NA", "mkt_campaign": "zz-winter",
		"created_at": "2026-12-18T05:30:00Z", "recover_url": "https://example.invalid/recover/zz",
		**overrides,
	}


class TestLeadProvider(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls._purge()
		partner_fixture.mint_grain()
		cls.contract = frappe.get_doc({
			"doctype": "CRM Lead API Mapping", "contract_name": PROVIDER, "enabled": 1,
			"is_internal": 0, "vertical": partner_fixture.VERTICAL, "crm_group": partner_fixture.GROUP,
		}).insert(ignore_permissions=True).name
		if not frappe.db.exists("CRM Lead Source", SOURCE):
			frappe.get_doc({"doctype": "CRM Lead Source", "source_name": SOURCE}).insert(ignore_permissions=True)
		with patch("tatva_connect.lead.doctype.crm_lead_provider.crm_lead_provider.automation.require"):
			frappe.get_doc({
				"doctype": "CRM Lead Provider", "account_name": PROVIDER, "api_mapping": cls.contract,
				"source": SOURCE, "enabled": 1, "webhook_token": TOKEN,
				"mappings": [{"payload_key": key, "field": field} for key, field in GRID.items()],
				"skip_field": "origin", "skip_value": "test", "empty_values": "NA\ndirect", "never_store": "recover_url",
			}).insert(ignore_permissions=True)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		cls._purge()
		frappe.delete_doc("CRM Lead Provider", PROVIDER, force=True, ignore_permissions=True)
		frappe.delete_doc("CRM Lead API Mapping", cls.contract, force=True, ignore_permissions=True)
		frappe.delete_doc("CRM Lead Source", SOURCE, force=True, ignore_permissions=True)
		partner_fixture.teardown()
		frappe.db.commit()
		super().tearDownClass()

	@classmethod
	def _purge(cls):
		for name in frappe.get_all("CRM Lead", filters={"mobile_no": ["like", "+91610004%"]}, pluck="name"):
			frappe.delete_doc("CRM Lead", name, force=True, ignore_permissions=True)
		frappe.db.delete("Integration Request", {"reference_doctype": "CRM Lead Provider", "reference_docname": PROVIDER})
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		self._purge()

	def _post(self, payload):
		"""POST through the guest endpoint, then work the stored row as the drain would; returns the row."""
		frappe.set_user("Guest")
		frappe.local.form_dict = frappe._dict({**payload, "token": TOKEN})
		with patch.object(channel, "is_enabled", return_value=True), patch.object(spine, "kick"):
			self.assertEqual(channel.webhook(), "ok")
		frappe.set_user("Administrator")
		name = frappe.get_all(
			"Integration Request", filters={"reference_docname": PROVIDER}, order_by="creation desc, name desc", pluck="name", limit=1
		)[0]
		spine._work(name)
		return frappe.get_doc("Integration Request", name)

	def _leads(self):
		return frappe.get_all("CRM Lead", filters={"mobile_no": "+91" + PHONE}, pluck="name")

	def test_a_post_lands_one_lead_with_the_providers_source_and_no_secret_is_stored(self):
		row = self._post(_post_body())
		self.assertEqual(row.status, "Completed", row.error)
		self.assertEqual(frappe.parse_json(row.data)["recover_url"], "***")

		[name] = self._leads()
		lead = frappe.get_doc("CRM Lead", name)
		self.assertEqual((lead.custom_vertical, lead.custom_group), (partner_fixture.VERTICAL, partner_fixture.GROUP))
		self.assertEqual((lead.source, lead.first_name), (SOURCE, "Zz"))
		self.assertEqual(lead.custom_source_origin, f"Lead provider: {PROVIDER}")
		[touch] = lead.custom_acquisition_profile
		self.assertEqual(touch.utm_campaign, "zz-winter")
		self.assertFalse(touch.utm_source, "NA is listed as empty, so it is never written")
		self.assertEqual((touch.stage_reached, touch.amount), ("Payment Page", 1499))

	def test_a_resent_post_and_a_test_post_make_nothing_more(self):
		self._post(_post_body())
		again = self._post(_post_body())
		test = self._post(_post_body(origin="test", phone="6100040002"))

		self.assertIn("already processed", again.output or "")
		self.assertEqual(test.status, "Cancelled")
		self.assertIn("test post", test.output or "")
		[name] = self._leads()
		self.assertEqual(len(frappe.get_doc("CRM Lead", name).custom_acquisition_profile), 1)
		self.assertFalse(frappe.db.exists("CRM Lead", {"mobile_no": "+916100040002"}))
