# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Assignment off a NAMED FIELD — the one behaviour in the fork that answered to nothing.

Two different things assign in this product and they are not the same mechanism:

  * frappe's **Assignment Rule** decides WHO to assign (round robin, least-loaded) when nobody is named.
    It is frappe's own code, reached through `doc_events["*"]`, and it stands down when an assignment
    already exists.
  * the fork's **assign_agent / assign_to** mirror a name ALREADY on the record — `CRM Lead.lead_owner`,
    `CRM Task.assigned_to` — into a real assignment, so the record lands in that person's list.

Only the second is ours to govern, and until now it was governed by nothing: no switch, no flag, no
operator row. That is what produced 496 unwanted ToDo rows on a 250-lead load with every switch off, and
what a 5,000-row import would multiply.

A LEAD is gated: its mixin asks the registry and then delegates, so with the switch on the behaviour is
byte-identical to the fork's. A TASK is held by its `assigned_to` column alone — every surface that asks
who holds a task reads that column — so the fork's mirroring ToDo is not written.

The workflow engine assigns through frappe's own `ignore_permissions`, exactly as frappe's Assignment Rule
does: the session it runs under may be Guest (an intake form) and must never be switched.

The bulk lane comes free: `is_enabled` answers differently inside a bulk job (automation/settings.py), so
an import goes quiet without this module knowing anything about imports.

Mixed in ahead of the native class in `list_engine/columns.py`, which owns the `override_doctype_class`
entry for both doctypes. The logic lives here because that file declares listing columns and nothing else.
"""
import frappe
from frappe import _
from frappe.utils import nowdate

from tatva_connect.automation import settings as automation
from tatva_connect.notifications import batch

LEAD_OWNER = "Lead::Assignment::owner"
# Structural: the most a draw's skipped list adds to its step row, so a large pool cannot grow the text without bound.
SKIPPED_CHARS = 2000
# A draw's step row: `assigned to <user> · skipped: <user>=<reason>, …`. The analytics fact parses it, so writer and reader share these.
ASSIGNED, SKIPPED, ITEM, PAIR = "assigned to ", " · skipped: ", ", ", "="


def current_assignees(doctype, name):
	"""Who holds this record now: every Open ToDo on it."""
	return [row.owner for row in _held(doctype, name)]


def _held(doctype, name):
	"""Every Open ToDo on the record, uncapped: frappe's `assign_to.get` stops at five holders."""
	return frappe.get_all(
		"ToDo", filters={"reference_type": doctype, "reference_name": name, "status": "Open"},
		fields=["name", "allocated_to as owner"],
	)


def may_hold(user, axes):
	"""Does the data grain `axes` entitle `user` to a record of it; one with no axes has none to enforce. A pool's draw and the check after it both ask this."""
	from tatva_connect.access import entitlement

	return not any(axes) or entitlement.grain_entitled(axes, user=user)


def line_of(doc, axes):
	"""The line a workflow's record is held to: its own, else its run's `axes` (a record that carries none)."""
	from tatva_connect.taxonomy import grain

	return own if any(own := grain.own_of(doc)) else tuple(axes or ())


def nobody_may_hold(rule_name, doctype, name, axes):
	"""Is no member of the pool entitled to the record, so that waiting for one of them would never give it out."""
	members, line = frappe.get_cached_doc("Assignment Rule", rule_name)._members(), line_of(frappe.get_doc(doctype, name), axes)
	return bool(members) and not any(may_hold(member.user, line) for member in members)


def assert_entitled(user, axes):
	"""Refuse a workflow assignment to someone the record's data grain does not entitle."""
	grain = tuple((a or "") for a in (axes or ("", "", "")))
	if user and not may_hold(user, grain):
		raise PermissionError(
			f"{user} is not entitled to {'/'.join(a or '*' for a in grain)} — a workflow may not assign a "
			"record to someone who may not see it"
		)


def assign_for_workflow(doctype, name, user, axes, replace=False, note=None):
	"""A workflow gives a record to one person: entitled to its grain, then through the one system assignment."""
	assert_entitled(user, axes)
	assign_for_system(doctype, name, user, replace=replace, note=note or _("Assigned by a workflow"))


def assign_for_system(doctype, name, user, replace=False, note=None, assignment_rule=None, date=None):
	"""Every assignment the system makes on its own, through the one door: frappe's alert, or its batch's wave."""
	return assign(doctype, name, user, replace=replace, note=note, ignore_permissions=True, assignment_rule=assignment_rule, date=date)


def draw_from_pool(rule_name, doctype, name, axes):
	"""A workflow gives a record to the next person in an Assignment Rule: frappe's own `do_assignment`, which assigns without the caller's permission, its pick checked; `(user or None, {skipped member: the rule that skipped them})`."""
	if not rule_name:
		return None, {}
	rule = frappe.get_cached_doc("Assignment Rule", rule_name)
	if rule.is_rule_not_applicable_today():
		return None, {}
	rule.skipped = {}  # the Credit Weighted draw fills it, as frappe's rule keeps `last_user`; another rule names no one it skipped
	# `as_dict()` is what frappe hands its own rules, and `do_assignment` renders the rule's description against it.
	doc = frappe.get_doc(doctype, name).as_dict()
	line = line_of(doc, axes)
	rule.flags.workflow_line = line  # the draw passes over anyone `assert_entitled` below would refuse
	try:
		assigned = rule.do_assignment(doc)
	finally:
		rule.flags.workflow_line = None  # the rule is the cached document, which a later save draws from too
	user = next(iter(current_assignees(doctype, name)), None) if assigned else None
	assert_entitled(user, line)
	return user, rule.skipped


def skipped_note(skipped):
	"""` · skipped: user=reason, …` for a draw's step row, capped at SKIPPED_CHARS with `+N more`; empty when no one was skipped."""
	shown = ""
	for i, (user, why) in enumerate(skipped.items()):
		part = f"{shown}{ITEM}{user}{PAIR}{why}" if shown else f"{user}{PAIR}{why}"
		if len(part) > SKIPPED_CHARS:
			return f"{SKIPPED}{shown} +{len(skipped) - i} more"
		shown = part
	return f"{SKIPPED}{shown}" if shown else ""


def assign(doctype, name, user, replace=False, notify=True, note=None, ignore_permissions=False, assignment_rule=None, date=None):
	"""Give a record to `user`, beside its holders or in their place; `notify=False` writes the same ToDo without the alert, share and follow frappe's `assign_to` cannot switch off, and `ignore_permissions` and `assignment_rule` are frappe's own; True when it wrote one."""
	from frappe.desk.form import assign_to

	if notify and batch.covers():  # a batch tells the person itself, once per wave (notifications/batch.py)
		wrote = assign(doctype, name, user, replace, False, note, ignore_permissions, assignment_rule, date)
		if wrote:
			batch.count(user, doctype, name)
		return wrote
	held = _held(doctype, name)
	for row in held if replace else ():
		if row.owner != user:
			_release(doctype, name, row, False, ignore_permissions)  # a holder moved off is never told; the new holder is
	if any(row.owner == user for row in held):
		if replace and not notify:
			_set_assigned_to(doctype, name, user)
		return
	if notify:
		assign_to._add({"doctype": doctype, "name": name, "assign_to": [user], "description": note, "assignment_rule": assignment_rule}, ignore_permissions=ignore_permissions)
		return True
	# Not gated here: the door that takes a caller's docnames checks it, as `assign_to._add` checks and its ToDo insert does not.
	frappe.get_doc({
		"doctype": "ToDo", "allocated_to": user, "reference_type": doctype, "reference_name": name,
		"description": note or _("Assignment for {0} {1}").format(doctype, name),
		"status": "Open", "date": date or nowdate(), "assigned_by": frappe.session.user,
		"assignment_rule": assignment_rule,  # frappe's unassign and close conditions find a rule's own ToDos by it
	}).insert(ignore_permissions=True)
	_set_assigned_to(doctype, name, user)
	return True


def unassign(doctype, name, user, notify=True):
	"""Take a record off `user`; `notify=False` cancels without frappe's alert."""
	for row in _held(doctype, name):
		if row.owner == user:
			_release(doctype, name, row, notify)
	if not notify and frappe.get_meta(doctype).get_field("assigned_to") and frappe.db.get_value(doctype, name, "assigned_to") == user:
		frappe.db.set_value(doctype, name, "assigned_to", None, update_modified=False)


def clear(doctype, name):
	"""The one clear step, as frappe's: every holder off the record, silently; the owner stays."""
	for user in current_assignees(doctype, name):
		unassign(doctype, name, user, notify=False)


def withdraw_share(doc, method=None):
	"""ToDo on_update: a person taken off a lead loses its share, unless they still own it or hold another live ToDo on it."""
	if doc.reference_type != "CRM Lead" or doc.status != "Cancelled" or not doc.has_value_changed("status"):
		return
	_withdraw(doc.reference_name, doc.allocated_to)


def withdraw_owner_share(doc, method=None):
	"""CRM Lead on_update: an owner emptied loses the share too, unless they still hold a live ToDo on the lead."""
	before = doc.get_doc_before_save()
	if before and before.lead_owner and not doc.lead_owner:
		_withdraw(doc.name, before.lead_owner)


def _withdraw(name, user):
	"""Take `user`'s share off the lead unless they still own it or hold a live ToDo on it."""
	if not user or frappe.db.get_value("CRM Lead", name, "lead_owner") == user:
		return
	live = {"reference_type": "CRM Lead", "reference_name": name, "allocated_to": user, "status": ["!=", "Cancelled"]}
	if frappe.db.exists("ToDo", live):
		return
	_unshare(name, user)


def _unshare(name, user):
	from frappe import share

	share.remove("CRM Lead", name, user, flags={"ignore_share_permission": True, "ignore_permissions": True})


def _set_owner(name, owner):
	"""Write `lead_owner` without a save, and record it in the lead's history the way `Document.save_version` does."""
	old = frappe.get_doc("CRM Lead", name)
	new = frappe.get_doc(old.as_dict())
	new.lead_owner = owner
	frappe.db.set_value("CRM Lead", name, "lead_owner", owner, update_modified=False)
	version = frappe.new_doc("Version")
	if version.update_version_info(old, new):
		version.insert(ignore_permissions=True)


def _release(doctype, name, row, notify, ignore_permissions=False):
	"""One holder off the record, Cancelled and never Closed: frappe's `remove`, or the same ToDo save minus its `notify_assignment` line."""
	from frappe.desk.form import assign_to

	if notify:
		assign_to._remove(doctype, name, row.owner, ignore_permissions=ignore_permissions)
		return
	todo = frappe.get_doc("ToDo", row.name)
	todo.status = "Cancelled"
	todo.save(ignore_permissions=True)


def _set_assigned_to(doctype, name, user):
	if frappe.get_meta(doctype).get_field("assigned_to"):
		frappe.db.set_value(doctype, name, "assigned_to", user, update_modified=False)


class LeadAssignmentGate:
	"""`CRM Lead.lead_owner` -> a real assignment, gated. Mix in BEFORE `CRMLead`."""

	def assign_agent(self, agent):
		if not automation.is_enabled(LEAD_OWNER):
			return
		# The save writes the owner and its history itself, so the ToDo hook must not write them a second time.
		frappe.flags.in_owner_change = True
		try:
			if batch.covers():  # the one door tells the new owner through its batch, once per wave
				assign(self.doctype, self.name, agent, ignore_permissions=True)
			else:
				super().assign_agent(agent)
		finally:
			frappe.flags.in_owner_change = False

	def share_with_agent(self, agent):
		# A DocShare per record; visibility reads `lead_owner` directly (internal_contract_seed), never the share.
		if not automation.is_enabled(LEAD_OWNER):
			return
		super().share_with_agent(agent)


class TaskHeldByColumn:
	"""`CRM Task.assigned_to` is who holds a task, and the fork's mirroring ToDo is not written. Mix in BEFORE `CRMTask`.

	`unassign_from_previous_user` stays stock: it cancels a ToDo an earlier writer left on the task."""

	def assign_to(self):
		return


# Frappe's Assignment Rule records its pick as a ToDo and never touches `lead_owner`; a form-born lead
# therefore lands ownerless while every reporting surface in this product reads that column.
OWNER_FROM_RULE = "Lead::Assignment::from_rule"


def on_assignment_set_owner(doc, method=None):
	"""ToDo.after_insert — stamp `lead_owner` with the assignee, but ONLY when nobody owns the lead yet.

	THE GAP THIS CLOSES. A lead has three births: the Create Lead modal names the creating rep
	(LeadModal.vue), the LSQ load names the migrated owner (mapping.json `OwnerIdEmailAddress`), and a
	public enrolment form names nobody. Only the third arrives ownerless, and it is exactly the traffic
	the Anaya Assignment Rules serve. Visibility, notifications and the read grant all answer off the
	ToDo and are unaffected — but `Leads by Owner`, `SLA Misses by Owner`, the Lead Owner list column and
	the spotlight owner facet all name the COLUMN, so an ownerless lead reads blank on four surfaces.

	WHO ASSIGNED DECIDES WHETHER IT OVERWRITES. A round-robin pick must never displace an owner somebody
	chose — a rep's own lead, a manager's hand-off, the migrated LSQ owner — so a rule only FILLS an empty
	column. A person assigning is the opposite case: handing a lead to someone IS the decision, and a
	sales desk expects the owner to move with it. The two are told apart by the SESSION, not by
	`ToDo.assignment_rule`: a rule stamps that column, but the workflow engine's `Assign to User` node
	does not, so reading it would let a Flow displace a manager's decision while a round robin correctly
	could not. Everything automated runs as Administrator; a rep clicking Assign runs as themselves.

	`db.set_value` because it writes the column and fires NO document events: crm assigns off
	`lead_owner` changing (crm_lead.py:86-96), so a `save()` here would raise a second ToDo and re-enter
	this handler. The write is deliberately invisible to the document layer for that reason.
	"""
	if doc.reference_type != "CRM Lead" or not doc.allocated_to:
		return
	if not automation.is_enabled(OWNER_FROM_RULE) or frappe.flags.in_owner_change:
		return
	owner = frappe.db.get_value("CRM Lead", doc.reference_name, "lead_owner")
	if owner == doc.allocated_to:
		return
	# Nothing automated displaces a chosen owner: the engine flags its own writes, and every other automation runs as Administrator.
	if owner and (frappe.flags.get("in_workflow") or frappe.session.user in ("Administrator", "Guest")):
		return
	move_owner(doc.reference_name, doc.allocated_to, displaced=bool(owner))


def move_owner(lead, user, displaced):
	"""Make `user` the lead's owner; a displaced owner also loses their share."""
	_set_owner(lead, user)
	if displaced:
		# A displaced owner takes crm's own owner-change step (crm_lead.py:86-87), which the write above skips: the new owner holds the share and every earlier one is withdrawn.
		frappe.get_doc("CRM Lead", lead).share_with_agent(user)
