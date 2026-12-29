---
name: fast-dashboards
description: "TatvaCare rules for Insights workbooks: which tables and indexed columns to read, how to time and tune each chart, and how to change an existing one safely. Load with insights/frappe-insights before any workbook work."
---

# Fast dashboards

Follow `insights/frappe-insights` for how to build. These rules are what TatvaCare adds.

## Tables

Prefer our hourly summary tables when they hold the answer and have rows; check they are not empty first. Filter on an indexed column:

| Table | Filter on (indexed) | Notes |
|---|---|---|
| `Tatva Call Fact` | `day` or `started`, then `agent` or `program` | One row per call. No vertical or group column. |
| `Tatva Call Summary` | `is_latest` = 1, or `snapshot` | Daily scores |
| `Tatva Lead Allocation Fact` | `day`, with `grain_vertical`, `grain_group`, `grain_program`; or `user` and `day` | |
| `Tatva Pool Backlog Summary` | `is_latest` = 1, or `snapshot` | |
| `Tatva Shift Activity Fact` | `day`, with the grain columns; or `user` and `day` | |

Otherwise read live tables, always limited by a date and, for one business line, by its grain:

| Table | Filter on (indexed) | Avoid |
|---|---|---|
| `CRM Lead` | `custom_vertical`, `custom_group`, `custom_current_program`, then `modified`; or `lead_owner` and `modified` | A date range on `creation` alone |
| `ToDo` | `modified`; or `allocated_to` with `reference_type` and `status` | |
| `CRM Call Log` | `reference_docname` with `creation` | `start_time`: it has no index. Use `Tatva Call Fact` instead. |
| `HD Ticket` | `opening_date`, `resolution_date`, `status` | |

Tell the person when a board reads live tables. Keep the tables an existing board reads; suggest a faster one, never switch it unasked.

## Tune every chart: run, time, improve

1. Build the query per row, as `insights/frappe-insights` says; the chart groups it. One shared query feeds every chart that reads the same rows.
2. Save the chart, then run it with `insights.api.view.get_chart_data` (`chart`, `force` = true). Read `time_taken` in seconds. Without `force` a cached answer reports -1 and is not a timing.
3. Over 3 seconds: change one thing, save, and run again. In this order:
   - filter on an indexed column from the tables above;
   - move a filter before any join;
   - drop columns the chart does not use;
   - read a summary table instead of a live one;
   - read the data store instead of the live connection, and say the data is as of its last sync.
4. Repeat up to 10 times. Keep a line per try: what changed, seconds before, seconds after. Stop when it is under 3 seconds or nothing helps, and show the person the lines.

An Insights Admin can also read `Insights Query Execution Log` for a query (`query`, `status` = Success): `creation`, `time_taken` and `data_store` per real run.

## Changing an existing workbook

- If a workbook is open on screen (read_screen), work on that one.
- An edit is live for everyone who can see it. Before changing, find what else reads the query and tell the person.
- Change only what was asked. Keep layout, filters and sharing.
- Asked to improve a workbook, build a copy unless the person says to change the original.
- Every edit is kept in Version. To undo, read the record's Version rows and update the fields back. If you cannot read Version, say a System Manager can.
- Share or delete only when the person asks for exactly that. Never make a public link.

## Data

Never read rows of a person, lead, call or ticket, not even as a sample. Look at columns, counts and grouped results. Never write a script query. Never read or grep the app's source code: describe and the tables above are the contract.

## Links

A workbook is `/insights/workbook/<name>`. A dashboard is `/insights/dashboards/<name>`. Use the record's name; never write another address.
