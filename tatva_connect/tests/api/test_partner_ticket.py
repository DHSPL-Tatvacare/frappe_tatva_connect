# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The partner ticket API, driven as a real partner key on the fixture grain: line fence, contact by phone, comment scope."""
import unittest

import frappe

from tatva_connect.api import partner_ticket
from tatva_connect.api._base import ACTION_CREATED
from tatva_connect.taxonomy import grain
from tatva_connect.tests.api import partner_fixture

PARTNER = "ticket.fixture.partner@example.test"
TICKET = "HD Ticket"


class TestPartnerTicket(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		partner_fixture.mint_partner(PARTNER)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		partner_fixture.teardown()
		frappe.db.commit()

	def setUp(self):
		self._form = frappe.form_dict
		frappe.set_user(PARTNER)

	def tearDown(self):
		frappe.form_dict = self._form
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def hit(self, fn, **args):
		frappe.local.response = frappe._dict()
		frappe.form_dict = frappe._dict(args)
		fn()
		return dict(frappe.local.response)

	def create(self, **args):
		answer = self.hit(partner_ticket.ticket_create, **{"subject": "Fixture ticket", **args})
		self.assertEqual(answer.get("status"), "success", answer)
		self.assertEqual(answer["action"], ACTION_CREATED)
		return answer["data"]

	def an_off_line_ticket(self):
		frappe.set_user("Administrator")
		try:
			return frappe.get_doc({"doctype": TICKET, "subject": "Off-line ticket", "via_customer_portal": 1}).insert().name
		finally:
			frappe.set_user(PARTNER)

	def as_admin(self, write):
		frappe.set_user("Administrator")
		try:
			return write()
		finally:
			frappe.set_user(PARTNER)

	def source(self, name):
		"""An HD Ticket Source row, made through the document API and rolled back with the test."""
		if not frappe.db.exists("HD Ticket Source", name):
			self.as_admin(lambda: frappe.get_doc({"doctype": "HD Ticket Source", "__newname": name}).insert())
		return name

	def pin(self, ticket_source):
		"""Set the caller's contract Ticket Source, as an operator does in Desk."""
		def write():
			contract = frappe.get_doc("CRM Lead API Mapping", {"partner_user": PARTNER})
			contract.ticket_source = ticket_source
			contract.save()
		self.as_admin(write)

	def pin_program(self, program):
		"""Pin the caller's contract to one program (FORCED mode), rolled back with the test."""
		def write():
			if not frappe.db.exists("CRM Program", program):
				frappe.get_doc({"doctype": "CRM Program", "program_name": program}).insert()
			contract = frappe.get_doc("CRM Lead API Mapping", {"partner_user": PARTNER})
			contract.program = program
			contract.save()
		self.as_admin(write)
		return program

	def test_a_contract_that_pins_a_ticket_source_stamps_it_over_the_senders_and_stops_offering_it(self):
		sent, pinned = self.source("ZZ Fixture Sent"), self.source("ZZ Fixture Pinned")
		self.assertEqual(self.create(mobile_no="+919812398008", ticket_source=sent)["ticket_source"], sent)
		self.pin(pinned)
		self.assertEqual(self.create(mobile_no="+919812398008", ticket_source=sent)["ticket_source"], pinned)
		offered = [f["fieldname"] for f in self.hit(partner_ticket.ticket_schema)["data"]["fields"]]
		self.assertNotIn("ticket_source", offered)

	def test_a_bucket_is_sent_and_filtered_by_its_name_and_lands_on_the_callers_line(self):
		other = ("Goodflip-Care", "Anaya", "Nivolumab")
		if not frappe.db.exists("CRM Grain", "::".join(other)):
			self.skipTest("this bench has no second line")
		ours, theirs = (self.as_admin(lambda axes=axes: frappe.get_doc({
			"doctype": "HD Ticket Bucket", "label": "ZZ Partner Bucket", "vertical": axes[0], "group": axes[1], "program": axes[2]}).insert().name)
			for axes in ((partner_fixture.VERTICAL, partner_fixture.GROUP, ""), other))
		made = self.create(mobile_no="+919812398031", ticket_bucket="ZZ Partner Bucket")
		self.assertEqual((made["ticket_bucket"], made["ticket_bucket_label"]), (ours, "ZZ Partner Bucket"))
		self.assertNotEqual(ours, theirs)
		listed = self.hit(partner_ticket.ticket_list, ticket_bucket="ZZ Partner Bucket", limit=200)["data"]["tickets"]
		self.assertIn(made["name"], [t["name"] for t in listed])
		refused = self.hit(partner_ticket.ticket_create, subject="Fixture ticket", mobile_no="+919812398032", ticket_bucket="ZZ No Such Bucket")
		self.assertEqual(refused.get("status"), "error", refused)

	def test_a_ticket_lands_on_the_callers_line(self):
		program = self.pin_program("ZZ Fixture Program")
		row = frappe.db.get_value(TICKET, self.create(mobile_no="+919812398001")["name"], grain.own_columns(TICKET))
		self.assertEqual(row, (partner_fixture.VERTICAL, partner_fixture.GROUP, program))

	def test_a_new_number_creates_a_nameless_contact_in_e164(self):
		contact = frappe.get_doc("Contact", self.create(mobile_no="9812398002")["contact"])
		self.assertEqual([p.phone for p in contact.phone_nos], ["+919812398002"])
		self.assertFalse(contact.first_name)

	def test_the_same_number_in_another_spelling_reuses_the_contact(self):
		first = self.create(mobile_no="+919812398003")["contact"]
		self.assertEqual(self.create(mobile_no="09812398003")["contact"], first)

	def test_email_is_where_replies_go_and_a_bad_number_is_refused(self):
		self.assertEqual(self.create(mobile_no="+919812398004", email="patient@example.test")["email"],
		                 "patient@example.test")
		answer = self.hit(partner_ticket.ticket_create, subject="Bad", mobile_no="12")
		self.assertEqual(answer.get("status"), "error", answer)

	def test_a_partner_still_changes_the_ticket_it_raised(self):
		made = self.create(mobile_no="+919812398041", email="patient@example.test", description="First words")
		answer = self.hit(partner_ticket.ticket_update, name=made["name"], subject="Corrected subject", email="carer@example.test")
		self.assertEqual(answer.get("status"), "success", answer)
		self.assertEqual((answer["data"]["subject"], answer["data"]["email"]), ("Corrected subject", "carer@example.test"))

	def test_a_ticket_off_the_callers_line_is_not_found_and_not_listed(self):
		name = self.an_off_line_ticket()
		self.assertEqual(self.hit(partner_ticket.ticket_get, name=name)["error"]["code"], "not_found")
		listed = self.hit(partner_ticket.ticket_list, limit=200)["data"]["tickets"]
		self.assertNotIn(name, [t["name"] for t in listed])

	def test_a_comment_needs_a_ticket_on_the_callers_line(self):
		own = self.create(mobile_no="+919812398005")["name"]
		made = self.hit(partner_ticket.comment_create, ticket=own, content="<p>ok</p>")["data"]
		self.assertEqual((made["ticket"], made["commented_by"]), (own, PARTNER))
		refused = self.hit(partner_ticket.comment_create, ticket=self.an_off_line_ticket(), content="<p>no</p>")
		self.assertEqual(refused["error"]["code"], "not_found")

	def test_comment_get_bulk_filters_match_the_list(self):
		"""comment_get_bulk without names reads the same comments as comment_list, and each carries its stamps."""
		own = self.create(mobile_no="+919812398004")["name"]
		made = [self.hit(partner_ticket.comment_create, ticket=own, content=f"<p>c{i}</p>")["data"]["name"] for i in range(3)]
		for dates in ({}, {"created_after": "2000-01-01 00:00:00"}, {"created_after": "2999-01-01 00:00:00"}):
			with self.subTest(filters=dates):
				listed = self.hit(partner_ticket.comment_list, ticket=own, **dates)["data"]
				bulk = self.hit(partner_ticket.comment_get_bulk, ticket=own, **dates)
				self.assertEqual([r["data"]["name"] for r in bulk["results"]], [c["name"] for c in listed["comments"]])
				self.assertEqual(bulk["paging"]["total"], listed["total"])
		rows = self.hit(partner_ticket.comment_get_bulk, names=made[:1])["results"]
		self.assertTrue(rows[0]["data"]["creation"] and rows[0]["data"]["modified"])

	def test_a_first_ticket_is_tagged_as_stock_tags_it_and_the_partner_stays_the_caller(self):
		from helpdesk.api.tags import FIRST_TICKET_TAG

		name = self.create(mobile_no="+919812398007", email="first.requester@example.test")["name"]
		self.assertIn(FIRST_TICKET_TAG, frappe.db.get_value(TICKET, name, "_user_tags") or "")
		self.assertEqual(frappe.session.user, PARTNER)

	def test_outside_the_partner_lane_helpdesk_still_refuses_a_non_agent_naming_a_contact(self):
		contact = self.create(mobile_no="+919812398006")["contact"]
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": TICKET, "subject": "Direct", "contact": contact}).insert(ignore_permissions=True)
