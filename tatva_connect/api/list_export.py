# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Export ships the rows the SCREEN showed — the one listing surface that is not served by the engine.

`ViewControls.vue`'s Export builds a direct URL to `frappe.desk.reportview.export_query`, which is outside
this app entirely: `reportview.validate_fields` throws on a fieldname `frappe.get_meta` does not carry, and
`DatabaseQuery` refuses the same name in `order_by` — while a derived FILTER is not understood at all, so
the best case was a rep silently receiving rows their list never showed.

The predicate is NOT re-expressed here and must never be re-expressed in the browser: a bucket is declared
once in `list_engine/fields.py`, and a JavaScript copy of it is a second brain that drifts the day the
declaration changes. This endpoint hands the screen's own three arguments through `ListRequest` — the SAME
translation the list ran through — and answers what `export_query` can be given:

    fields          the derived NAME dropped; the column does not exist, so it cannot be exported
    filters         the declared tuples, as `ListRequest.terms` already resolves them
    order_by        the declaration's sort proxy, or dropped when it declares none
    selected_items  the exact ids the screen composed, when the page's ORDER is what chose them

THE THIRD ARGUMENT IS THE ONE THAT WAS WRONG. `reportview` cannot express "order by bucket", so a screen
sorted by a derived field exported the first N of a differently-ordered set — the right COUNT of the wrong
ROWS, with no error. The page is composed here by the same walk the list runs and handed over as
`selected_items`, which `reportview.export_query:437` turns into `name in (…)`. The order is still lost,
which was decided and is documented; the rows are not.

`@me` IS PREPARED HERE, for every doctype. A rep exporting "assigned to me" was sending the literal token
to `reportview`, which has no session-user substitution — so the export silently matched nothing or the
wrong thing. `ListRequest.filters` mirrors native's own preparation, which is the one place that rule is
written, so the export now prepares filters exactly as the list did.

THE LINE is the engine's: when the request names no derived field, the caller's own arguments are handed
back in the caller's own SHAPE — a filters dict, not tuples — so an ordinary column's export is the URL it
was, with the one substitution native would have made.

Plan + the hardline rules: docs/plans/tasks-ui/2026-07-30-derived-fields-list-engine.md
"""

from contextlib import contextmanager

import frappe

from tatva_connect import exports, tabular
from tatva_connect.list_engine import derived
from tatva_connect.list_engine.engine import ListRequest
from tatva_connect.taxonomy import labels


# A cell beginning with any of these is EXECUTED by Excel, LibreOffice and Sheets, not displayed.
def _as_text(value):
	"""The formula guard, which lives on the writer seam (`tabular.safe_cell`) because it is a property of
	the FILE and not of one producer. This path cannot call `tabular.write` — it delegates to frappe's own
	`reportview._export_query` — so it reaches for the rule rather than keeping a second copy of it."""
	return tabular.safe_cell(value)


def _composite_columns(doctype, fields):
	"""Column index -> fieldname, for the exported columns holding a composite key. `_export_query` builds
	every row as `Sr` then one cell per field, which is what the index counts; frappe's own
	`get_field_info` resolves each field, so no expression is parsed here."""
	from frappe.desk.reportview import get_field_info

	return {
		index: info["fieldname"]
		for index, info in enumerate(get_field_info(list(fields or []), doctype), start=1)
		if info.get("fieldtype") == "Link" and labels.is_composite(info.get("options"))
	}


def _column_names(doctype, fields):
	"""Column index -> the name the SCREEN gives that column, for the same indices `_composite_columns`
	counts. `task_lenses._named` is the app's one answer to what a column is called — the four field menus
	and the list header already ask it — so the file reads the way the list above it reads instead of
	`reportview`'s own words (`ID` for the record, ` Assign` for the assignee, unscrubbed for the rest)."""
	from frappe.desk.reportview import get_field_info

	from tatva_connect.api import task_lenses

	named = task_lenses._named(get_field_info(list(fields or []), doctype), doctype)
	return {index: info["label"] for index, info in enumerate(named, start=1) if info.get("label")}


@contextmanager
def _cells_read_as_the_app_does(doctype=None, fields=None):
	"""A cell leaves as the screen shows it, and never as a formula — both rules, one pass, one export.

	A Link at a grain master holds `programme::Archived` and the list renders the label beside it, so an
	export that dumped the column gave a manager a spreadsheet the CRM never showed. `labels.shown` is the
	app's ONE answer to how a value reads and is asked here exactly as notifications and rule previews ask
	it; the header row is named the way the screen names it and every other column passes through untouched.

	NAME A DOCTYPE TO GET THAT, and only the SPA's export does (`as_shown` on its job). Desk's exports keep
	keys, because an operator round-trips them back through Data Import and a label is not a key.

	`title` on a lead or a task is free text a partner or a rep supplies, so `=HYPERLINK("http://…"&A1)` in
	a name runs the moment a manager opens the file. Frappe v16's own writers neutralise it
	(`desk.utils.get_csv_bytes`, `xlsxutils.make_xlsx`); `_as_text` applies the app's rule to every cell
	this wrap rewrites, so a swapped-in label never depends on which writer runs.

	THE WRAP IS THE SEAM, because `_export_query` has no other. It goes from `DatabaseQuery.execute` to
	finished bytes inside one function, and its only early exit hands back the encoded file. Sanitising
	bytes would mean re-parsing a CSV and giving up on xlsx entirely; the alternative is reimplementing the
	export here, which the module docstring forbids for good reason. Both builders are imported INSIDE
	`_export_query`, so rebinding them on their own modules is seen by that call and by nothing else, and
	the original is always restored.
	"""
	from frappe.desk import utils as desk_utils
	from frappe.utils import xlsxutils

	native_csv, native_xlsx = desk_utils.get_csv_bytes, xlsxutils.make_xlsx
	composite = _composite_columns(doctype, fields) if doctype else {}
	names = _column_names(doctype, fields) if doctype else {}
	# One label read per DISTINCT value per column: a hundred thousand rows of six stages cost six reads.
	seen = {}

	def cell(index, value, is_header):
		# No doctype is Desk's export: frappe's own writer guards it, so its file matches its foreground one cell for cell.
		if not doctype:
			return value
		if is_header:
			return _as_text(names.get(index, value))
		if index not in composite:
			return _as_text(value)
		if (index, value) not in seen:
			seen[(index, value)] = labels.shown(doctype, composite[index], value)
		return _as_text(seen[(index, value)])

	# What the file holds, counted where the rows already pass: `_export_query` puts its header at data[0].
	written = {"rows": 0}

	def read(data):
		written["rows"] = max(len(data) - 1, 0)
		return [[cell(i, v, not n) for i, v in enumerate(row)] for n, row in enumerate(data)]

	# *args/**kwargs deliberately: the wrapper touches the ROWS and nothing else, so an upstream signature change cannot silently drop an argument.
	def safe_csv(data, *args, **kwargs):
		return native_csv(read(data), *args, **kwargs)

	def safe_xlsx(data, *args, **kwargs):
		return native_xlsx(read(data), *args, **kwargs)

	desk_utils.get_csv_bytes, xlsxutils.make_xlsx = safe_csv, safe_xlsx
	try:
		yield written
	finally:
		desk_utils.get_csv_bytes, xlsxutils.make_xlsx = native_csv, native_xlsx


@frappe.whitelist()
def export_query():
	"""Frappe's export, bounded by the operator's `max_report_rows`.

	Native sets `limit_page_length = None` and streams the whole result — that ONE assignment is all this
	override changes. Everything else is frappe's own: `get_form_params`, `pop_csv_params` and
	`_export_query` are called, never reimplemented, so a Desk report exports exactly as it always did.
	The background flag is native's and the delivery ours: it queues a `CRM Export Job` (`crm_export_job.py`
	says why not native's email) and, as native does, tells the person where the file will land.

	The cap CAPS. An export over the ceiling returns the ceiling; it is never refused."""
	from frappe.desk import reportview
	from frappe.desk.utils import pop_csv_params

	form_params = reportview.get_form_params()
	# What the reader asked for, never past the operator's ceiling — the same two lines the Smart View
	# export uses. Native sets this to None and streams everything, so "export this page" and "export all"
	# were one file.
	asked_for = frappe.cint(form_params.get("page_length")) or exports.row_cap()
	form_params["limit_page_length"] = min(exports.row_cap(), asked_for)
	form_params["as_list"] = True
	csv_params = pop_csv_params(form_params)
	# Report View sends this for its on-screen table and the query builder refuses it; native pops it here too.
	form_params.pop("with_link_titles", None)
	# Ours, popped before the query sees it: only the SPA sends it, asking for cells as its list shows them.
	as_shown = frappe.cint(form_params.pop("as_shown", 0))
	# POPPED, not read — `get_form_params` leaves it in and it reached the query builder as an unknown keyword, 500ing every Desk export. Native pops it here for the same reason.
	# Native's own flag, our delivery: its background branch EMAILS the file; the tab that asked wants it back.
	if frappe.cint(form_params.pop("export_in_background", 0)):
		queued = exports.queue(
			"List", form_params.get("doctype"),
			"xlsx" if form_params.get("file_format_type") == "Excel" else "csv",
			{"form_params": dict(form_params), "csv_params": dict(csv_params), "as_shown": as_shown},
		)
		# Native's own notice, so Desk's dialog is not left silent; the SPA's `call` never reads a message.
		frappe.msgprint(frappe._("Your export is being prepared and will be attached to {0}.").format(
			frappe.utils.get_link_to_form(exports.DOCTYPE, queued["job"])
		))
		return queued
	# Desk's own export, untouched: frappe's writers already guard formula cells, and Data Import reads keys.
	return reportview._export_query(form_params, csv_params)


def produce_export(job, params, progress):
	"""The native-list producer for `tatva_connect.exports` — see that module for the returned shape.

	FRAPPE'S OWN `_export_query`, CALLED NOT REIMPLEMENTED. It already applies `can_export`, writes the
	`Access Log` row, runs the query and formats the file, and it answers `(title, extension, content)`
	when told not to populate the response. That is exactly a producer, which is why this is so short:
	the whole point of this module is that native's export is never re-expressed here.

	`progress` is not called. This producer is ONE query — there are no pages to report, and a callback
	invented to look busy would be a lie about what the worker is doing.
	"""
	from frappe.desk import reportview

	# The cap and the shape were set by `export_query` before this job was recorded; setting them a second
	# time here would be a second place that decides what an export may carry.
	form_params = frappe._dict(params.get("form_params") or {})
	csv_params = frappe._dict(params.get("csv_params") or {})
	doctype = form_params.get("doctype") if params.get("as_shown") else None
	with _cells_read_as_the_app_does(doctype, form_params.get("fields")) as written:
		title, extension, content = reportview._export_query(form_params, csv_params, populate_response=False)
	rows = written["rows"]
	truncated = exports.truncated(rows, frappe.cint(form_params.get("limit_page_length")), frappe.cint(form_params.get("page_length")))
	return {"stem": title, "ext": extension, "content": content, "rows": rows, "truncated": truncated}


@frappe.whitelist()
def export_args(
	doctype: str,
	fields: str | None = None,
	filters: str | None = None,
	order_by: str = "",
	page_length: int | None = None,
	export_all: int = 0,
):
	"""The arguments `export_query` must be given to return the rows the rep is looking at."""
	asked = frappe.parse_json(fields or "[]") or []
	declared = {f.fieldname for f in derived.for_doctype(doctype)}
	request = ListRequest({"doctype": doctype, "filters": filters, "order_by": order_by})
	args = {
		"fields": [f for f in asked if f not in declared],
		"filters": dict(request.filters),
		"order_by": order_by or "",
	}
	if not request.named:
		return args

	# Flat, derived-free filters; the narrowing travels as ids instead — `ListRequest.names` says why.
	args["filters"] = dict(request.plain)
	args["order_by"] = request.for_native().get("order_by") or ""
	args["selected_items"] = request.names(_wanted(page_length, export_all))
	return args


def _wanted(page_length, export_all):
	"""How many rows the export may carry: the operator's ceiling, and the rep's own page when they asked
	for a page rather than for everything."""
	cap = exports.row_cap()
	if frappe.cint(export_all) or not frappe.cint(page_length):
		return cap
	return min(cap, frappe.cint(page_length))


