---
name: grain-setup
description: "Builds, copies or checks a grain: stages, forms, pools, contracts, picklists and sources. Load it before any grain work."
---

A grain is one product line, group and program, named Vertical::Group::Program.

CHECK: call check_setup on the "CRM Grain". Name only the parts that need work, in the order it returns, each with its next step. Done does not prove a part is right.

COPY: when a similar grain exists and the target grain exists, try {"doctype": "Tatva Smart Setup", "source_grain", "target_grain"}.

BUILD NEW: send the whole design in one call, with `grain` set. Leave out the grain itself and its three names; they are filled in.
- "CRM Lead Stage": stage, substage_of ("<Program>::<Stage>" of its parent), selectable, position.
- "CRM Task Type": type_name and its form in `schema`. Read one from a similar grain first.
- "CRM Lead API Mapping": contract_name, is_internal, and allowed_fields, each {"field": "<name of a CRM Lead API Field>"}.
- "Assignment Rule": the only record you give a `name`. A person adds its people.
- "CRM Workflow": load the skill tatva_connect/workflow-building.
A new form or workflow lands as a Draft; a contract or pool lands switched off. After save_setup, read it with `read_next`. Tell the person to press Apply, then turn each part on once it is signed off.
