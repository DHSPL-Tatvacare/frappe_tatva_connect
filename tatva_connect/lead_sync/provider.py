# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""The lead channel's one reader: a provider's post, read through the mapping grid on its CRM Lead Provider row.

THIS IS NOT A SECOND WRITE PATH. The grid turns payload fields into catalog keys, `contract.stage` places
them, and `contract.land` writes them through the same `_upsert_one` Facebook and the partner API end in.
No vendor and no field name lives here: the row names the business line (its contract), the Source and
every field, so a new provider or a new field is a Desk edit.
"""
import frappe
from frappe.utils import cstr, get_datetime

from tatva_connect.api._base import _norm_phone
from tatva_connect.api.partner import _catalog
from tatva_connect.channels import contract as channel_contract
from tatva_connect.lead import leads
from tatva_connect.lead_sync.catalog_seed import TOUCH_KEY
from tatva_connect.lead_sync.contract import allowed_field_keys, contract_of, land, stage
from tatva_connect.lead_sync.form import IDENTITY_KEY
from tatva_connect.lead_sync.source import TatvaFacebookSyncSource

ACCOUNT_DOCTYPE = "CRM Lead Provider"

DECLARATION = channel_contract.declare(
	channel="lead",
	provider="Field Mapping",
	account_doctype=ACCOUNT_DOCTYPE,
	# A lead post reports no delivery of anything we sent.
	outcomes=set(),
	capabilities=set(),
	# `_upsert_one` stores the number with its country code, whatever shape it arrives in.
	number_format=channel_contract.E164_PLUS,
	# A provider sends one kind of post, so there is no per-event switch.
	events=(),
)


def screen(payload, event, account):
	"""(wanted, reason). A test post, or one with no phone, is kept in the log and never becomes a lead."""
	provider = _provider(account)
	if provider.skip_field and cstr(_read(payload, provider.skip_field)) == provider.skip_value:
		return False, f"{provider.skip_field} is {provider.skip_value}, a test post"
	if not read(payload, provider).get(IDENTITY_KEY):
		return False, f"no phone: nothing in the post is mapped to {IDENTITY_KEY} with a value"
	return True, None


def already_processed(payload, event, account):
	"""True when the lead already holds this post's acquisition row with the same values; spares the save and its workflows."""
	provider = _provider(account)
	values = read(payload, provider)
	if not values.get(TOUCH_KEY):
		return False
	terms = contract_of(provider)
	lead = frappe.db.get_value(
		"CRM Lead", leads.dedup_anchor(_norm_phone(values[IDENTITY_KEY]), terms.vertical, terms.crm_group), "name"
	)
	section = TOUCH_KEY.partition(":")[0]
	row = {key.partition(":")[2]: value for key, value in values.items() if key.partition(":")[0] == section}
	return bool(lead) and bool(frappe.db.exists("CRM Acquisition Profile", {"parenttype": "CRM Lead", "parent": lead, **row}))


def handle(payload, event, account):
	"""Stage every mapped value the contract allows, stamp where the lead came from, and land it."""
	provider = _provider(account)
	terms = contract_of(provider)
	allowed = allowed_field_keys(terms)
	item, keys, refused = {}, [], []
	for field_key, value in read(payload, provider).items():
		if field_key not in allowed:
			refused.append(field_key)
			continue
		keys.append(field_key)
		stage(item, field_key, value)
	if refused:
		# The grid was checked on save; a contract narrowed since then drops these until the row is fixed.
		frappe.log_error(title="lead provider: mapped field is not granted by the contract", message=f"provider={account} dropped={sorted(refused)}")
	keys.append("lead:custom_source_origin")
	stage(item, "lead:custom_source_origin", f"Lead provider: {account}")
	return land(terms, item, keys, source=provider.source)


def read(payload, provider):
	"""{catalog key: value} for every grid row whose payload field carries a value; Datetime values moved onto the site clock."""
	empty = {line.strip().lower() for line in cstr(provider.empty_values).splitlines() if line.strip()}
	values = {}
	for row in provider.mappings:
		value = _read(payload, row.payload_key)
		if value is None or cstr(value).strip().lower() in empty | {""}:
			continue
		values[row.field] = _site_time(value) if _is_datetime(row.field) else value
	return values


def account_for_payload(payload, event):
	"""The receiving provider on REPLAY of a row stored without one: the one enabled provider, or None."""
	names = frappe.get_all(ACCOUNT_DOCTYPE, filters={"enabled": 1}, pluck="name", limit=2)
	return names[0] if len(names) == 1 else None


def _provider(account):
	return frappe.get_cached_doc(ACCOUNT_DOCTYPE, account)


def _read(payload, path):
	"""The value at a dotted path in the payload, or None."""
	value = payload
	for part in cstr(path).strip().split("."):
		if not isinstance(value, dict):
			return None
		value = value.get(part)
	return value


def _is_datetime(field_key):
	section, _, fieldname = field_key.partition(":")
	doctype = _catalog()["section_doctype"].get(section)
	df = frappe.get_meta(doctype).get_field(fieldname) if doctype else None
	return bool(df) and df.fieldtype == "Datetime"


def _site_time(value):
	"""A time with an offset moved onto the site clock; a time without one is already site time."""
	return TatvaFacebookSyncSource.site_time(value) if get_datetime(value).tzinfo else get_datetime(value)
