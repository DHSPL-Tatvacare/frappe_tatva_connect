---
name: helpdesk-setup
description: "Sets up ticket types, sub types, priorities, statuses, SLAs, routing and saved replies. Load it before any Helpdesk work."
---

Some tables belong to one grain, such as HD Ticket Type, HD Ticket Sub Type, HD Ticket Bucket and HD Ticket Routing. Pass `grain` for those.
Others are shared by every team, such as HD Ticket Status, HD Ticket Priority and HD Service Level Agreement. Look for an existing one first. Create one only if the user names it, and say every team will see it.
Send a type with its sub types and routing in one try_setup call.
Give `name` to an HD Ticket Type, Source, Internal Team or Priority; the others are named from their fields.
An HD Team needs people, so a person creates it. Explain how, from the handbook.
A Helpdesk record is live as soon as a person approves it: there is no Draft. Say so before you save. You cannot change or delete a record that exists; give its link and the change to make.
