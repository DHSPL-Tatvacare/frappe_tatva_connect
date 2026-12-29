---
name: goodflip-inside-sales
description: "How Goodflip, India, Inside-Sales builds its workflows. Load it before building or changing a workflow for that product line."
---

These rules come from the live Inside-Sales workflows. What the user asks for wins over any of them.

1. Name it `IS <what it handles>`, such as `IS Payment`, unless the user gives a name.
2. The usual shape: start when a CRM Task of one type changes to Done, use a Route to read the answer on that task, update the lead's sub-stage, then create the next task.
3. Leave the assignee empty, so the task goes to whoever holds the record that started it, or else the lead's owner. Name a person, or use a coach chosen on the task, only when asked.
4. Due date: if the completed task holds an agreed date, use it (From Context). If the business fixed a gap, use a delay. Left empty, the task is due in 4 hours; tell the user so.
5. To make a task due later, set its due date. Use a Wait only when the task must not exist until later.
6. Subject: say what to do, then the lead's name, as an expression: `("Payment Follow up: " + ctx["crm_lead.lead_name"]) if ctx["crm_lead.lead_name"] else "Payment Follow up"`.
7. Leave priority and duplicate tasks alone unless asked.
8. No answer: add 1 to the attempt count on the lead's metrics, then Route on the count: try the same task again, or close the lead. Ask how many tries.
9. A sub-stage is stored by its full name, such as `Inside-Sales::Payment Received`. Look it up.
