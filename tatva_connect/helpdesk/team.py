# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""Override of Helpdesk's `HD Team`: a team save keeps a Credit Weighted rule's members in step; stock for every other rule."""
from helpdesk.helpdesk.doctype.hd_team.hd_team import HDTeam

from tatva_connect.lead.assignment_rule import CREDIT_WEIGHTED, member_grid


class TatvaHDTeam(HDTeam):
	def sync_users(self, ar):
		"""Stock writes every rule but Weighted Distribution to `users`, a grid Credit Weighted never reads; here each member who stays keeps their row."""
		if ar.get("rule") != CREDIT_WEIGHTED:
			return super().sync_users(ar)
		grid = member_grid(ar.rule)
		kept = {row.user: row for row in ar.get(grid)}
		ar.set(grid, [kept.get(member.user) or {"user": member.user, "weight": 1} for member in self.users if member.user])
		for idx, row in enumerate(ar.get(grid), start=1):
			row.idx = idx
