# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A provider that pushes leads to us, as an account row on the webhook spine; its contract sets the business line, its grid reads the post."""
from frappe import _, bold, throw
from frappe.model.document import Document

from tatva_connect import automation
from tatva_connect.lead_sync.channel import SWITCH_INBOUND
from tatva_connect.lead_sync.contract import allowed_field_keys, contract_of
from tatva_connect.lead_sync.form import IDENTITY_KEY
from tatva_connect.taxonomy.normalize import normalize_field
from tatva_connect.webhooks import ingress


class CRMLeadProvider(Document):
	def validate(self):
		# Turned on while its switch is off is refused, in the one sentence and title every surface uses.
		if self.enabled and self.has_value_changed("enabled"):
			automation.require(SWITCH_INBOUND, _("Lead Providers"))
		normalize_field(self, "account_name")
		ingress.assert_ingress_config(self)
		self._validate_mappings()

	def on_update(self):
		# The digest that makes token authentication one indexed read is derived here, never entered.
		ingress.sync_token_digests(self)

	def _validate_mappings(self):
		"""Every row lands in a field the contract allows, and one row reads the phone, the key a lead is found by."""
		allowed = allowed_field_keys(contract_of(self))
		for row in self.mappings:
			if row.field not in allowed:
				throw(
					_("'{0}' is not a field this contract allows (payload field '{1}'). Pick from the list — it shows exactly what the contract allows.").format(row.field, row.payload_key),
					title=_("Target Not In This Grain"),
				)
		if IDENTITY_KEY not in {row.field for row in self.mappings}:
			throw(
				_("Map a payload field to {0} — a lead is found by its phone, so a post without it cannot create one.").format(bold(IDENTITY_KEY)),
				title=_("Phone Mapping Required"),
			)
