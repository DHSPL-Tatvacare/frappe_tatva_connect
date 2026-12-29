---
name: bulk-setup-and-import
description: "Moves setup between sites or grains with Smart Setup (export, import, copy), and imports CRM leads in bulk from a CSV or Excel file with CRM Lead Import. Load it before any export, import, copy or lead upload."
---

# Bulk setup and lead import

Two tools, never mixed. **Smart Setup** (`Tatva Smart Setup`) moves setup records. **CRM Lead Import** loads leads. Frappe's own Data Import is blocked for leads, deals, tasks, call logs and notes; never use it for them.

Call the APIs below with call_api. A stage runs in the background: read its `status` once with read_records. If it is still running, give the person the record's link and stop; they tell you when it is done. Never read it in a loop.

## Smart Setup

The switch `Setup::SmartSetup::desk` must be on. If an API says "Smart Setup is turned off", tell the person to ask an admin to turn it on in Feature Flags.

### What a setup carries

| Recipe | Root records |
|---|---|
| Whole Grain | CRM Grain and everything it needs |
| API Mappings | CRM Lead API Mapping |
| Task Types | CRM Task Type |
| Intake Forms | CRM Intake Form |
| Workflows | CRM Workflow |

`tatva_connect.smart_setup.api.recipe_options` lists them. `tatva_connect.smart_setup.api.roots_for_grain` with `recipe`, `vertical`, `group` and `program` lists the root records of one grain.

### The three moves

| Move | Create a `Tatva Smart Setup` with | Then |
|---|---|---|
| Export (to another site) | `direction` = Export, `recipe`, `roots` rows `{"record": "<name>"}` | `start` with `stage` = build. When `status` is Built, the person downloads `bundle_file` from the form. |
| Import (from another site) | `direction` = Import. Save it, and the person attaches the file to `bundle_file` on the form. | `start` with `stage` = check |
| Copy (one grain onto another, same site) | `direction` = Copy, `source_grain`, `target_grain` | `tatva_connect.smart_setup.api.copy_scope` with `setup` shows counts. Then `start` with `stage` = preview. |

`start` is `tatva_connect.smart_setup.api.start` with `setup` and `stage`. It refuses a stage that is not the next one.

### Read the result

After check or preview, `status` is Checked or Check Failed. Each record has an `items` row:

| `action` | Meaning |
|---|---|
| created | New on this site |
| updated | A root the person picked, overwritten |
| kept | Not a root, so this site's version stays |
| unchanged | Already the same |
| refused | Cannot be written; `message` says why, often "Needs X: set it up on this site first" |

One refused record stops the whole setup. Fix each one first, then run check or preview again.

`arrives_as` says how a new record lands: a task form or workflow as Draft, a contract, pool or intake form as Switched Off, anything else Ready.

### Apply and after

- Apply is the person's step. When `status` is Checked and nothing is refused, give the link `/app/tatva-smart-setup/<name>` and tell them to press Apply. Never call `start` with `stage` = apply.
- After Apply, records land as `arrives_as` says. A person turns them on from the same form when each is signed off.
- Restore undoes one Apply, once, before anything it created is turned on. It is the person's step on the form.

## CRM Lead Import

The switch `Bulk::Jobs::import` must be on (it needs `Bulk::Jobs::engine`). Only a System Manager can import.

### Steps

1. **Contract.** Read `CRM Lead API Mapping` for the grain and offer the matches as a numbered list. The contract sets the grain, and decides which fields can be imported.
2. **Create** a `CRM Lead Import` with `contract`. Set `program` or `source` only if the contract leaves them blank.
3. **File.** The person attaches a `.csv` or `.xlsx` to `import_file` on the form, or sets `google_sheets_url`, never both. At most 50 MB. To give them the right columns, call `tatva_connect.lead_import.api.download_template` with `lead_import`.
4. **Map.** Read `columns`. Each row has `source_column`, `target_table`, `target_field` and `skip`. A header named like a contract field arrives mapped. Map the rest with update, using `list_sections` and `list_fields` (both take `lead_import`). Each field is mapped once.
5. **Check the rows.** `mobile_no` is required on every row; it finds an existing lead in the same business line, which is updated, not duplicated. An empty cell leaves a value alone. Call `preview` to check the columns line up, and never repeat its values.
6. **Validate.** Call `start_validation` with `lead_import`. It writes every row and rolls it all back. Wait until `status` is Validated or Validation Failed. Report `valid_rows` and `invalid_rows`. `download_refused_rows` with `lead_import` and `job` gives the refused rows with reasons.
7. **Lane.** Ask the person: **Quiet** loads without assignment, notifications or workflows, for old data. **Live** runs like a new lead arriving. Set `bulk_lane`.
8. **Import.** It is the person's step. Give the link `/app/crm-lead-import/<name>` and tell them to press Import. Never call `start_import`.

The result is Imported, Partially Imported, Import Failed or Cancelled. `stop_import` cancels a run and deletes the leads it created; only on the person's clear request.

All lead import APIs are in `tatva_connect.lead_import.api`.

## Never

- Read or grep the app's source code. This skill and the APIs above are the whole contract. If they do not answer, ask the person.
- Apply a setup or start an import yourself.
- Use Frappe's Data Import for leads.
- Read or show the rows of a person, beyond the counts and reasons above.
