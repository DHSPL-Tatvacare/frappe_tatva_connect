# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""An Insights dashboard's preview, stored with its bytes like every other file and served from wherever they rest. The rest of `Insights Dashboard v3` is upstream's."""
import frappe
from insights.insights.doctype.insights_dashboard_v3.insights_dashboard_v3 import (
	InsightsDashboardv3,
	generate_preview_key,
	get_app_url,
	get_page_preview,
	preview_refusal,
)
from insights.permissions import same_rows_for_every_reader
from insights.resolver import DASHBOARD, not_found, resolve_for_read

from tatva_connect.storage.insights_preview import write_preview


class TatvaInsightsDashboardv3(InsightsDashboardv3):
	def generate_dashboard_preview(self):
		# Upstream reserves an EMPTY File with ignore_validate and fills it later, so after_insert has no bytes to offload and the preview never leaves local disk.
		if preview_refusal(self):
			return None
		with generate_preview_key(self.name, self.owner) as key:
			preview = get_page_preview(
				frappe.utils.get_url(get_app_url(f"/shared/dashboard/{self.name}"), allow_header_override=False),
				headers={"X-Insights-Preview-Key": key},
			)
		# No cache-buster: `BlobStore.new_key` mints a fresh hash per upload, so the URL already differs every run.
		self.db_set("preview_image", write_preview(preview, self.name))
		return self.preview_image


@frappe.whitelist(methods=["GET"])
def get_dashboard_preview(dashboard: str):
	"""Upstream's endpoint and gates; it cuts the stored URL at its `?`, which an offloaded file's URL carries, so the whole URL is tried too."""
	name = resolve_for_read(DASHBOARD, dashboard)
	url = frappe.db.get_value(DASHBOARD, name, "preview_image")
	# A file on local disk is stored without the `?` part, an offloaded one with it.
	file = url and frappe.db.exists("File", {"file_url": ["in", [url, url.partition("?")[0]]], "is_private": 1})
	if not file or name not in same_rows_for_every_reader([name]):
		not_found()
	doc = frappe.get_doc("File", file)
	frappe.response.update(type="download", display_content_as="inline", filename=doc.file_name, filecontent=doc.get_content())
