# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""Chromium started by a background job is closed when that job ends."""
from frappe.utils.pdf_generator.chrome_pdf_generator import ChromePDFGenerator


def close_after_job(**_kwargs):
	"""Every screenshot path in frappe, insights and wiki leaves its browser open; `after_job` runs on success and on failure."""
	if ChromePDFGenerator._instance:
		ChromePDFGenerator._instance._close_browser()
