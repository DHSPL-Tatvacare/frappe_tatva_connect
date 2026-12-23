# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A connected agent's OAuth token signs in to the MCP endpoint and cannot run another method through `cmd`.

Driven through `frappe.auth.validate_auth` with a real token, so it goes red if the hook is unregistered.
"""
import frappe
from frappe.app import make_form_dict
from frappe.auth import validate_auth
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

MCP = "/api/method/tatva_connect.mcp.server.endpoint"
RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
WRITE = "frappe.client.insert"


class TestBearerReach(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.user = "test@example.com"
		client = frappe.get_doc({
			"doctype": "OAuth Client", "app_name": "MCP reach test", "scopes": "all",
			"redirect_uris": "https://example.com/cb", "default_redirect_uri": "https://example.com/cb",
		}).insert()
		cls.token = frappe.generate_hash(length=30)
		frappe.get_doc({
			"doctype": "OAuth Bearer Token", "client": client.name, "user": cls.user, "scopes": "all",
			"access_token": cls.token, "status": "Active", "expires_in": 3600,
			"expiration_time": add_to_date(now_datetime(), hours=1),
		}).insert()

	def setUp(self):
		request, form_dict = getattr(frappe.local, "request", None), frappe.local.form_dict
		self.addCleanup(lambda: (setattr(frappe.local, "request", request), setattr(frappe.local, "form_dict", form_dict),
		                         frappe.set_user("Administrator")))

	def signs_in_as(self, path=MCP, authorization=None, **kwargs):
		frappe.set_user("Guest")
		headers = {"Authorization": authorization} if authorization else {}
		request = Request(EnvironBuilder(path=path, method="POST", headers=headers, **kwargs).get_environ())
		frappe.local.request = request
		make_form_dict(request)
		validate_auth()
		return frappe.session.user

	def test_an_mcp_call_signs_in_as_its_user(self):
		self.assertEqual(self.signs_in_as(authorization=f"Bearer {self.token}", json=RPC), self.user)

	def test_cmd_is_refused_wherever_the_token_carries_it(self):
		for case, kwargs in {
			"query": {"query_string": {"cmd": WRITE}},
			"form": {"data": {"cmd": WRITE}},
			"json": {"json": {**RPC, "cmd": WRITE}},
			"oauth path": {"path": "/api/method/frappe.integrations.oauth2.openid_profile", "query_string": {"cmd": WRITE}},
		}.items():
			for scheme in ("Bearer", "bearer"):
				with self.subTest(case, scheme=scheme), self.assertRaises(frappe.PermissionError):
					self.signs_in_as(authorization=f"{scheme} {self.token}", **kwargs)

	def test_a_request_without_a_token_keeps_cmd(self):
		self.assertEqual(self.signs_in_as(query_string={"cmd": "frappe.ping"}), "Guest")
