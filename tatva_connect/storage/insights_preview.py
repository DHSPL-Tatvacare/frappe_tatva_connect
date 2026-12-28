# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt

"""Insights' dashboard preview, written through the one file path every other app uses: bytes at insert. The dashboard class that calls this is `access.insights_dashboard`."""

import frappe
from insights.insights.doctype.insights_dashboard_v3.insights_dashboard_v3 import (
	PREVIEW_FILE_SUFFIX,
	delete_preview_file,
)


def write_preview(content: bytes, dashboard: str) -> str:
	"""One File, bytes and all, in a single insert. Attached to nothing and owned by Administrator, as upstream keeps it: a dashboard's reader may download its attachments, and this shows its owner's rows."""
	delete_preview_file(dashboard)  # upstream's own, which its after_delete calls too, so the file goes with its dashboard
	file = frappe.get_doc({"doctype": "File", "file_name": f"{dashboard}{PREVIEW_FILE_SUFFIX}", "content": content, "is_private": 1})
	# authz-ok: tier-a — background worker (enqueue_doc from before_save); the save already gated the dashboard
	file.insert(ignore_permissions=True)
	file.db_set("owner", "Administrator", update_modified=False)
	return file.file_url
