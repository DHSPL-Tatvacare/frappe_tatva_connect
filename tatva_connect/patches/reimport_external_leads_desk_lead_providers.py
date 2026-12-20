# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""External Leads gains Lead Providers: a card and a sidebar group with the providers and their deliveries.
Forced, because a bumped `modified` alone ships nothing on a desk that was ever opened (import_file.py:141).
No schema_setup twin: no doctype, no field, no index."""
from tatva_connect.patches import _desk


def execute():
	_desk.reimport_all([
		("external_leads", "sidebar", "external_leads", "external_leads.json"),
		("external_leads", "workspace", "external_leads", "external_leads.json"),
	])
