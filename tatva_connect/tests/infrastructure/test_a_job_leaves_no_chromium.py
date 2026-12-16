# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""A background job that takes a screenshot leaves no Chromium running, whether it passes or fails."""
from frappe.tests import IntegrationTestCase
from frappe.utils.background_jobs import execute_job
from frappe.utils.pdf_generator.chrome_pdf_generator import ChromePDFGenerator
from frappe.utils.preview import get_preview_from_html

started = []


def screenshot(fail=False):
	get_preview_from_html("<p>preview</p>")
	started.append(ChromePDFGenerator._instance._chromium_process)
	if fail:
		raise ValueError("the job failed after its screenshot")


class TestAJobLeavesNoChromium(IntegrationTestCase):
	def run_job(self, **kwargs):
		execute_job(self.TEST_SITE, screenshot, None, "screenshot", kwargs, is_async=False)

	def tearDown(self):
		if ChromePDFGenerator._instance:
			ChromePDFGenerator._instance._close_browser()

	def test_a_finished_job_closes_it(self):
		self.run_job()
		self.assertIsNotNone(started[-1].wait(timeout=10))

	def test_a_failed_job_closes_it(self):
		with self.assertRaises(ValueError):
			self.run_job(fail=True)
		self.assertIsNotNone(started[-1].wait(timeout=10))
