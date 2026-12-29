# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""Our own Flow agents and tools left the code (archived in .archive/flow-agents-and-tools-2026-12-29); Flow deletes nothing itself, so their rows and the chats with those agents go here."""
import frappe


def execute():
	agents = frappe.get_all("Flow Agent", filters={"app": "tatva_connect", "is_system_generated": 1}, pluck="name")
	for session in frappe.get_all("Flow Session", filters={"agent": ("in", agents)}, pluck="name") if agents else []:
		frappe.delete_doc("Flow Session", session, ignore_permissions=True, force=True)
	for name in agents:
		frappe.delete_doc("Flow Agent", name, ignore_permissions=True, force=True)
	for name in frappe.get_all("Flow Tool", filters={"name": ("like", "tatva_connect/%"), "is_system_generated": 1}, pluck="name"):
		frappe.delete_doc("Flow Tool", name, ignore_permissions=True, force=True)
