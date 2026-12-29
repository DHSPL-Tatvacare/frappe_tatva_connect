---
name: helpdesk-setup
description: "Sets up Helpdesk: ticket types, sub types, buckets, task types, sources, routing, statuses, transitions, priorities, teams, resolution reasons, SLAs, holidays, saved replies, feedback, agents and settings, as listed on the HD Setup desk. Load it before any Helpdesk setup work."
---

# Helpdesk setup

Everything here is a record. Read with read_records, create with create, change with update. Read first: find what exists before you create, and copy the shape of a similar record. Never copy its values.

**A Helpdesk record is live as soon as it is saved: there is no Draft.** Say so before you create one. To keep one out of use, create it with `disabled` = 1 (or `enabled` = 0 where the table has that).

## Grain

A grain is one business line: vertical, group and program. Read `CRM Grain` and offer the matches as a numbered list; the person picks one. Records named with `::` are grain-scoped: their name is built from their fields, so never set `name` on them. A blank grain means every business line.

## Every item on the HD Setup desk

| Section | Item | Doctype | Grain fields | Required | Naming |
|---|---|---|---|---|---|
| Classification | Ticket Types | `HD Ticket Type` | `custom_vertical`, `custom_group`, `custom_program` | | Give `name` |
| | Ticket Sub Types | `HD Ticket Sub Type` | vertical, group, program | label, ticket_type | `::` |
| | Ticket Buckets | `HD Ticket Bucket` | vertical, group, program | label | `::` |
| | Ticket Task Types | `HD Ticket Task Type` | vertical, group, program | label | `::` |
| | Ticket Sources | `HD Ticket Source` | | | Give `name` |
| | Routing | `HD Ticket Routing` | grain_vertical, grain_group, grain_program | account_doctype, account | From its account |
| Lifecycle | Ticket Statuses | `HD Ticket Status` | | label_agent, category | From `label_agent` |
| | Ticket Transitions | `HD Ticket Transition` | vertical, group, program | to_status | `::` |
| | Ticket Priorities | `HD Ticket Priority` | | level | Give `name` |
| | Internal Teams | `HD Ticket Internal Team` | | | Give `name` |
| | Resolution Reasons | `HD Ticket Resolution Reason` | vertical, group, program | label | `::` |
| Service Levels | SLA Policies | `HD Service Level Agreement` | | service_level, holiday_list, support_and_resolution, priorities | From `service_level` |
| | Holiday Lists | `HD Service Holiday List` | | holiday_list_name, from_date, to_date | From `holiday_list_name` |
| Communications | Saved Replies | `HD Saved Reply` | | title, message, scope | From `title` |
| | Feedback Options | `HD Ticket Feedback Option` | | | From `label` |
| | Email Accounts | `Email Account` | | | A System Manager sets these up |
| People | Teams | `HD Team` | | team_name, users | From `team_name` |
| | Agents | `HD Agent` | | user, agent_name | Named after the user |
| | Agent Statuses | `HD Agent Status` | | category | From `agent_status` |
| | User Leave | `Tatva User Leave` | grain_vertical, grain_group, grain_program | user, from_date, to_date | From user and date |
| | Customers | `HD Customer` | | | From `customer_name` |
| Settings | Helpdesk Settings | `HD Settings` | | | One record |
| | Ticket Templates | `HD Ticket Template` | | | From `template_name` |
| | Form Scripts | `HD Form Script` | | dt | Do not touch: it runs code |

## Rules that refuse a save

- A sub type's grain must sit inside its ticket type's grain.
- Two records with the same label in the same grain are refused (sub types, buckets, task types, resolution reasons).
- A transition's `from_status` and `to_status` must differ.
- A routing names a team, a source or a grain.
- The default ticket type in HD Settings must cover every business line.

## Order for a new business line

1. Ticket type, then its sub types and buckets.
2. Resolution reasons and task types.
3. Statuses and transitions, if this line needs its own.
4. Routing: which team gets which tickets.
5. SLA policy and its holiday list.
6. Saved replies.

## Teams and agents

- A person is an agent when an `HD Agent` exists for their `user`. Create one only when the person names the user.
- An `HD Team` keeps its members in `users`, rows of `{"user": "<user>"}`. Saving a team creates and syncs its assignment rule. Add members only when the person names each one.
- To make an agent a manager, call_api `helpdesk.helpdesk.doctype.hd_agent.hd_agent.update_agent_role` with `user` and `new_role` = Manager or Agent.

## Shared records

Statuses, priorities, SLAs, sources, internal teams, saved replies and feedback options are shared by every team. Create one only when the person names it, and say every team will see it.

## Never

- Read or grep the app's source code. This skill and describe are the whole contract. If they do not answer, ask the person.
- Write a ticket, contact or customer record as setup.
- Delete a setup record, or change `HD Form Script`.
- Ask for or show an email password; the person types it on the form.
