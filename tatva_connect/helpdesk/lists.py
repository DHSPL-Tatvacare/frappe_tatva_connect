"""Helpdesk's lists read a grain-keyed master by its label, and show and filter a derived field (`list_engine.derived`) as the CRM's do."""
import frappe

from tatva_connect.api.list_link_titles import titles_for
from tatva_connect.list_engine import derived
from tatva_connect.list_engine.engine import as_filters, conditions, read_label


@frappe.whitelist()
def get_list_data(**kwargs):
	"""Stock `helpdesk.api.doc.get_list_data`, plus `_link_titles` ({target}::{value} -> title) for its Link cells and titled group headers."""
	from helpdesk.api.doc import get_list_data as stock

	doctype = kwargs.get("doctype")
	for key in ("filters", "default_filters"):  # native merges a saved view's default_filters into filters, so both are read
		if doctype and kwargs.get(key):
			kwargs[key] = _labels_to_keys(doctype, kwargs[key])
	fields = derived.for_doctype(doctype) if doctype else ()
	asked = _without_derived(doctype, fields, kwargs) if fields else []
	result = frappe.call(stock, **kwargs)  # frappe passes stock only the arguments it declares, as it does when stock is called directly
	if not doctype:
		return result
	if fields:
		_with_derived(fields, asked, result)
	links = {df.fieldname: df.options for df in frappe.get_meta(doctype).fields if df.fieldtype == "Link"}
	group = result.get("group_by_field") or {}
	wanted = {}
	for row in result.get("data") or []:
		for fieldname, target in links.items():
			if row.get(fieldname):
				wanted.setdefault(target, set()).add(row[fieldname])
	group_target = links.get(group.get("name")) if isinstance(group, dict) else None
	for option in (group.get("options") or []) if group_target else []:
		if isinstance(option, dict) and option.get("value"):
			wanted.setdefault(group_target, set()).add(option["value"])
	titles = {f"{target}::{value}": title for target, values in wanted.items() for value, title in titles_for(target, values).items()}
	for option in (group.get("options") or []) if group_target else []:
		if isinstance(option, dict) and option.get("value"):
			option["label"] = titles.get(f"{group_target}::{option['value']}") or option.get("label")
	result["_link_titles"] = titles
	return result


@frappe.whitelist()
def get_filterable_fields(**kwargs):
	"""Stock `helpdesk.api.doc.get_filterable_fields`, each Link told its filter query as the CRM's are (`task_lenses.link_queries`); the field stays a Link, so a condition builder still saves keys."""
	from helpdesk.api.doc import get_filterable_fields as stock

	from tatva_connect.api.task_lenses import link_queries

	offered = [f.descriptor() for f in derived.for_doctype(kwargs.get("doctype")) if derived.FILTER in f.surfaces]
	return link_queries(frappe.call(stock, **kwargs)) + offered


def quick_filters(doctype):
	"""The derived fields of helpdesk's quick filter bar, in its own shape."""
	return [
		{"label": frappe._(f.label), "name": f.fieldname, "type": f.fieldtype, "options": [{"label": "", "value": ""}, *({"label": frappe._(v), "value": v} for v in f.options)]}
		for f in derived.for_doctype(doctype) if derived.QUICK_FILTER in f.surfaces
	]


def _without_derived(doctype, fields, kwargs):
	"""Take every derived name out of the request, as SQL has no such column: a filter becomes its buckets' own conditions, a column the real ones it reads. Returns the columns asked for."""
	from helpdesk.api.doc import handle_assigned_on_filter

	names = {f.fieldname: f for f in fields}
	asked = frappe.parse_json(kwargs.get("columns") or "[]") or []
	if asked:
		kwargs["columns"] = [c for c in asked if c.get("key") not in names]
	rows = frappe.parse_json(kwargs.get("rows") or "[]") or []
	if asked or rows:
		kwargs["rows"] = list(dict.fromkeys([*(r for r in rows if r not in names), *(name for f in fields for name in f.depends_on)]))

	given = frappe.parse_json(kwargs.get("filters") or "[]") or []
	if isinstance(given, dict):
		given = [[k, *v] if isinstance(v, list | tuple) else [k, "=", v] for k, v in given.items()]
	if not any(row[-3] in names for row in given):
		return asked
	handle_assigned_on_filter(given, doctype)  # helpdesk's own step, run first: it reads a flat list, and buckets may nest
	terms = []
	for row in given:
		*_table, name, operator, value = row
		terms += conditions(doctype, names[name], [operator, value]) if name in names else [[doctype, name, operator, value]]
	kwargs["filters"] = as_filters(terms)
	return asked


def _with_derived(fields, asked, result):
	"""Each row's derived value, and its column: where the reader keeps it, else after the column it orders by."""
	snap = derived.snapshot()
	columns = result.get("columns") or []
	keys = [c.get("key") for c in asked]
	for field in fields:
		if field.fieldname not in keys and (asked or not field.default_column):
			continue
		derived.project(field, result.get("data") or [], snap)
		column = {**field.column(), "themes": field.themes}
		if field.fieldname in keys:
			at = keys.index(field.fieldname)
			column["width"] = asked[at].get("width") or column["width"]
		else:
			at = next((i + 1 for i, c in enumerate(columns) if c.get("key") == field.order_by), len(columns))
		columns.insert(at, column)
	result["columns"] = columns


def _labels_to_keys(doctype, filters):
	"""A filter picked by a label runs on every key carrying it, read by the CRM list's own `read_label`; any other filter is left as it came."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
	if isinstance(filters, dict):
		return {field: read_label(doctype, field, cond) for field, cond in filters.items()}
	out = []
	for row in filters or []:
		if isinstance(row, list | tuple) and len(row) in (3, 4):
			*head, operator, value = row
			row = [*head, *read_label(doctype, row[-3], [operator, value])]
		out.append(row)
	return out
