# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""HD Setup gains Ticket Task Types: a link in its Classification card and sidebar group.
Forced, because a bumped `modified` alone ships nothing on a desk that was ever opened (import_file.py:141).
No schema_setup twin: no doctype, no field, no index."""
from tatva_connect.patches import _desk


def execute():
	_desk.reimport_all([
		("hd_setup", "sidebar", "hd_setup", "hd_setup.json"),
		("hd_setup", "workspace", "hd_setup", "hd_setup.json"),
	])
