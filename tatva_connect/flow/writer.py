# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""What an agent may write, and the one path each kind of record takes.

A kind is tried by writing it and rolling it back, and kept through the engine that already owns it: Smart Setup, the
workflow canvas or Insights. Nothing here is an engine. A record no kind takes is refused, so a lead, a ticket, a
person or a role is never written from a chat.
"""
from collections import Counter
from collections.abc import Callable
from typing import NamedTuple

import frappe
from frappe import _
from frappe.model.naming import set_new_name

from tatva_connect.access import ledger
from tatva_connect.smart_setup import api, bundle, grain_copy, parts, recipes
from tatva_connect.smart_setup import flow_tools as setup_tools
from tatva_connect.taxonomy import grain
from tatva_connect.workflow_engine import registry
from tatva_connect.workflows import flow_tools as workflow_tools

WORKFLOW, WORKBOOK = "CRM Workflow", "Insights Workbook"
SHOWN = 60  # rows of one list a result carries


class Kind(NamedTuple):
	doctypes: Callable  # () -> the doctypes it takes
	prepare: Callable  # (records, axes) -> what the other three are handed
	card: Callable  # prepared -> the lines a person approves
	test: Callable  # prepared -> {"ok": ...}, with nothing left behind
	keep: Callable  # (prepared, ctx) -> where it went


def kind_of(records):
	"""The one kind that takes every record, or a refusal naming what cannot be written."""
	asked = {record.get("doctype") for record in records}
	found = next((kind for kind in KINDS if asked and asked <= set(kind.doctypes())), None)
	if not found:
		allowed = [sorted(kind.doctypes()) for kind in KINDS]
		stray = sorted(map(str, asked - {doctype for doctypes in allowed for doctype in doctypes}))
		frappe.throw(_("An agent cannot write {0}.").format(", ".join(stray)) if stray
		             else _("Send records of one group at a time: {0}.").format(" | ".join(", ".join(doctypes) for doctypes in allowed)))
	return found


def axes_of(grain_name):
	"""(vertical, group, program) of a grain named Vertical::Group::Program, each as its master spells it; None when none is named."""
	if not grain_name:
		return None
	values = [value.strip() for value in grain_name.split("::")]
	if len(values) != len(grain.AXES):
		frappe.throw(_("Name the grain as Vertical::Group::Program."))
	return dict(zip(grain.AXES, map(grain.canon, grain.AXES, values), strict=True))


# -- setup records: Smart Setup's own engine writes them -----------------------

def crm_doctypes():
	"""What a grain is set up from: the parts a bundle carries, and the source a contract stamps."""
	return [part.doctype for part in parts.PARTS if part.carried and part.doctype != "CRM Grain"] + ["CRM Lead Source"]


def helpdesk_doctypes():
	"""The helpdesk setup a manager curates, as the permission ledger declares it."""
	return [doctype for doctype in ledger.OPEN if ledger.bucket_for(doctype) in ("HD_CONFIG", "HD_PORTAL_CONFIG")]


def _crm(records, axes):
	if not axes:
		frappe.throw(_("Name the grain these records are for, as Vertical::Group::Program."))
	masters = [_master(axis, value) for axis, value in axes.items() if value]
	return _bundle([*masters, _named({"doctype": "CRM Grain", **axes}), *(_placed(record, axes) for record in records)])


def _helpdesk(records, axes):
	return _bundle([_placed(record, axes) for record in records])


def _bundle(records):
	"""The records as a bundle that picks none of them, so writing it only creates: what this site has is kept as it is."""
	api.require_enabled()
	twice = [name for (_doctype, name), count in Counter(map(bundle._key, records)).items() if count > 1]
	if twice:
		frappe.throw(_("These are in the list twice: {0}.").format(", ".join(twice)))
	by_key = {bundle._key(record): record for record in records}
	return {"recipe": recipes.WHOLE_GRAIN, "roots": [], "records": [by_key[key] for key in bundle._order(by_key)]}


def _master(axis, value):
	"""One axis's master row, by the field Frappe names it from."""
	doctype = grain.master(axis)
	return {"doctype": doctype, "name": value, frappe.get_meta(doctype).autoname.removeprefix("field:"): value}


def _placed(record, axes):
	"""One record, checked, on the grain if one is named, under the name Frappe gives it."""
	if record["doctype"] == WORKFLOW:
		return _workflow(record, axes)
	_refuse_unknown_fields(record)
	if people := sorted(name for linked, name in bundle.document_links(record) if linked == "User"):
		frappe.throw(_("Name no person here. Leave out {0}; a person adds them on the record.").format(", ".join(people)))
	if record.get("default_sla"):  # Helpdesk takes the default off the SLA that has it now
		frappe.throw(_("Leave out default_sla. A person makes an SLA the default, on the record."))
	part = parts.BY_DOCTYPE.get(record["doctype"])
	columns = zip(grain.own_columns(record["doctype"]), axes.values(), strict=True) if axes else ()
	return _named({**record, **((part and part.gather) or {}), **{column: value or None for column, value in columns if column}})


def _workflow(record, axes):
	"""A new workflow as Smart Setup holds one, its Trigger on the grain."""
	name = record.get("workflow_name") or frappe.throw(_("A workflow needs a workflow_name."))
	return {"doctype": WORKFLOW, "name": name, "workflow_name": name, "canvas_json": None, "entry_node": None, "nodes": workflow_tools._wire(_on_grain(record, axes))}


def _on_grain(record, axes):
	"""A workflow's nodes, its Trigger on the grain when one is named."""
	return [{**node, "config": {**(node.get("config") or {}), **(axes or {})}} if node.get("node_type") == "Trigger" else node for node in record.get("nodes") or []]


def _refuse_unknown_fields(record):
	"""Frappe drops a field a doctype does not have without a word, so a misspelt one is refused by name."""
	for meta, row in bundle.with_rows(record):
		if unknown := sorted(set(row) - {df.fieldname for df in meta.fields} - {"doctype", "name"}):
			frappe.throw(_("{0} has no field {1}.").format(meta.name, ", ".join(unknown)))


def _named(record):
	doc = frappe.get_doc(dict(record))
	set_new_name(doc)
	return {**record, "name": doc.name}


def _records_card(found):
	"""Every new record by name, and those this site already has."""
	new, kept = {}, []
	for record in found["records"]:
		if frappe.db.exists(*bundle._key(record)):
			kept.append(record["name"])
		else:
			new.setdefault(parts.label(record["doctype"]), []).append(record["name"])
	return [*([f"- {part} ({len(names)}): {', '.join(names)}" for part, names in new.items()] or [_("Nothing is new.")]), "",
	        _("Already here and left as they are: {0}").format(", ".join(kept) or _("none"))]


def _crm_card(found):
	return [_("Write a Smart Setup import and check it. Nothing goes live until someone presses Apply on it."), "", *_records_card(found)]


def _helpdesk_card(found):
	return [_("Create these Helpdesk records. They are live at once, for every team that uses them."), "", *_records_card(found), "",
	        *(line for record in found["records"] if not frappe.db.exists(*bundle._key(record)) for line in (f"- {record['name']}", *_filled(record)))]


def _filled(record):
	"""Every setting a record carries, in full, a line each and a line for each row of a table: it goes live as it reads here."""
	for key, value in record.items():
		if key not in ("doctype", "name") and value not in (None, "", []):
			yield from (f"  - {key}: {row if isinstance(row, str) else frappe.as_json(row, indent=None)}" for row in (value if isinstance(value, list) else [value]))


def _test_records(found):
	"""Smart Setup's own check, with what still blocks each new workflow read just before the check rolls back."""
	problems = {}

	def look(done, total):
		if done == total:
			for record in found["records"]:
				if record["doctype"] == WORKFLOW and frappe.db.exists(WORKFLOW, record["name"]):
					problems[record["name"]] = registry.blocking(frappe.get_doc(WORKFLOW, record["name"]).publish_problems())

	return _told(bundle.check(found, progress=look), problems={name: rows for name, rows in problems.items() if rows})


def _told(results, **more):
	"""What a check or an apply did, counted by part, with every refusal and its reason."""
	refused = [{"record": f"{row['ref_doctype']} {row['record']}", "reason": row["message"]} for row in results if row["action"] == bundle.REFUSED]
	counts = Counter((parts.label(row["ref_doctype"]), row["action"], row["arrives_as"] or "") for row in results if row["action"] != bundle.REFUSED)
	return {"ok": not refused, "refused": refused[:SHOWN], **more,
	        "by_part": [{"part": part, "action": action, "arrives_as": arrives, "records": count} for (part, action, arrives), count in counts.items()]}


def _keep_crm(found, ctx):
	"""A Smart Setup import holding the records as its file, saved as an upload is, its check started."""
	setup = frappe.get_doc({"doctype": api.DOCTYPE, "direction": "Import"}).insert()
	setup.bundle_file = api._attach(setup, "bundle_file", "draft", bundle._envelope(found["recipe"], [], records=found["records"]))
	setup.save()
	api.start(setup.name, "check")
	return {"read_next": {"table": api.DOCTYPE, "name": setup.name}}


def _keep_helpdesk(found, ctx):
	return _told(bundle.apply(found))


# -- a copy of a grain: Smart Setup's own Copy ---------------------------------

def _copy(records, axes):
	if len(records) != 1:
		frappe.throw(_("Copy one grain at a time."))
	pair = {key: records[0].get(key) or frappe.throw(_("A copy needs {0}.").format(key)) for key in ("source_grain", "target_grain")}
	for name in pair.values():
		setup_tools._axes(name)
	setup = frappe.get_doc({"doctype": api.DOCTYPE, "direction": "Copy", **pair})
	setup.validate()  # the form's own checks, and the suffix the real copy will use
	return {**pair, "name_suffix": setup.name_suffix}


def _test_copy(pair):
	return _told(bundle.check(bundle.read(grain_copy.build(pair["source_grain"], pair["target_grain"], pair["name_suffix"]))))


def _keep_copy(pair, ctx):
	return {"read_next": {"table": api.DOCTYPE, "name": setup_tools.test_grain_copy.func(pair["source_grain"], pair["target_grain"], ctx=ctx)["setup"]}}


# -- workflows alone: the canvas's own draft -----------------------------------

def _drafts(records, axes):
	return [{"workflow_name": record.get("workflow_name") or record.get("name"), "nodes": _on_grain(record, axes), "modified": record.get("modified")} for record in records]


def _test_drafts(drafts):
	"""Each save made for real and undone, with the outputs each node has."""
	try:
		saved = [{**workflow_tools.write_draft(**draft), "outputs": registry.graph_outputs(workflow_tools._wire(draft["nodes"]))} for draft in drafts]
	finally:
		frappe.db.rollback()
	return {"ok": not any(row["problems"] for row in saved),
	        "workflows": [{key: row[key] for key in ("name", "problems", "same_start", "outputs")} for row in saved]}


def _keep_drafts(drafts, ctx):
	return {"workflows": [workflow_tools.write_draft(**draft) for draft in drafts]}


# -- a dashboard: Insights' own import and check -------------------------------

def _workbook(records, axes):
	"""One workbook file. It is always a new, private one: Insights gives an imported member a new name."""
	from insights.permissions import trusted_code_of

	if len(records) != 1:
		frappe.throw(_("Send one workbook at a time."))
	members = [member for table in ("queries", "charts") for member in (records[0].get(table) or {}).values()]
	if any(trusted_code_of(member.get(field) or []) for member in members for field in ("operations", "config")):  # each on its own, as Insights checks it: either may arrive as text
		frappe.throw(_("A chat cannot write a script or SQL that skips permissions. Build the query from steps."))
	file = {"doctype": WORKBOOK, "title": records[0].get("title") or frappe.throw(_("The workbook needs a title."))}
	for table, private in (("queries", {}), ("charts", {"run_as_owner": 0}), ("dashboards", {"visibility": "Private"})):
		file[table] = {name: {**member, **private} for name, member in (records[0].get(table) or {}).items()}
	return file


def _workbook_card(file):
	return [_("Create the workbook '{0}' in Insights. Only you see it until you share it.").format(file["title"]), "",
	        *(f"- {_(table.title())}: {', '.join(member.get('title') or name for name, member in file[table].items()) or _('none')}" for table in ("queries", "charts", "dashboards"))]


def _test_workbook(file):
	"""Imported, run as a reader runs it, and undone: Insights answers with faults and row counts, never rows."""
	from insights.api.ai.verify import verify_workbook

	try:
		return verify_workbook(_import(file))
	finally:
		frappe.db.rollback()


def _keep_workbook(file, ctx):
	name = _import(file)
	return {"workbook": name, "open": f"/insights/workbook/{name}"}


def _import(file):
	from insights.insights.doctype.insights_workbook.insights_workbook import import_workbook

	return import_workbook(file)["workbook"]


KINDS = (  # the first that takes every record wins, so a workflow alone is a draft and one among stages and forms joins their import
	Kind(lambda: [WORKFLOW], _drafts, lambda drafts: [workflow_tools._draft_card(draft) for draft in drafts], _test_drafts, _keep_drafts),
	Kind(crm_doctypes, _crm, _crm_card, _test_records, _keep_crm),
	Kind(helpdesk_doctypes, _helpdesk, _helpdesk_card, _test_records, _keep_helpdesk),
	Kind(lambda: [api.DOCTYPE], _copy, lambda pair: [setup_tools._copy_card(pair)], _test_copy, _keep_copy),
	Kind(lambda: [WORKBOOK], _workbook, _workbook_card, _test_workbook, _keep_workbook),
)
