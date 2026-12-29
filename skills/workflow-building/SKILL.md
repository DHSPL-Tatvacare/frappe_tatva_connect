---
name: workflow-building
description: "Builds a TatvaCare CRM Workflow (the journey builder at /crm/workflows), or changes a Draft one, through the APIs its canvas uses. Not Frappe's own Workflow doctype. Load it before any CRM Workflow work."
---

# Building a CRM Workflow

A **CRM Workflow** is a journey: a Trigger, then nodes joined by edges, opened at `/crm/workflows/<name>`. It is **not** Frappe's `Workflow` doctype (document approval states). Never read or write `Workflow`, `Workflow State` or `Workflow Action` for this work.

Each node has `node_id`, `node_type`, `config_json` (its settings as JSON text) and `edges` (`[{"from_output", "to_node"}]`).

## APIs

Call these with call_api. They are what the canvas calls, and they check the person's permissions.

| Purpose | API | Arguments |
|---|---|---|
| Read a workflow | `tatva_connect.workflows.api.get_workflow` | `name` |
| Node types, their settings and outputs | `tatva_connect.workflow_engine.registry.node_types` | `vertical` |
| Fields a node may read or set, and each field's operators | `tatva_connect.workflow_engine.context.node_context` | `nodes`, `node_id` |
| Outputs each node really has | `tatva_connect.workflow_engine.registry.graph_outputs` | `nodes` |
| Create an empty Draft | `tatva_connect.workflows.api.create_workflow` | `workflow_name` |
| Save and validate a Draft | `tatva_connect.workflows.api.save_draft` | `name`, `nodes`, `modified` |

Linked records (grains, templates, endpoints) are read with read_records and created with create.

## Steps

1. **Find the workflow.** Call read_screen first. If a workflow is open (`/crm/workflows/<name>`), build into that one, even if the person gives a new name. Create a new one only when none is open or the person asks for a new one. Read it with `get_workflow`. Only a Draft can change. If `editor` names someone else, ask first.
2. **Pick the grain.** Read `CRM Grain` (fields `name`, `vertical`, `group`, `program`) and offer the matches as a numbered list. The person picks one; set the Trigger's `vertical`, `group` and `program` from it. Never guess a grain.
3. **Learn the nodes.** Call `node_types` once with that vertical. Its answer is large: keep it, never call it again. Use only the node types, settings and outputs it returns.
4. **Follow the grain's style.** Read one or two Active workflows of the same grain with `get_workflow`. Match how they name the workflow, word task subjects, set due dates and handle no answer. What the person asks for wins.
5. **Fields.** Call `node_context` once, on the last node before End of the planned graph: its `variables` hold every value available there. Call it again only for a node on a branch that answer did not cover. Use a `ref` from `variables` or a `key` from `settable`, and only operators from `operators_by_type`.
6. **Linked records.** For every Link setting, read the records of that grain and offer them as a numbered list. If none fits, follow the table below.
7. **Wire it.** Call `graph_outputs` on the planned nodes. Every output needs an edge, and every path ends at a `Terminal` node (shown as End).
8. **Save.** Tell the person what will change, then call `save_draft` with every node (keep each `node_id`) and the `modified` from `get_workflow`.
9. **Validate.** `save_draft` answers `problems`, the check Publish runs, each with `node_id`, `message`, `fix` and `severity`. Fix every `blocks` and save again until none is left. Tell the person each `warns`.
10. **Finish** with the link `/crm/workflows/<name>`. A person publishes and activates it on the canvas.

## Linked records: when one is missing

| Node | Setting | Record | If none fits |
|---|---|---|---|
| Call API | `webhook_endpoint` | `Webhook` | Create one: `webhook_doctype` = CRM Lead, `webhook_docevent` empty (so it never fires on its own), `request_url`, `request_method`, `request_structure` = JSON, and header names in `webhook_headers`. The person types secret header values on the Webhook form; never ask for a secret in chat. |
| Send Email | `email_template` | `Email Template` | Read one existing template for its style, draft the subject and body with the person, then create it. |
| Send WhatsApp | `whatsapp_template` | `WhatsApp Templates` | Do not create. Only a template the provider approved can send; the person creates it on WhatsApp Templates. |
| Generate Document | `document_template` | `Web Template` | Do not create. The person authors it under Web Template. |
| Create Task | `task_type` | `CRM Task Type` of the grain | Load the skill `tatva_connect/crm-setup`. |
| Assign to User, Distribute | `assignment_rule` | `Assignment Rule` of the grain | Do not create. A person sets up the pool and its people. |
| AI Voice Call | `connection` | `CRM AI Voice Account` | Do not create. A System Manager sets it up. |

A template decides the values its node asks for (`template_values`, `document_values`): fill one row for every input it declares. A phone number is always a picked field, never typed.

## Values

- A value is named `<source>.<field>`, as `node_context` gives it in `ref`. Examples: `crm_lead.first_name`, `file.file_url`, `call_api.patient_name`.
- A node's own values are named after its `node_id`. Write every `node_id` in lowercase letters, digits and underscores, such as `call_api` or `success_note`. A hyphen breaks the name.
- In a Call API body with Send = Custom, write `$ctx.<ref>` where the value goes, at any depth.
- Call API's `capture` maps a response path, such as `body.data.documents.0.data.patient_name`, to a variable that later nodes read.
- A note or message from values uses its Expression setting: `ctx["<ref>"]` values joined with `+`, such as `"Patient: " + ctx["call_api.patient_name"]`. It may call only `int`, `float`, `round` and the date helpers. There is no `str()`.
- `save_draft` checks every reference. Trust its `problems`.

## Shapes

- There is exactly one Trigger.
- A Duration setting is JSON text inside `config_json`, such as `"{\"days\": 2}"`.
- A condition is `{"type": "rule", "field": "<ref>", "operator": "<op>", "value": ...}`. Join several with `{"type": "all", "children": [...]}` or `"any"`. The Trigger's `predicate` is always the joined form.
- A Route's `routes` is a list of `{"id", "label", "condition"}`. Each `id` is an output, and `otherwise` is one more.
- "When X becomes Y" is a Trigger on Updated with the operator "changed to".
- A setting with `depends_on_value` applies only when the named setting has one of those values.
- Two live workflows on the same record and event both run. Before saving a Trigger, read the Published and Active workflows on that record and event, and warn the person.

## Never

- Read or grep the app's source code. This skill, `node_types`, `node_context` and `save_draft` are the whole contract. If they do not answer, ask the person.
- Call `publish`, `activate`, `suspend` or `archive`.
- Change a workflow that is not a Draft.
- Copy values from an example; use it for shape only.
