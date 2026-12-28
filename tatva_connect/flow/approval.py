# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The approval every Frappe Flow tool that writes asks for: a person's own.

Only a Flow tools module imports this. The tool runs only in a chat set to Ask. Auto-approve shows no card, and in Auto a
card Flow could not fetch from us is answered by its reviewer model, whatever `needs_user` says.
"""
import functools

import frappe
from frappe import _
from frappe.flow import tool


def person_approves(card):
	"""Make a function a Flow tool that runs only after a person approves `card(args)`, the text that says what it will write."""
	def wrap(func):
		@functools.wraps(func)
		def run(*args, ctx, **kwargs):
			if frappe.db.get_value("Flow Session", ctx.session_id, "approval_mode") != "Ask":
				frappe.throw(_("This chat can approve calls without a person. Ask the person to switch its approval mode to Ask, then call this again."), title=_("Needs a person"))
			return func(*args, ctx=ctx, **kwargs)

		return tool(requires_confirmation=True, confirm_prompt=functools.partial(_shown, card), needs_user=True)(run)

	return wrap


def _shown(card, args):
	"""The card's text. A card that fails still says why: without a prompt from us, Flow shows its own, which a model may answer."""
	try:
		return card(args)
	except Exception as error:
		return _("This cannot be shown, so do not approve it: {0}").format(frappe.utils.strip_html(str(error)) or type(error).__name__)
