---
name: crm-setup
description: "Sets up TatvaCare CRM: grains, masters, picklists, lead stages, task forms, pools (assignment rules), shifts, holidays, contracts and settings, as listed on the CRM Setup desk. Load it before any CRM setup work."
---

# CRM setup

Everything here is a record. Read with read_records, create with create, change with update. Read first: find what exists before you create, and copy the shape of a similar grain's record. Never copy its values.

## The grain comes first

A **grain** is one business line: vertical, group and program. Almost every setup record belongs to one.

1. Read `CRM Grain` (fields `name`, `vertical`, `group`, `program`). Offer the matches as a numbered list; the person picks one. Never guess.
2. A new grain needs its three masters first: `CRM Vertical` (`vertical_name`), `CRM Group` (`group_name`), `CRM Program` (`program_name`). Then create `CRM Grain` with `vertical`, `group` and `program`. `program` may be blank: that is a real grain.
3. Write a master's name exactly as the master spells it.

A record named with `::` is grain-scoped. Its name is built from its fields, so never set `name` on it.

## What to set up, in go-live order

This is Smart Setup's own checklist. To see what a grain still needs, create a `Tatva Smart Setup` with `direction` = Check and `check_grain`. Its `parts` rows give each part's `status` and `next_step`. A status is Done, Switched Off, Missing or Not Set Up.

| # | Part | Doctype | Required fields | Lands as |
|---|---|---|---|---|
| 1 | Grain | `CRM Grain` | vertical, group | Live |
| 2 | Partner and form contracts | `CRM Lead API Mapping` | contract_name, vertical; `allowed_fields` rows `{"field": "<CRM Lead API Field name>"}` | Live unless `enabled` = 0. One enabled internal contract per grain. |
| 3 | Lead stages | `CRM Lead Stage` | program, stage; `substage_of` names the parent stage | Live; `disabled` hides one. One sale stage per program. |
| 4 | Picklists | `CRM Picklist Value` | category, value; vertical, group, program (blank means any) | Live; `depends_on_field` and `depends_on_value` make a cascade |
| 5 | Task forms | `CRM Task Type` | type_name, vertical, group, program | Draft |
| 6 | Who may work the grain | Pools (below), or `User Permission` on the three masters | | |
| 7 | Pools | `Assignment Rule` | document_type = CRM Lead, `grain_vertical`, `grain_group`, `grain_program` | Ask before saving it enabled |
| 8 | Workflows | `CRM Workflow` | Load `tatva_connect/workflow-building` | Draft |
| 9 | WhatsApp and telephony routing | `CRM WhatsApp Routing`, `CRM Telephony Routing` | vertical, group, program | Live. There is no default: an unmatched lead is blocked. |
| 10 | Intake forms | `CRM Intake Form` | form_name, mappings | Set `enabled` only when asked |
| 11 | Smart Views | | | A person builds these in the CRM |

## Task forms

A task form has its own builder APIs. Call them with call_api:

| Purpose | API | Arguments |
|---|---|---|
| Read the whole form as the builder sees it | `tatva_connect.taxonomy.doctype.crm_task_type.crm_task_type.builder_doc` | `task_type` |
| Lead fields a form may show or write | `…crm_task_type.list_lead_fields` | `vertical`, `group`, `program` |
| Columns a section may write to | `…crm_task_type.list_target_columns` | `section` |
| Save and validate a Draft | `…crm_task_type.save_draft` | `doc`: the whole record from `builder_doc`, changed |

If a task form is open on screen (read_screen), work on that one. Otherwise create a new form with create (`type_name` and the grain), then build it with `save_draft`.

A form's questions are the rows of `schema`, in order. Each row has `fieldname` (required), `label`, `fieldtype` (required), `options` (one choice per line for a Select), `reqd`, `read_only`, `depends_on` and `source`. `source` is Activity (the rep answers) or Lead (read from the lead, from `list_lead_fields`). A `Tab Break`, `Section Break` or `Column Break` row lays the form out. To keep an answer in a lead section, set `section` and pick `target` from `list_target_columns`. `rules` rows show, hide, require or set fields: `action`, `targets`, and a condition in `condition_field`, `operator`, `condition_value`. `save_draft` answers `saved` and `problems`: fix every `blocks` and save again until `saved` is true. A person publishes and activates it.

## Pools and people

- A pool is an `Assignment Rule` with `document_type` = CRM Lead and the grain in `grain_vertical`, `grain_group`, `grain_program`.
- Members go in `users`. For the Weighted Distribution and Credit Weighted rules they go in `weighted_users`. Each member may have `daily_cap`, `paused` and `work_shift`.
- A member's `Tatva Work Shift` must cover the pool's grain.
- Linked records, matched by grain: `Tatva Work Shift` (shift hours), `CRM Holiday List`, `Tatva User Leave` (`user`, `from_date`, `to_date`).
- Only a person adds or removes members, and only when they name each person.

## Masters by group

| Desk section | Doctypes |
|---|---|
| Grain | CRM Vertical, CRM Group, CRM Program, CRM Grain |
| Leads | CRM Lead Stage, CRM Lead Source (`source_name`), CRM Picklist Value |
| Clinical | CRM Hospital (`hospital_name`, vertical, group), CRM Doctor (`doctor_name`, `hospital`), CRM Side Effect Option (`option_name`) |
| Location | CRM City (`city_name`, `state`), CRM State (`state_name`) |
| Tasks | CRM Task Type, CRM Task Section, CRM Task Field |
| Assignment | Tatva Work Shift, Assignment Rule, CRM Holiday List, Tatva User Leave |
| Contracts | CRM Lead API Mapping, CRM Lead API Field (`field_key` is `<section>:<fieldname>`) |

## Settings and switches

- Settings forms (FCRM Settings, Tatva Platform Settings, CRM Partner API Settings, CRM Intake Settings, CRM Telephony Settings, CRM WhatsApp Settings, CRM Maps Settings and others) hold keys and limits. Read them to explain; change one only when the person names the field and value. Never ask for or show a key, token or password; the person types it on the form.
- Feature switches are `CRM Tatva Automation` rows (`automation_key`, `enabled`). A switch works only when every switch it `requires` is on. Read and explain them. Never turn one on or off: a person does that on Feature Flags.

## Never

- Read or grep the app's source code. This skill, describe and the APIs above are the whole contract. If they do not answer, ask the person.
- Write a lead, deal, task, ticket, contact, user or role.
- Delete a setup record. Tell the person which one and why.
- Publish or activate a task form or workflow.
