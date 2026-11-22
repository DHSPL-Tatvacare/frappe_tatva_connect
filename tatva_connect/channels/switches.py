"""Per-account webhook event switches: the account form lists exactly the events its adapter declares, and the spine
processes only the ones ticked. The adapter's `DECLARATION.events` is the one list; nothing here or in a fixture restates it."""
import frappe

from tatva_connect.channels import resolve
from tatva_connect.webhooks import registry

# The account's child table of switches (`CRM Channel Event` rows: `event`, `enabled`).
FIELD = "custom_channel_events"


def sync(doc) -> None:
	"""Make the account's switch rows equal its adapter's declared events, in declared order, keeping every tick."""
	events = _declared_events(doc)
	rows = doc.get(FIELD) or []
	if events is None or [row.event for row in rows] == list(events):
		return
	ticked = {row.event for row in rows if row.enabled}
	doc.set(FIELD, [{"event": name, "enabled": 1 if name in ticked else 0} for name in events])


def sync_accounts() -> None:
	"""after_migrate: every account's switch table lists its adapter's events, all unticked, so the form shows them before any save."""
	for cfg in registry.CHANNELS.values():
		doctype = cfg["account_doctype"]
		if not frappe.get_meta(doctype).has_field(FIELD):
			continue
		for name in frappe.get_all(doctype, pluck="name"):  # authz-ok: tier-a — migrate, every account's own switch rows
			doc = frappe.get_doc(doctype, name)
			before = [(row.event, row.enabled) for row in doc.get(FIELD) or []]
			sync(doc)
			if [(row.event, row.enabled) for row in doc.get(FIELD) or []] != before:
				# Rows only, through frappe's own child-table writer: a full save would re-run the account's validate and could abort the migrate.
				doc.update_child_table(FIELD)
				frappe.clear_document_cache(doctype, name)


def declined(adapter, payload, event, account) -> str | None:
	"""Why the spine must not process this delivery, or None. An adapter that declares no events has no switches."""
	declaration = getattr(adapter, "DECLARATION", None)
	events = getattr(declaration, "events", ())
	if not events:
		return None
	name = adapter.event_type(payload, event)
	if name not in events:
		return f"eventType {name or '(none)'} is not supported"
	rows = frappe.get_cached_doc(declaration.account_doctype, account).get(FIELD) if account else []
	if not any(row.event == name and row.enabled for row in rows or []):
		return f"eventType {name} is switched off on this account"
	return None


def _declared_events(doc):
	"""The events this account's adapter declares, or None when its provider has no adapter."""
	return resolve.adapter_for(doc).DECLARATION.events if resolve.has_adapter(doc) else None
