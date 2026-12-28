# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The Workflow Agent's tools for Frappe Flow: they read the palette, fields and setup records the canvas reads, and write Drafts only.

Only Flow imports this module, through the `flow_tools` hook. No tool here publishes, activates, suspends or archives.
"""
import frappe
from frappe import _
from frappe.desk.search import search_link
from frappe.flow import ToolContext, tool

from tatva_connect.authoring import lifecycle
from tatva_connect.flow.approval import person_approves
from tatva_connect.mcp import palette, words
from tatva_connect.taxonomy import grain
from tatva_connect.workflow_engine import context, registry
from tatva_connect.workflows import api

LIMIT = 25
SHOWN = 100  # characters of one setting an approval card shows


def _node(row):
	return {"node_id": row.get("node_id"), "node_type": row.get("node_type"), "config": registry.config_of(row) or {},
	        "edges": [{"from_output": e.get("from_output"), "to_node": e.get("to_node")} for e in row.get("edges") or []]}


def _wire(nodes):
	"""The agent's nodes in the canvas's own shape, where a node's settings are one JSON column and a delay inside them is JSON text."""
	wired = []
	for node in nodes:
		config = dict(node.get("config") or {})
		for field in (registry.declaration(node.get("node_type")) or {}).get("config") or []:
			if field["type"] == "Duration" and isinstance(config.get(field["name"]), dict):
				config[field["name"]] = frappe.as_json(config[field["name"]], indent=None)
		wired.append({"node_id": node.get("node_id"), "node_type": node.get("node_type"), "edges": node.get("edges") or [], "config_json": frappe.as_json(config)})
	return wired


def _matches(text, *values):
	haystack = " ".join(str(value or "") for value in values).lower()
	return all(word in haystack for word in words(text))


def _link_queries():
	"""{doctype: the canvas's own search for it} for every record a node's setting or a condition may name, never a table holding contact details but the people picker's."""
	links = [field for node in registry.node_types() for field in node["config"] if field.get("link")]
	links += [{"type": "Link", "link": df.options} for doctype in ("CRM Lead", "CRM Task") for df in frappe.get_meta(doctype).get_link_fields()
	          if not any(column.options in ("Phone", "Email") for column in frappe.get_meta(df.options).fields)]
	subjects, queries = set(registry.subject_options("")), {}
	for field in links:
		if field["link"] not in subjects:
			queries[field["link"]] = queries.get(field["link"]) or registry._pick({**field, "type": "Link"})["query"]
	return queries


def _must_be(predicate):
	"""{field: value} for every `is` rule a trigger's predicate always requires."""
	if not predicate or predicate.get("type") != "all":
		return {}
	return {rule["field"]: rule.get("value") for rule in predicate.get("children") or [] if rule.get("type") == "rule" and rule.get("operator") == "is"}


def _same_start(nodes, name=None):
	"""Live workflows one record change would start together with this one: same record and event, a product line in common, and no `is` rule that tells them apart."""
	trigger = next((node["config"] for node in nodes if node.get("node_type") == "Trigger"), None) or {}
	if not (trigger.get("subject_doctype") and trigger.get("event")):
		return []
	rows = frappe.get_list("CRM Workflow", {"lifecycle_state": ("in", ("Published", "Active")), "trigger_doctype": trigger["subject_doctype"],
	                                        "trigger_event": trigger["event"], "name": ("!=", name or "")}, ["name", "workflow_name", "lifecycle_state"], limit=0)
	mine, found = _must_be(trigger.get("predicate")), []
	for row in rows:
		other = next((_node(node)["config"] for node in api._nodes_of(row.name) if node["node_type"] == "Trigger"), {})
		theirs = _must_be(other.get("predicate"))
		if grain.overlaps(other, *(trigger.get(axis) for axis in grain.AXES)) and all(theirs[field] == value for field, value in mine.items() if field in theirs):
			found.append({"name": row.name, "workflow_name": row.workflow_name, "state": row.lifecycle_state})
	return found


def _plain(value):
	"""A setting as compared: a JSON setting reads the same as text or as an object, and a blank the same as unset."""
	if isinstance(value, str) and value[:1] in ("{", "["):
		try:
			value = frappe.parse_json(value)
		except ValueError:  # not JSON after all, so it is compared as the text it is
			return value
	return None if value in ("", {}, []) else value


def _shown(value):
	"""A setting as an approval card shows it."""
	value = _plain(value)
	if value is None:
		return _("empty")
	return frappe.utils.cstr(value if isinstance(value, str) else frappe.as_json(value, indent=None))[:SHOWN]


def _changes(before, after):
	"""What a save would do to the workflow, one line a step."""
	old, new = ({node["node_id"]: node for node in nodes} for nodes in (before, after))
	lines = [_("Remove {0} ({1})").format(node_id, node["node_type"]) for node_id, node in old.items() if node_id not in new]
	for node_id, node in new.items():
		was = old.get(node_id)
		if not was:
			lines.append(_("Add {0} ({1})").format(node_id, node["node_type"]))
			continue
		config, now = was["config"], registry.with_defaults(node["node_type"], node.get("config"))
		parts = [f"{key}: {_shown(config.get(key))} → {_shown(now.get(key))}" for key in sorted({*config, *now}) if _plain(config.get(key)) != _plain(now.get(key))]
		parts += [_("type")] if was["node_type"] != node["node_type"] else []
		parts += [_("connections")] if was["edges"] != (node.get("edges") or []) else []
		if parts:
			lines.append(_("Change {0} ({1}): {2}").format(node_id, node["node_type"], "; ".join(parts)))
	return lines


@tool
def list_workflow_nodes(*, ctx: ToolContext) -> dict:
	"""Every node type a workflow can be built from, one line each. Call this first."""
	return palette.list_node_types({})


@tool
def get_workflow_node(node_type: str, *, ctx: ToolContext) -> dict:
	"""One node type's settings, its outputs, and `example_config`: real settings from an existing workflow, for their shape only. Call it for every node type you use."""
	node = palette.get_node_type({"node_type": node_type})
	example = frappe.get_list("CRM Workflow Node", {"node_type": node["type"], "config_json": ("not in", ("", "{}"))}, ["node_type", "config_json"], limit=1)
	return {**node, "example_config": registry.config_of(example[0]) if example else {}}


@tool
def find_workflows(text: str = "", *, ctx: ToolContext) -> list:
	"""Existing workflows whose name contains `text`, to learn from. Read one with read_workflow."""
	return frappe.get_list("CRM Workflow", {"workflow_name": ("like", f"%{text}%")},
	                       ["name", "workflow_name", "lifecycle_state", "trigger_doctype", "trigger_event"], limit=LIMIT)


@tool
def read_workflow(name: str, *, ctx: ToolContext) -> dict:
	"""One existing workflow's nodes, settings and connections, the `problems` that block a publish, `same_start`: live workflows the same change would start too, and `being_edited_by`: a person working on it now."""
	found = api.get_workflow(name)
	nodes = [_node(row) for row in found["nodes"]]
	return {"name": name, "state": found["lifecycle_state"], "modified": str(found["modified"]), "nodes": nodes, "being_edited_by": found["editor"],
	        "problems": registry.blocking(frappe.get_doc("CRM Workflow", name).publish_problems()), "same_start": _same_start(nodes, name)}


@tool
def find_workflow_fields(nodes: list[dict], node_id: str, text: str, *, ctx: ToolContext) -> dict:
	"""The fields one node may test or read (`readable`, use `ref`) and write (`settable`, use `key`), whose label or name has every word of `text`.
	Pass the nodes designed so far, the Trigger included; the answer depends on the Trigger's subject and on the nodes before `node_id`.
	`operators` are the only ones a condition on that field accepts."""
	found = context.node_context(_wire(nodes), node_id)
	readable = [f for f in found["variables"] if _matches(text, f["ref"], f["label"])][:LIMIT]
	return {
		"readable": [{**{key: f[key] for key in ("ref", "label", "type")}, "options": (f.get("options") or [])[:60],
		              "operators": found["operators_by_type"].get(f["type"], [])} for f in readable],
		"settable": [{key: f.get(key) for key in ("key", "label", "type", "options", "doctype")}
		             for f in found["settable"] if _matches(text, f["key"], f["label"])][:LIMIT],
		"waitable_nodes": found["emitters"],
	}


@tool
def find_setup_records(doctype: str, text: str = "", vertical: str = "", group: str = "", program: str = "", *, ctx: ToolContext) -> list:
	"""The names a Link setting accepts, such as a CRM Task Type, CRM Lead Status, User, CRM Program, Email Template or WhatsApp Templates. Use a returned `name` exactly.
	Pass the vertical, group and program of the workflow's Trigger, so only what that line can use comes back."""
	queries = _link_queries()
	if doctype not in queries:
		frappe.throw(_("No node links to {0}. Pick one of: {1}.").format(doctype, ", ".join(sorted(queries))))
	scope = dict(zip(grain.AXES, (vertical, group, program), strict=True)) if queries[doctype] else None
	return [{"name": row["value"], "title": row.get("label") or row.get("description")} for row in search_link(doctype, text, queries[doctype], scope, LIMIT)]


@tool
def check_workflow_outputs(nodes: list[dict], *, ctx: ToolContext) -> dict:
	"""The outputs each node really has in this graph. Every edge's `from_output` must be one of them, and every output needs an edge."""
	return registry.graph_outputs(_wire(nodes))


def _existing(workflow_name):
	"""The workflow this name belongs to, by its id or its current name."""
	return frappe.db.exists("CRM Workflow", workflow_name) or frappe.db.exists("CRM Workflow", {"workflow_name": workflow_name})


def _draft_card(args):
	"""What the person approves: the workflow as it is really named and stands, and every step the save would change."""
	nodes, existing = args.get("nodes") or [], _existing(args.get("workflow_name"))
	found = api.get_workflow(existing) if existing else None
	lines = [_("Create the workflow '{0}' as a Draft. It runs only after someone publishes and activates it.").format(args.get("workflow_name"))]
	if found:
		lines = [_("Change the {0} workflow '{1}'.").format(found["lifecycle_state"], found["workflow_name"])]
		if found["lifecycle_state"] != lifecycle.DRAFT:
			lines.append(_("Only a Draft can change, so this will be refused."))
		if found["editor"]:
			lines.append(_("{0} is editing it now, and their own save will be refused after this one.").format(frappe.utils.get_fullname(found["editor"])))
	changes = _changes([_node(row) for row in found["nodes"]] if found else [], nodes) or [_("Nothing changes.")]
	changes += [_("Warning: {0} ({1}) starts on the same change, so both would run.").format(row["workflow_name"], row["state"]) for row in _same_start(nodes, existing)]
	return "\n".join(lines) + "\n\n" + "\n".join(f"- {line}" for line in changes)


@person_approves(_draft_card)
def save_workflow_draft(workflow_name: str, nodes: list[dict], modified: str | None = None, *, ctx: ToolContext) -> dict:
	"""Create a Draft workflow, or change an existing Draft of that name, and return `problems`, what still blocks a publish, and `same_start`, live workflows the same change would start too.
	Each node is {node_id, node_type, config: {setting: value}, edges: [{from_output, to_node}]}. The nodes replace the whole workflow, so to change an existing one send every node read_workflow returned, with only the asked changes, and its `modified`."""
	return write_draft(workflow_name, nodes, modified)


def write_draft(workflow_name, nodes, modified=None):
	"""The save itself: a new Draft, or a Draft changed only over the copy that was read."""
	name = _existing(workflow_name)
	if name and not modified and api.get_workflow(name)["nodes"]:
		frappe.throw(_("{0} already has steps. Read it with read_workflow, then save with its modified value.").format(workflow_name))
	if not name:
		name = api.create_workflow(workflow_name)["name"]
	saved = api.save_draft(name, _wire(nodes), modified=modified)
	return {"name": name, "state": saved["lifecycle_state"], "modified": str(saved["modified"]), "problems": saved["problems"],
	        "same_start": _same_start(nodes, name), "open": f"/crm/workflows/{frappe.utils.quote(name)}"}
