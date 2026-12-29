---
name: dashboards
description: "Builds an Insights dashboard, or an improved copy of one. Load it with insights/frappe-insights and tatva_connect/fast-dashboards."
---

These steps replace the calls the other two skills name; their rules on tables, speed and layout still hold.
1. find_setup on "Insights Workbook" finds one to start from. read_setup gives its whole file: queries, charts and dashboards by name.
2. find_setup on "Insights Table v3" with a word in `text` finds the tables that have such a column.
3. Send the file as one record, {"doctype": "Insights Workbook", "title", "queries", "charts", "dashboards"}, with your changes. try_setup runs every query and chart and returns what fails.
4. save_setup always makes a new, private workbook. The original stays as it is. The person shares it.
