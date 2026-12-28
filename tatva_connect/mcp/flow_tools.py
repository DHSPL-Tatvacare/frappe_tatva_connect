# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The staff handbook as Frappe Flow tools: the docs server's own search and read, shared by every agent that explains a step."""
from frappe.flow import ToolContext, tool

from tatva_connect.mcp import docs


@tool
def search_handbook(query: str, *, ctx: ToolContext) -> dict:
	"""Pages of the staff handbook that match a few words, such as "wait node" or "create task due date". Read one with read_handbook_page."""
	return docs.search_docs({"query": query})


@tool
def read_handbook_page(route: str, page: int = 1, *, ctx: ToolContext) -> dict:
	"""One handbook page by its `route`. A long page comes in parts: `pages` says how many."""
	return docs.get_doc({"route": route, "page": page})
