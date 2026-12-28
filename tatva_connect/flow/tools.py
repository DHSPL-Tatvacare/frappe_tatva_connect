# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The six tools every TatvaCare agent shares, for Frappe Flow: look up the handbook, find, read, check, try and save.

Only Flow imports this module, through the `flow_tools` hook. Reading is the docs server's own, so it stops at the tables
an operator lists; writing goes through `writer`, which takes setup records and nothing else.
"""
import frappe
from frappe import _
from frappe.flow import ToolContext, tool

from tatva_connect.flow import writer
from tatva_connect.flow.approval import person_approves
from tatva_connect.mcp import docs
from tatva_connect.mcp import records as tables
from tatva_connect.smart_setup import api
from tatva_connect.smart_setup import flow_tools as setup_tools
from tatva_connect.taxonomy import grain as grains
from tatva_connect.workflows import flow_tools as workflow_tools

NODE = "CRM Workflow Node"  # asked for by node type, such as "Wait": the palette, not the saved rows


@tool
def handbook(query: str = "", route: str = "", page: int = 1, *, ctx: ToolContext) -> dict:
	"""The staff handbook: pass a few words as `query` to search it, or a `route` it returned to read that page. `pages` says how many parts a page has."""
	return docs.get_doc({"route": route, "page": page}) if route else docs.search_docs({"query": query})


@tool
def find_setup(table: str = "", text: str = "", filters: dict | None = None, page: int = 1, *, ctx: ToolContext) -> dict | list:
	"""Setup records of one table (a DocType) that match `text` and `filters`, such as {"program": "Doctors"}. With no table, the tables you may read.
	"CRM Workflow Node" lists the node types a workflow is built from. "Insights Table v3" with a `text` finds the tables that have such a column."""
	if not table:
		return tables.list_tables({})
	if table == NODE:
		return workflow_tools.list_workflow_nodes.func(ctx=ctx)
	if table == "Insights Table v3" and text:
		from insights.api.ai.search import search_columns

		return search_columns(text)
	if table not in tables.readable() and table in workflow_tools._link_queries():
		return workflow_tools.find_setup_records.func(table, text, **{axis: (filters or {}).get(axis) or "" for axis in grains.AXES}, ctx=ctx)
	return tables.search_records({"doctype": table, "query": text, "filters": filters, "page": page})


@tool
def read_setup(table: str, name: str = "", *, ctx: ToolContext) -> dict:
	"""One record in full, in the shape try_setup and save_setup take, but for its `urls` and `link_urls`: leave those out. Read a similar one before you write a new one.
	"CRM Workflow Node" with a node type, such as "Wait", gives its settings, outputs and an example. "Tatva Smart Setup" gives how an import or copy stands."""
	if table in READERS:
		return READERS[table](name, ctx)
	return tables.get_record({"doctype": table, "name": name})


def _read_workbook(name, ctx):
	tables._open(writer.WORKBOOK)
	workbook = frappe.get_doc(writer.WORKBOOK, name)
	workbook.check_permission("read")
	return workbook.export()


READERS = {
	NODE: lambda name, ctx: workflow_tools.get_workflow_node.func(name, ctx=ctx),
	writer.WORKFLOW: lambda name, ctx: workflow_tools.read_workflow.func(name, ctx=ctx),
	api.DOCTYPE: lambda name, ctx: setup_tools.read_grain_copy.func(name, ctx=ctx),
	writer.WORKBOOK: _read_workbook,
}


@tool
def check_setup(table: str, name: str, *, ctx: ToolContext) -> dict:
	"""Whether one thing is right as it stands. A "CRM Grain": every CRM part it has and still needs in go-live order, and its Helpdesk setup. A "CRM Workflow": what blocks a publish. An "Insights Workbook": every query and chart that fails."""
	if table == "CRM Grain":
		return {"crm": setup_tools.check_grain.func(name, ctx=ctx), "helpdesk": _helpdesk_of(name)}
	if table == writer.WORKFLOW:
		found = workflow_tools.read_workflow.func(name, ctx=ctx)
		return {key: found[key] for key in ("state", "problems", "same_start", "being_edited_by")}
	if table == writer.WORKBOOK:
		from insights.api.ai.verify import verify_workbook

		return verify_workbook(name)
	frappe.throw(_("Check a CRM Grain, a CRM Workflow or an Insights Workbook."))


def _helpdesk_of(grain_name):
	"""{table: how many records cover this grain} for each helpdesk table set up by grain."""
	axes = setup_tools._axes(grain_name)
	return {doctype: len(grains.rows_covering(doctype, axes, every=True)) for doctype in writer.helpdesk_doctypes()
	        if any(grains.columns(doctype, every=True)) and frappe.has_permission(doctype, "read")}


@tool
def try_setup(records: list[dict], grain: str = "", *, ctx: ToolContext) -> dict:
	"""Write any number of setup records together, see what is refused and why, and undo it all. It needs no approval: fix and try again until `ok` is true, then call save_setup with the same arguments.
	Each record is {"doctype": ..., field: value, table_field: [{...}]}. See `describe` for the fields. Name no person. `grain` is Vertical::Group::Program and is set on every record.
	CRM setup: a whole grain in one call, new workflows included. The grain need not exist.
	Workflow: {"doctype": "CRM Workflow", "workflow_name", "nodes": [{node_id, node_type, config: {setting: value}, edges: [{from_output, to_node}]}]}. To change a Draft, send every node read_setup returned with your changes, and its `modified`.
	Copy a grain: {"doctype": "Tatva Smart Setup", "source_grain", "target_grain"}.
	Dashboard: an "Insights Workbook" in the shape read_setup returns. It is always saved as a new one."""
	kind = writer.kind_of(records)
	return kind.test(kind.prepare(records, writer.axes_of(grain)))


def _card(args):
	"""What the person approves, built without a try: Flow waits only so long for a card."""
	kind = writer.kind_of(args.get("records") or [])
	return "\n".join(kind.card(kind.prepare(args["records"], writer.axes_of(args.get("grain")))))


@person_approves(_card)
def save_setup(records: list[dict], grain: str = "", *, ctx: ToolContext) -> dict:
	"""Keep what try_setup passed, with the same arguments, after a person approves. It never changes a record this site has, but a workflow Draft.
	CRM setup and copies become a Smart Setup that a person applies: read it with `read_next`. A workflow is saved as a Draft. Helpdesk records are live at once. A dashboard is private to the person."""
	kind = writer.kind_of(records)
	return kind.keep(kind.prepare(records, writer.axes_of(grain)), ctx)
