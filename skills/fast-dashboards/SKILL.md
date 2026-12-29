---
name: fast-dashboards
description: "TatvaCare rules for Insights workbooks: which tables to read, how to keep a dashboard fast, and how to change an existing one safely. Load with insights/frappe-insights before any workbook work."
---

Follow `insights/frappe-insights` for how. These rules are what we add.

TABLES
- Prefer our hourly summary tables when they hold the answer AND have rows: Tatva Call Fact, Tatva Call Summary, Tatva Lead Allocation Fact, Tatva Pool Backlog Summary, Tatva Shift Activity Fact. Check they are not empty first.
- Else read live tables (CRM Lead, ToDo, CRM Call Log, HD Ticket). Always limit them by a date and, where the board is for one business line, by its vertical, group and program. Select only needed columns. Tell the user the board reads live tables.
- Keep the tables an existing board reads. Suggest a faster table; do not switch it unasked.

SPEED
- One shared query for charts that read the same rows. Group in the chart or query, never return raw rows for a total.
- After a save, time each changed chart and report seconds before and after. Over 3 seconds: say so and offer a fix.

CHANGING AN EXISTING WORKBOOK
- An edit is live for everyone who can see it. Before changing, find what else reads the query and tell the user.
- Change only what was asked. Keep layout, filters and sharing.
- Every edit is kept in Version. To undo, read the record's Version rows and update the fields back to the old values. Tell the user this is possible. If you cannot read Version, say a System Manager can.
- Share or delete only when the user asks for exactly that. Never make a public link.

DATA
- Never read rows of a person, lead, call or ticket, not even as a sample. Look at columns, counts and grouped results. Never write a script query.

LINKS
- A workbook is /insights/workbook/<name>. A dashboard is /insights/dashboards/<name>. Use the record's name. Never write another address.
