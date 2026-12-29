---
name: workflow-building
description: "Builds a workflow or changes a Draft. Load it before any workflow work."
---

1. find_setup on "CRM Workflow Node" lists the node types. read_setup on "CRM Workflow Node" with each type you use gives its settings and outputs.
2. Use find_workflow_fields for every field in a condition or an update. Use find_setup for every Link setting, with vertical, group and program as filters.
3. try_setup returns each node's real `outputs`. Every output needs an edge, and every path ends at a Terminal node.
4. To change a Draft: read_setup, keep each node_id, send every node with only the asked changes, and its `modified`. If `being_edited_by` names someone, ask the user first. Only a Draft can change.
5. If `same_start` names a workflow, warn the user: the same change starts both.

SHAPES
{"doctype": "CRM Workflow", "workflow_name": "...", "nodes": [{"node_id": "create-task-1", "node_type": "Create Task", "config": {...}, "edges": [{"from_output": "next", "to_node": "end-1"}]}]}
- There is exactly one Trigger. Set its vertical, group and program when the user names a product line.
- A setting with depends_on_value applies only when the named setting has one of those values.
- A duration is an object: {"days": 2}.
- A condition is {"type": "rule", "field": "<ref>", "operator": "<one of its operators>", "value": ...}. Join several with {"type": "all", "children": [...]} or "any". The Trigger's `predicate` is always the joined form.
- A Route's `routes` is a list of {"id": "short-id", "label": "...", "condition": {...}}. Each id is an output, and `otherwise` is one more.
- "When X becomes Y" is a Trigger on Updated with the operator "changed to".
Example settings show the shape. Never copy their values. A person publishes and activates; you cannot.
