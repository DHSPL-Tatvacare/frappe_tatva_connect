# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""The lead channel's kill-switch and its ONE guest endpoint, straight onto the shared spine.

A provider that pushes leads (a checkout, a landing-page builder) registers
    https://<host>/webhooks/lead/<token>
which nginx rewrites to this method with `?token=`. The token names the CRM Lead Provider row, the row's grid
reads the post, and the lead lands through the same `_upsert_one` the partner API and Facebook use.
"""
import frappe

from tatva_connect.automation import settings
from tatva_connect.webhooks import ingress, spine

# An unknown key reads False, so the channel is dormant until an operator creates and ticks the row.
SWITCH_INBOUND = "Lead::Channel::inbound"

# One post per abandoned cart or form fill; a busy store sends a few a minute.
_RATE_LIMIT = 300


def is_enabled() -> bool:
	"""The lead channel's kill-switch. Dormant by default — OFF until explicitly enabled."""
	return settings.is_enabled(SWITCH_INBOUND)


@frappe.whitelist(allow_guest=True)  # guest-ok: lead provider POST, no session — spine.receive verifies a per-account token before acting (A.16)
def webhook(**kwargs):
	ingress.throttle("lead", _RATE_LIMIT)
	return spine.receive("lead", enabled=is_enabled)
