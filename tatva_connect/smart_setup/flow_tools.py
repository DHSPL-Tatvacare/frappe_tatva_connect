# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Smart Setup as Frappe Flow tools: its own checklist, and its own Copy taken no further than the test that rolls back.

Only Flow imports this module, through the `flow_tools` hook. No tool here applies, restores or turns on a setup: a person does that on the form.
"""
import time
from collections import Counter

import frappe
from frappe import _
from frappe.flow import ToolContext, tool

from tatva_connect.flow.approval import person_approves
from tatva_connect.mcp import desk
from tatva_connect.smart_setup import api, bundle, parts
from tatva_connect.taxonomy import grain

LIMIT = 60
WAIT_SECONDS = 20  # how long one read waits for a running test before it answers "still running"
RUNBOOK = "crm-configuration/runbooks/new-grain"


def _axes(name):
	"""A grain's three axes, for a person who may use Smart Setup and read this grain."""
	frappe.has_permission(api.DOCTYPE, "read", throw=True)
	api.require_enabled()
	doc = frappe.get_doc("CRM Grain", name)
	doc.check_permission("read")
	return tuple(doc.get(axis) or "" for axis in grain.AXES)


@tool
def list_grains(text: str = "", *, ctx: ToolContext) -> list:
	"""Grains whose name contains `text`. A grain is one product line, group and program. Use a returned name exactly."""
	return frappe.get_list("CRM Grain", {"name": ("like", f"%{text}%")}, pluck="name", order_by="name asc", limit=LIMIT)


@tool
def check_grain(grain_name: str, *, ctx: ToolContext) -> list:
	"""What one grain has and still needs, part by part in go-live order, read live.
	`status` is Done (exists and is on), Switched Off (built but off), Missing (needed) or Not Set Up (optional). `handbook` is the page that sets the part up."""
	_axes(grain_name)
	return [{**{key: row[key] for key in ("part", "status", "found", "next_step")}, "open": desk.page_url(row["route"]),
	         "handbook": f"{RUNBOOK}/{row['step']}"} for row in parts.check(grain_name)]


@tool
def list_grain_records(grain_name: str, part: str, *, ctx: ToolContext) -> dict:
	"""The records one part holds for exactly this grain, such as its Pools or Workflows, and which are on. `part` is a name check_grain returned."""
	axes = _axes(grain_name)
	found = next((row for row in parts.PARTS if row.label == part and row.lands), None)
	if not found:
		frappe.throw(_("Pick one of: {0}.").format(", ".join(row.label for row in parts.PARTS if row.lands)))
	scope = {column: value or ("is", "not set") for column, value in zip(grain.columns(found.doctype, every=True), axes, strict=True) if column}
	names = frappe.get_list(found.doctype, {**(found.gather or {}), **scope}, pluck="name", order_by="name asc", limit=0)
	return {"total": len(names), "records": [{"name": name, "on": parts.is_on(found.doctype, name)} for name in names[:LIMIT]]}


def _copy_card(args):
	return _("Test a copy of {0} onto {1}. It adds one Smart Setup record. The copied records are rolled back.").format(
		args.get("source_grain"), args.get("target_grain"))


@person_approves(_copy_card)
def test_grain_copy(source_grain: str, target_grain: str, *, ctx: ToolContext) -> dict:
	"""Create a Smart Setup that copies one grain's setup onto another existing grain, and start its test. Read the result with read_grain_copy."""
	_axes(source_grain)
	_axes(target_grain)
	setup = frappe.get_doc({"doctype": api.DOCTYPE, "direction": "Copy", "source_grain": source_grain, "target_grain": target_grain}).insert()
	api.start(setup.name, "preview")
	return {"setup": setup.name}


@tool
def read_grain_copy(setup: str, *, ctx: ToolContext) -> dict:
	"""How a Smart Setup copy stands: its status, what it would create by part and how that arrives, each refused record with the reason, what needs a look, and what a person sets up by hand.
	Records that arrive Ready work as soon as a person applies the copy; Draft and Switched Off ones do not. It waits a little for a running test."""
	frappe.has_permission(api.DOCTYPE, "read", doc=setup, throw=True)
	for _second in range(WAIT_SECONDS):
		if frappe.db.get_value(api.DOCTYPE, setup, "status") not in api.RUNNING:
			break
		time.sleep(1)
		frappe.db.rollback()  # a fresh snapshot, so the worker's commit is seen; this tool writes nothing
	doc = frappe.get_doc(api.DOCTYPE, setup)
	refused = [row for row in doc.items if row.action == bundle.REFUSED]
	passed = [row for row in doc.items if row.action != bundle.REFUSED]
	counts = Counter((row.part, row.action, row.arrives_as or "") for row in passed)
	return {
		"status": doc.status, "still_running": doc.status in api.RUNNING, "error": doc.error, "open": desk.form_url(api.DOCTYPE, setup),
		"by_part": [{"part": part, "action": action, "arrives_as": arrives, "records": count} for (part, action, arrives), count in counts.items()],
		"refused": [{"part": row.part, "record": row.record, "reason": row.message} for row in refused[:LIMIT]],
		"needs_a_look": [{"part": row.part, "record": row.record, "note": row.message} for row in passed if row.message][:LIMIT],
		"by_hand": [{"part": row["label"], "handbook": f"{RUNBOOK}/{row['step']}"} for row in parts.by_hand()],
	}
