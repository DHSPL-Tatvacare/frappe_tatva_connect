# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The RESTRICTION LEDGER — the ONE declaration of what a doctype is allowed to be.

THE MODEL. Every parent doctype resolves to exactly one BUCKET, and the bucket fixes its
`(role, read, write, create, delete[, if_owner])` rows. A doctype absent from `OPEN` is **DENIED**, and a
doctype that needs a shape no bucket has spells its rows out rather than growing the list of buckets.

THAT ABSENCE IS THE WHOLE POINT — WHERE IT IS ARMED. A matrix that lists what we LOCKED leaves a doctype
nobody looked at open at whatever posture its app shipped, and an audit walks exactly that list. This file
lists what we have OPENED instead, and `rows_for` answers DENIED for everything else.

But an answer is not a row. `lockdown.apply()` WRITES only what `rebuild_targets()` names — this file's
doctypes, plus every doctype of an app armed in `lockdown.ENFORCED_APPS`. So absence closes a doctype only
for an armed app; elsewhere the doctype keeps the posture its app shipped and this file's answer for it is
advisory. Read `ENFORCED_APPS` before relying on the inversion, and see LOCKDOWN.md §1 for what carries the
surfaces it does not reach.

THE ONE LANE. A permission is a DocPerm row, written either from a DocType JSON or as Custom DocPerm. The
JSON is only ours to edit when the app is ours, and most of this site is frappe's, helpdesk's, wiki's and
LMS's. So this file declares every doctype we govern, OURS INCLUDED, `lockdown.apply()` writes it as Custom
DocPerm, and nothing else in this app declares a doctype-level permission.

APPLIED WHEN IT CHANGES, NOT EVERY MIGRATE. `apply()` hashes each doctype's rows and rewrites only when
that hash moves, the same contract frappe's `migration_hash` gives a DocType JSON — so an operator's Desk
edit survives every migrate until this file says otherwise.

WHY THIS FILE IMPORTS NOTHING FROM FRAPPE. `hooks.py` is read while the framework is still booting,
so a `frappe` import at module scope here would break the site. Everything that needs frappe — the
live schema, the current matrix, the diff — lives in `ledger_audit.py` and is called, never imported
at module scope. Keep this file pure data and pure functions.

WHAT THIS FILE IS NOT. It does not decide which ROWS of a doctype a role may see (that is
`visibility.py` + `permission_query_conditions`), nor which FIELDS (that is `entitlement.py` and
`lockdown.FIELD_LEVELS`). This is the doctype-level gate only, exactly as `lockdown.py` always was.

WHAT A ROW GRANTS. read/write/create/delete (+ if_owner, + submit, + share), so select and import are 0
everywhere, and print is 0 unless `EXTRA_PTYPES` names it. `report` is not among them: it returns the SAME rows a read returns, grouped, through the
same query conditions and permlevels, so `lockdown` gives it to every reader and no doctype declares it.
The rights that do differ per doctype — the ones that send, print or remove data — live in `EXTRA_PTYPES`.
`TIER0` is a watchlist, not a grant.
"""

from tatva_connect.whatsapp.roles import WHATSAPP_ADMIN, WHATSAPP_USER

SYSTEM_MANAGER = "System Manager"
SALES_MANAGER = "Sales Manager"
SALES_USER = "Sales User"
AUTOMATION_MANAGER = "Automation Manager"  # add-on role, never held alone — see ADDITIVE_ROLES
AGENT = "Agent"                            # helpdesk
LMS_STUDENT = "LMS Student"                # lms
COURSE_CREATOR = "Course Creator"
BATCH_EVALUATOR = "Batch Evaluator"
AGENT_MANAGER = "Agent Manager"
HD_CUSTOMER = "HD Customer"                # helpdesk; the person the ticket is FOR, on the portal
HD_CUSTOMER_MANAGER = "HD Customer Manager"
MODERATOR = "Moderator"                    # lms; the LMS manager — adds LMS users and curates its settings
WIKI_MANAGER = "Wiki Manager"              # wiki; Wiki Approver is deliberately absent — there is no review tier
WIKI_USER = "Wiki User"                    # wiki latches this onto every new User (wiki/hooks.py after_insert)
INSIGHTS_ADMIN = "Insights Admin"          # insights; authors dashboards, and `is_admin` already reads System Manager as one
INSIGHTS_USER = "Insights User"            # insights; the app's front door — every endpoint defaults to this role
ALL = "All"  # every authenticated login silently holds this — see POLICY §5
PARTNER_API_USER = "Partner API User"  # the marker a partner login carries; it grants no DocPerm, and its keys stay a System Manager's
FIELD_MAP_USER = "Field Map User"  # capability: the one gate for Near Me; a field team's manager hands it out
DESK_USER = "Desk User"  # automatic (permissions.py:40) — ungrantable, but a DocPerm row naming it means "any staff login"

# Each app's manager role and the roles it may hand out; published as `hooks.user_invitation`, and helpdesk declares Agent Manager's itself.
USER_ADMINS = {
	SALES_MANAGER: (SALES_USER, SALES_MANAGER, PARTNER_API_USER, FIELD_MAP_USER),
	AUTOMATION_MANAGER: (WHATSAPP_USER, WHATSAPP_ADMIN, AUTOMATION_MANAGER),
	MODERATOR: (LMS_STUDENT, COURSE_CREATOR, BATCH_EVALUATOR, MODERATOR),
	INSIGHTS_ADMIN: (INSIGHTS_USER, INSIGHTS_ADMIN),
	WIKI_MANAGER: (WIKI_USER, WIKI_MANAGER),
	WHATSAPP_ADMIN: (WHATSAPP_USER, WHATSAPP_ADMIN),
}
MANAGER_ROLES = (*USER_ADMINS, AGENT_MANAGER)

# Add-on roles and the base roles the operator always grants beneath them; an add-on row never repeats what a base already reads.
ADDITIVE_ROLES = {AUTOMATION_MANAGER: (SALES_MANAGER,), WHATSAPP_ADMIN: (SALES_MANAGER, AGENT_MANAGER)}

# bucket -> {role: (r, w, c, d[, if_owner[, submit[, share]]])} — POLICY §4.
BUCKETS = {
	# 1 · records a rep works on daily; reps never delete. The 7th flag is `share`, which crm ships on all three roles: frappe's assign_to falls back to a DocShare whenever the assignee cannot already see the row, and that fallback runs as the ASSIGNER, so dropping it breaks assignment outright.
	"OPERATIONAL": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_USER: (1, 1, 1, 0, 0, 0, 1),
	},
	# 2 · masters/layouts a rep reads and a manager curates.
	"CONFIG": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 1, 1, 1),
		SALES_USER: (1, 0, 0, 0),
	},
	# 3 · integrations / automation / settings; no rep row at all.
	"ADMIN": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 1, 1, 1),
	},
	# 4 · masters a manager curates, delete included: frappe refuses to delete a row another record links to, so the orphan this once withheld cannot be created anyway.
	"MASTER": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 1, 1, 1),
		SALES_USER: (1, 0, 0, 0),
	},
	# 5 · the platform's shape. Every role that authors a grain-scoped record reads it, or its picker is empty.
	"PLATFORM_READ": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 0, 0, 0),
		SALES_USER: (1, 0, 0, 0),
		AGENT_MANAGER: (1, 0, 0, 0),
	},
	# 6 · credentials and site wiring; every runtime reader goes through db.get_value, which asks nothing.
	"PLATFORM": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
	},
	# 6b · the bulk tools. Holding a job is not permission to import: `has_permission(target, "import")` still decides.
	"BULK_TOOLS": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 1, 1, 1),
		AUTOMATION_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 1),
	},
	# 7 · what an automation author configures. Not a Sales grant: a manager who needs it is given the role.
	"AUTOMATION": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AUTOMATION_MANAGER: (1, 1, 1, 1),
	},
	# 7b · helpdesk work; delete_contact/customer/ticket/category are all agent-callable, so agents delete.
	"HD_WORK": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 1),
		AGENT: (1, 1, 1, 1),
	},
	# 7b' · the portal's own work: a customer raises and answers their own tickets, and helpdesk's query conditions scope every read to them.
	"HD_PORTAL": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 1),
		AGENT: (1, 1, 1, 1),
		HD_CUSTOMER: (1, 1, 1, 0),
		HD_CUSTOMER_MANAGER: (1, 1, 1, 0),
	},
	# 7b'' · the knowledge base: agents write it, the people it is written for read it.
	"HD_KB": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 1),
		AGENT: (1, 1, 1, 1),
		HD_CUSTOMER: (1, 0, 0, 0),
		HD_CUSTOMER_MANAGER: (1, 0, 0, 0),
	},
	# 7c · helpdesk config an agent reads and a manager curates; nobody but an admin deletes.
	"HD_CONFIG": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 0),
		AGENT: (1, 0, 0, 0),
	},
	# 7c'' · an agent's own HD Agent row: helpdesk's availability toggle saves it, and helpdesk's own `has_permission` keeps an agent's write to their own row.
	"HD_AGENT": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 0),
		AGENT: (1, 1, 0, 0),
	},
	# 7c' · the config the portal must read to draw a ticket at all: its priority, its status, its type, its template.
	"HD_PORTAL_CONFIG": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AGENT_MANAGER: (1, 1, 1, 0),
		AGENT: (1, 0, 0, 0),
		HD_CUSTOMER: (1, 0, 0, 0),
		HD_CUSTOMER_MANAGER: (1, 0, 0, 0),
	},
	# 7d · the wiki's authoring machinery; a Change Request is how a page is SAVED here, not a review step.
	"WIKI": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		WIKI_MANAGER: (1, 1, 1, 1),
	},
	# 7e · what a reader touches. Everyone reads the handbook; only the wiki's own manager writes it.
	"WIKI_READ": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		WIKI_MANAGER: (1, 1, 1, 1),
		WIKI_USER: (1, 0, 0, 0),
	},
	# 7f · what an Insights author builds. Which dashboards a consumer then SEES is the team layer, not this.
	"INSIGHTS": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1),
	},
	# 7f' · what every Insights role builds in a workbook; insights' own row layer scopes each write and delete to what the user owns or holds a write share on.
	"INSIGHTS_BUILD": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1),
		INSIGHTS_USER: (1, 1, 1, 1),
	},
	# 7g · what a consumer opens. `execute` and `track_view` run through check_permission("read"), so read is enough.
	"INSIGHTS_READ": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1),
		INSIGHTS_USER: (1, 0, 0, 0),
	},
	# 8 · what an automation author READS — append-only trails and the logs their workspaces render.
	"AUTOMATION_LOG": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AUTOMATION_MANAGER: (1, 0, 0, 0),
	},
	# Read-only reference data everyone needs — the ONLY sanctioned non-if_owner `All` grant (POLICY §5 rule 1).
	"REFERENCE": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		ALL: (1, 0, 0, 0),
	},
	# A user's own records, and only those — the second sanctioned `All` shape (POLICY §5 rule 2).
	"OWN": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		ALL: (1, 1, 1, 0, 1),
	},
	# The resting state. Read-only for an admin so an existing embed still renders while it is migrated off.
	"DENIED": {
		SYSTEM_MANAGER: (1, 0, 0, 0),
	},
}

DEFAULT_BUCKET = "DENIED"

# --- Tier 0 · the escalation set — reported, never opened without review ------------------------
TIER0 = (
	"User",
	"Has Role",
	"Role",
	"Role Profile",
	"User Permission",
	"DocShare",
	"Custom DocPerm",
	"DocType",
	"Custom Field",
	"Property Setter",
	"Client Script",
)

# The Tier 0 entries reviewed and deliberately opened — "without review" above is what this records.
TIER0_REVIEWED = {
	"User": "an app's manager creates and edits accounts, granting only its own app's roles (user_admin); keys and passwords sit at permlevel 2",
	"Role Profile": "READ for an app's manager, to pick a profile on the User form; editing a profile stays with a System Manager",
	"User Permission": (
		"grain scoping, which a manager sets on every person they bring in — the axes are "
		"entitlement._UP_AXES and nothing else is granted this way. Opened to Sales Manager because it "
		"is an ordinary act of staffing a team, not an administrative one. It is Tier 0 for a real "
		"reason: a row DELETED is a widening, so a manager can lift their own scope. That is accepted — "
		"a manager already reads their whole line — and it is why the grant stops at Sales Manager."
	),
}

# --- R2 · executable by contract, so authorship is the only control ------------------------------
EXECUTABLE_FIELDTYPES = ("Code",)

# Markup reaching a browser — sanitised by fieldtype, never by name.
MARKUP_FIELDTYPES = ("HTML", "HTML Editor", "Text Editor", "Markdown Editor")

# --- OPEN · value = a bucket name, or explicit {role: tuple} when no bucket has the shape. ---

# The platform's user row: each app's manager creates and edits accounts (user_admin caps the roles); reps and agents read it to pick a colleague.
_PLATFORM_USER = {
	"User": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		**{role: (1, 1, 1, 0) for role in MANAGER_ROLES},
		SALES_USER: (1, 0, 0, 0),
		AGENT: (1, 0, 0, 0),
	},
	"Role Profile": {SYSTEM_MANAGER: (1, 1, 1, 1), **{role: (1, 0, 0, 0) for role in MANAGER_ROLES}},
	# The bulk tools themselves; which doctypes they may touch is `lockdown.IMPORT_ON`, not this row.
	"Data Import": "BULK_TOOLS",
	"Data Import Log": "BULK_TOOLS",
	"Data Export": "BULK_TOOLS",
	"Bulk Update": "BULK_TOOLS",
}

_CRM_CORE = {
	# Its role list offers System Manager and accepting it saves the user with permissions ignored; crm's own invite door inserts it, capped at Sales User.
	"CRM Invitation": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 0, 0, 1), SALES_USER: (1, 0, 0, 0)},
	# Records a rep works on all day. Reps never delete; a manager clears duplicates and junk.
	# Support reaches these through the roster's `Lead Viewer` add-on (Sales Manager), not through a helpdesk row: crm scopes Lead/Deal by SALES ownership, so an Agent grant here reads zero rows and would be a permission that grants nothing.
	"CRM Lead": "OPERATIONAL",
	"CRM Deal": "OPERATIONAL",
	"CRM Task": "OPERATIONAL",
	"CRM Call Log": "OPERATIONAL",
	"FCRM Note": "OPERATIONAL",
	"CRM Organization": "OPERATIONAL",
	# One person, two desks — a CRM contact becomes the customer helpdesk serves, so both roles hold it.
	"Contact": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_USER: (1, 1, 1, 0, 0, 0, 1),
		AGENT_MANAGER: (1, 1, 1, 1),
		AGENT: (1, 1, 1, 1),
	},
	# A rep saves and deletes their OWN list views — per-user state, not shared configuration.
	"CRM View Settings": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 1, 1, 1),
		SALES_USER: (1, 1, 1, 1),
	},
	# Master data and pipeline configuration a manager runs the business on.
	"CRM Picklist Value": "MASTER",
	"CRM Task Option": "MASTER",
	# The form builder's record: Automation Manager authors it; managers and reps read it to open and log a task form.
	"CRM Task Type": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		AUTOMATION_MANAGER: (1, 1, 1, 1),
		SALES_MANAGER: (1, 0, 0, 0),
		SALES_USER: (1, 0, 0, 0),
	},
	"CRM Task Section": "MASTER",
	"CRM Task Field": "MASTER",
	"CRM Lead Stage": "MASTER",
	"CRM Side Effect Option": "MASTER",
	"CRM Lead Status": "MASTER",
	"CRM Deal Status": "MASTER",
	"CRM Lead Source": "MASTER",
	"CRM Lost Reason": "MASTER",
	"CRM Industry": "MASTER",
	"CRM Territory": "MASTER",
	"CRM Product": "MASTER",
	"CRM Communication Status": "MASTER",
	"CRM Service Level Agreement": "MASTER",
	"CRM Fields Layout": "MASTER",
	# Carries `user` and `private` — a person's own dashboard; the Settings panel of that name edits FCRM Settings.
	"CRM Dashboard": "MASTER",
	# Stock ships this with no System Manager row at all; the bucket restores one.
	"CRM Holiday List": "MASTER",
	"CRM Doctor": "MASTER",
	"CRM Hospital": "MASTER",
	"CRM City": "MASTER",
	"CRM State": "MASTER",
	# The platform's own shape. A grain axis is a Link target on every lead, so read stays for everyone.
	# A manager curates the business shape in CRM Configuration: the bucket is derived and only the manager's row raised.
	"CRM Vertical": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 1, 1)},
	"CRM Group": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 1, 1)},
	"CRM Program": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 1, 1)},
	"CRM Grain": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 1, 1)},
	# A manager owns their own org chart: they place, re-parent and remove people. Derived from the bucket, never
	# a copy of its rows — the readers stay whatever PLATFORM_READ says they are.
	"CRM Sales Hierarchy": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 1, 1)},
	# The SPA loads these through a list resource (`data/script.js`), so a rep's read is load-bearing.
	"CRM Form Script": "PLATFORM_READ",
	# Brand/General/Home Actions — every session reads it on boot for branding, and a Sales Manager runs the CRM from it.
	"FCRM Settings": {**BUCKETS["PLATFORM_READ"], SALES_MANAGER: (1, 1, 0, 0)},
	# `update_quick_filters` INSERTS the first row per doctype, so the manager editing them needs create.
	"CRM Global Settings": "MASTER",
	# A user's OWN extension row — TelephonySettings.vue creates it, and that panel has no manager gate.
	"CRM Telephony Agent": "OPERATIONAL",
	# Credentials and site wiring; every runtime reader goes through db.get_value, which asks nothing.
	"ERPNext CRM Settings": "PLATFORM",
	# Grain scoping. A manager sets it on every person they add, so it rides with the invite rather than
	# waiting on an administrator. Tier 0 and deliberately opened — see TIER0_REVIEWED.
	"User Permission": {**BUCKETS["PLATFORM"], SALES_MANAGER: (1, 1, 1, 1)},
	# VAPT P1 IDOR — edit/delete only your OWN comment; create/read run elsewhere.
	"Comment": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		"Website Manager": (1, 1, 1, 1),  # preserve the stock grant (Custom DocPerm overrides stock)
		ALL: (0, 1, 0, 1, 1),
		# helpdesk v1.31 grants these two write/delete on every Comment; declared here so lockdown keeps them read+create.
		AGENT: (1, 0, 1, 0),
		AGENT_MANAGER: (1, 0, 1, 0),
	},
	# media_for gates on the CALL LOG, so the modal needs no role grant here.
	"CRM Call Media": "PLATFORM",
	# Frappe core, admin-only as shipped, and our own menus offer each to another role. SPA Settings shows Assignment Rules to a Sales Manager; helpdesk's ticket rotation is Agent Manager's.
	"Assignment Rule": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 1, 1, 1), AGENT_MANAGER: (1, 1, 1, 1)},
	# On the Automations / External Leads / Observability workspaces. A Call API node cannot publish until its Webhook exists, so that one is theirs to create; the rest are diagnostics.
	"Webhook": {SYSTEM_MANAGER: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
	"Webhook Request Log": {SYSTEM_MANAGER: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 0, 0, 0)},
	"Integration Request": {SYSTEM_MANAGER: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 0, 0, 0)},
	"Error Log": {SYSTEM_MANAGER: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 0, 0, 0)},
	# A rep's tool, not site wiring. DESK_USER keeps frappe's own any-staff read, which a rebuild would drop.
	"Email Template": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 1, 1, 1), DESK_USER: (1, 0, 0, 0)},
	# Code execution in the viewer's session — killed.
	"Custom HTML Block": "DENIED",
}

# Agent-only internal, no customer portal. Agent Manager is spelled out: helpdesk never grants it `Agent`.
_HELPDESK = {
	"HD Ticket": "HD_PORTAL",
	"HD Ticket Comment": "HD_WORK",
	"HD Ticket Activity": "HD_WORK",
	"HD Ticket Task": "HD_WORK",
	"HD Customer": "HD_WORK",
	"HD Article": "HD_KB",
	"HD Article Category": "HD_KB",
	"HD Article Feedback": "HD_PORTAL",
	"HD Ticket Type": "HD_PORTAL_CONFIG",
	"HD Ticket Source": "HD_CONFIG",
	"HD Ticket Sub Type": "HD_CONFIG",
	"HD Ticket Bucket": "HD_CONFIG",
	"HD Ticket Task Type": "HD_CONFIG",
	"HD Ticket Transition": "HD_CONFIG",
	"HD Ticket Internal Team": "HD_CONFIG",
	"HD Ticket Resolution Reason": "HD_CONFIG",
	"HD Ticket Routing": "HD_CONFIG",
	"HD Ticket Priority": "HD_PORTAL_CONFIG",
	"HD Ticket Status": "HD_PORTAL_CONFIG",
	"HD Ticket Template": "HD_PORTAL_CONFIG",
	"HD Ticket Feedback Option": "HD_PORTAL_CONFIG",
	"HD Team": "HD_CONFIG",
	"HD Service Level Agreement": "HD_CONFIG",
	"HD Service Holiday List": "HD_CONFIG",
	"HD Saved Reply": "HD_CONFIG",
	"HD Field Layout": "HD_CONFIG",
	"HD Agent": "HD_AGENT",
	"HD Agent Status": "HD_CONFIG",
	# A saved view is per-user state, so its owner deletes their own (same shape as CRM View Settings).
	"HD View": "HD_PORTAL",
	# An agent's own notification rows.
	"HD Notification": {SYSTEM_MANAGER: (1, 1, 1, 1), AGENT: (1, 1, 1, 0)},
	# An accepted invitation grants its roles with permissions ignored and they are checked only at insert, so only a System Manager edits one; managers add people on the User form.
	"User Invitation": "PLATFORM",
	# Branding, statuses, auto-close and ticket emails — no credentials; an Agent Manager runs the helpdesk from it, as helpdesk ships.
	"HD Settings": {SYSTEM_MANAGER: (1, 1, 1, 1), AGENT_MANAGER: (1, 1, 0, 0), AGENT: (1, 0, 0, 0)},
	# Credentials, executable scripts and the search dictionaries.
	"ERPNext HD Settings": "PLATFORM",
	"HD Form Script": "PLATFORM",
	"HD Stopword": "PLATFORM",
	"HD Synonyms": "PLATFORM",
	"HD Email Feedback": "PLATFORM",
	# frappe core's Website article, unrelated to the helpdesk KB (HD Article) and unused here.
	"Help Article": "DENIED",
}

# Capability doctypes, read-only — a `create` grant would bypass the send gate.
_WHATSAPP = {
	"WhatsApp Message": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		WHATSAPP_USER: (1, 0, 0, 0),
		WHATSAPP_ADMIN: (1, 0, 0, 0),
		AUTOMATION_MANAGER: (1, 0, 0, 0),
	},
	"WhatsApp Templates": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		WHATSAPP_USER: (1, 0, 0, 0),
		WHATSAPP_ADMIN: (1, 0, 0, 0),
		AUTOMATION_MANAGER: (1, 0, 0, 0),
	},
	"WhatsApp Account": {SYSTEM_MANAGER: (1, 1, 1, 1), WHATSAPP_ADMIN: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
	"WhatsApp Settings": {SYSTEM_MANAGER: (1, 1, 1, 1), WHATSAPP_ADMIN: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
}

# Internal handbook, login-only; stock ships the public docs-site surface we do not have.
_WIKI = {
	# What a reader touches: the page, and the space that lists it. Page content is read by db.get_value, which asks nothing.
	"Wiki Document": "WIKI_READ",
	"Wiki Space": "WIKI_READ",
	# Authoring. `create_overlay_revision` inserts with ignore_permissions, but the CR and its items insert checked.
	"Wiki Change Request": "WIKI",
	"Wiki Revision": "WIKI",
	"Wiki Revision Item": "WIKI",
	# Every access is `frappe.get_value` or an ignore_permissions insert, so a row here would be decoration.
	"Wiki Content Blob": "PLATFORM",
	"Wiki Merge Conflict": "PLATFORM",
	# Drops the stock All AND Guest write/create: an anonymous caller could create and edit ratings.
	"Wiki Feedback": {SYSTEM_MANAGER: (1, 1, 1, 1), WIKI_MANAGER: (1, 1, 1, 1), WIKI_USER: (0, 0, 1, 0)},
	# Site-wide config; head_html, javascript and the GitHub secrets sit at permlevel 1 (lockdown.FIELD_LEVELS).
	"Wiki Settings": {SYSTEM_MANAGER: (1, 1, 1, 1), WIKI_MANAGER: (1, 1, 0, 0)},
	# The v2 page flow, superseded by Wiki Document + Change Request; Wiki Page Patch shipped `All` rwcd.
	"Wiki Page": "DENIED",
	"Wiki Page Patch": "DENIED",
	"Wiki Page Revision": "DENIED",
	# The v2 importer and the GitHub mirror; neither is how this handbook is written.
	"Migrate To Wiki": "PLATFORM",
	"Wiki Git Sync Log": "PLATFORM",
	"Wiki GitHub Connection": "PLATFORM",
	"Wiki GitHub Webhook Log": "PLATFORM",
}

# Ours. Same lane as everything above: the JSON these carry is the install-time seed, this is the truth.
_TATVA = {
	# What an automation author configures.
	"CRM Intake Form": "AUTOMATION",
	"CRM Intake Settings": "AUTOMATION",
	"CRM Facebook App": "AUTOMATION",
	"CRM Meta Dataset": "AUTOMATION",
	"CRM Lead Provider": "AUTOMATION",
	# crm-app doctypes, but the same job and the same workspace (External Leads) as the tatva ones above.
	"Lead Sync Source": "AUTOMATION",
	"Facebook Lead Form": "AUTOMATION",
	"Facebook Page": "AUTOMATION",
	"Failed Lead Sync Log": "AUTOMATION_LOG",
	"CRM Lead Import": "AUTOMATION",
	"Tatva Smart Setup": "AUTOMATION",
	"CRM API Metric Settings": "AUTOMATION",
	"CRM Lead API Field": "AUTOMATION",
	"CRM Lead API Mapping": "AUTOMATION",
	"CRM Partner API Settings": "AUTOMATION",
	"CRM Tatva Automation": "AUTOMATION",
	"CRM Workflow": "AUTOMATION",
	"CRM Workflow Journey": "AUTOMATION",
	"CRM Workflow Node": "AUTOMATION",
	"CRM Workflow Signal": "AUTOMATION",
	"CRM Campaign Document": "AUTOMATION",
	# What an automation author reads; the four logs carry the tiles their workspaces render.
	"CRM Workflow Step Log": "AUTOMATION_LOG",
	"CRM Partner API Idempotency": "AUTOMATION_LOG",
	"CRM API Metric": "AUTOMATION_LOG",
	"CRM API Request Log": "AUTOMATION_LOG",
	"CRM Bulk Job": "AUTOMATION_LOG",
	"CRM Bulk Job Result": "AUTOMATION_LOG",
	# Credentials, keys and site wiring.
	"CRM Push Settings": "PLATFORM",
	"CRM Push Subscription": "PLATFORM",
	"CRM Payment": "PLATFORM",
	"CRM Maps Settings": "PLATFORM",
	# Nine rows naming the lead's sections, not wiring — admin-only refused every intake-form author who opened one.
	"CRM Lead Section": "PLATFORM_READ",
	"CRM Search Alias": "PLATFORM",
	# A rep BUILDS and SHARES these; `smartview/permissions.py` narrows write/share/delete to the owner, frappe's DocShare widens.
	"CRM Smart View": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		SALES_USER: (1, 1, 1, 1, 0, 0, 1),
	},
	"CRM Azure Storage Settings": "PLATFORM",
	"CRM File Scan Log": {**BUCKETS["PLATFORM"], SALES_MANAGER: (1, 0, 0, 0)},  # a manager reads the screening verdicts (authz allowlist), never edits them
	"Tatva Deploy Log": "PLATFORM",
	# Analytics: a System Manager tunes a job's row (code adds and removes rows); every fact is written only by its job, and the call ones hold phone numbers.
	"Tatva Analytics Control": {SYSTEM_MANAGER: (1, 1, 0, 0)},
	"Tatva Analytics Run Log": {SYSTEM_MANAGER: (1, 0, 0, 0)},
	"Tatva Call Fact": {SYSTEM_MANAGER: (1, 0, 0, 0)},
	"Tatva Call Summary": {SYSTEM_MANAGER: (1, 0, 0, 0)},
	# Team facts read as the records behind them: a Sales Manager and a Sales User read, the Sales Hierarchy and User Permissions narrow the rows.
	"Tatva Lead Allocation Fact": {SYSTEM_MANAGER: (1, 0, 0, 0), SALES_MANAGER: (1, 0, 0, 0), SALES_USER: (1, 0, 0, 0)},
	"Tatva Pool Backlog Summary": {SYSTEM_MANAGER: (1, 0, 0, 0), SALES_MANAGER: (1, 0, 0, 0), SALES_USER: (1, 0, 0, 0)},
	"Tatva Shift Activity Fact": {SYSTEM_MANAGER: (1, 0, 0, 0), SALES_MANAGER: (1, 0, 0, 0), SALES_USER: (1, 0, 0, 0)},
	"CRM File Screening Settings": "PLATFORM",
	"Tatva Platform Settings": "PLATFORM",
	# A record action's credentials, and what it made for a record: read only through api/record_actions.py, after the record's own permission.
	"Atlassian Settings": "AUTOMATION",
	"Tatva Record Action Link": "PLATFORM",
	"CRM Transcription Account": "PLATFORM",
	"CRM Dashboard Chart": "PLATFORM",
	"CRM Derived Field": "PLATFORM",
	"CRM Trusted Fetch Host": "PLATFORM",
	# The integration author's, as WhatsApp Account is; keys are Password fields, never sent to a browser.
	"CRM Telephony Account": {SYSTEM_MANAGER: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
	# DID-to-grain routing and call-capture rules, no secret — the automation author's; the account's keys stay PLATFORM.
	"CRM Telephony Routing": "AUTOMATION",
	"CRM Telephony Settings": "AUTOMATION",
	"CRM AI Voice Account": "PLATFORM",
	# Append-only or derived: read-only even for an admin, so PLATFORM would WIDEN them.
	"CRM Timeline Event": {SYSTEM_MANAGER: (1, 0, 0, 0)},
	"CRM Control Tower": {SYSTEM_MANAGER: (1, 0, 0, 0)},
	"CRM Workflow Version": {SYSTEM_MANAGER: (1, 0, 0, 0), AUTOMATION_MANAGER: (1, 0, 0, 0)},
	"CRM Task Type Version": {SYSTEM_MANAGER: (1, 0, 0, 0), AUTOMATION_MANAGER: (1, 0, 0, 0)},
	# WhatsApp is a capability, granted by its own roles — same shape as the upstream rows above.
	"CRM WhatsApp Routing": {SYSTEM_MANAGER: (1, 1, 1, 1), WHATSAPP_ADMIN: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
	"CRM WhatsApp Settings": {SYSTEM_MANAGER: (1, 1, 1, 1), WHATSAPP_ADMIN: (1, 1, 1, 1), AUTOMATION_MANAGER: (1, 1, 1, 1)},
	# Who takes leads when: a pool member's shift is a curated master; leave is a manager's record, no rep row.
	"Tatva Work Shift": "MASTER",
	# Every assignment rule reads leave, tickets included, so the managers who run reps and those who run agents both keep it.
	"Tatva User Leave": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 1, 1, 1), AGENT_MANAGER: (1, 1, 1, 1)},
	# Append-only, never written after insert: a rep reads and adds their own rows, a manager adds anyone's, only an admin deletes; the system writes Away rows.
	"Tatva Activity Log": {
		SYSTEM_MANAGER: (1, 0, 1, 1),
		SALES_MANAGER: (1, 0, 1, 0),
		AGENT_MANAGER: (1, 0, 1, 0),
		SALES_USER: (1, 0, 1, 0, 1),
		AGENT: (1, 0, 1, 0, 1),
	},
	# The compliance trail; Insights enforces DocPerm, so the manager's read is load-bearing.
	"CRM Visit Audit": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 1, 1, 1)},
	# A leaver's handover is its own audit: the managers who run it never delete it.
	"Tatva User Separation": {SYSTEM_MANAGER: (1, 1, 1, 1), SALES_MANAGER: (1, 1, 1, 0), AGENT_MANAGER: (1, 1, 1, 0)},
}

# Internal staff training. Course Chapter, LMS Assignment, LMS Live Class and LMS Question are not here: LMS's own matrix, with its permlevel-1 rows, governs them.
_LMS = {
	"Course Evaluator": {
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"Course Lesson": {COURSE_CREATOR: (1, 1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"Function": "DENIED",
	"Industry": "DENIED",
	"Job Opportunity": "DENIED",
	"LMS Assignment Submission": {
		LMS_STUDENT: (1, 1, 1, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Badge": {MODERATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Badge Assignment": {
		LMS_STUDENT: (1, 0, 0, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Batch": {LMS_STUDENT: (1, 0, 0, 0), BATCH_EVALUATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Batch Enrollment": {
		LMS_STUDENT: (1, 0, 0, 0, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Batch Feedback": {
		LMS_STUDENT: (1, 1, 1, 0, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	# The taxonomy is site shape, curated by the LMS manager — an author picks a category, they do not coin one.
	"LMS Category": {
		MODERATOR: (1, 1, 1, 1),
		COURSE_CREATOR: (1, 0, 0, 0),
		BATCH_EVALUATOR: (1, 0, 0, 0),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Certificate": {
		LMS_STUDENT: (1, 0, 0, 0),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Certificate Evaluation": {BATCH_EVALUATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Certificate Request": {
		LMS_STUDENT: (1, 0, 0, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Coupon": "DENIED",
	"LMS Course": {COURSE_CREATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Course Interest": "DENIED",
	"LMS Course Mentor Mapping": "DENIED",
	"LMS Course Progress": {
		LMS_STUDENT: (1, 0, 0, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Course Review": {
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Enrollment": {
		LMS_STUDENT: (1, 0, 0, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 0),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Google Meet Settings": {BATCH_EVALUATOR: (1, 1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Job Application": "DENIED",
	"LMS Lesson Note": {
		LMS_STUDENT: (1, 1, 1, 1, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Live Class Participant": {BATCH_EVALUATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Payment": "DENIED",
	"LMS Program": {LMS_STUDENT: (1, 0, 0, 0), COURSE_CREATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Programming Exercise": {
		LMS_STUDENT: (1, 0, 0, 0),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Programming Exercise Submission": {
		LMS_STUDENT: (1, 1, 1, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Quiz": {
		LMS_STUDENT: (1, 0, 0, 0),
		COURSE_CREATOR: (1, 1, 1, 1),
		BATCH_EVALUATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Quiz Submission": {LMS_STUDENT: (1, 0, 0, 0, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	# The LMS manager's own settings, badges, sources and timetables, as lms ships them; Zoom Settings holds a client secret and stays platform.
	"LMS Settings": {MODERATOR: (1, 1, 0, 0), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Source": {LMS_STUDENT: (1, 0, 0, 0), MODERATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Timetable Template": {MODERATOR: (1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"LMS Video Watch Duration": {
		LMS_STUDENT: (1, 1, 1, 0, 1),
		COURSE_CREATOR: (1, 1, 1, 1),
		SYSTEM_MANAGER: (1, 1, 1, 1)
	},
	"LMS Zoom Settings": {BATCH_EVALUATOR: (1, 1, 1, 1, 1), SYSTEM_MANAGER: (1, 1, 1, 1)},
	"User Skill": "DENIED",
	"Zoom Settings": "PLATFORM",
}

# BI over the site DB itself: no read on a doctype and its table resolves to `filter(False)`, not an error.
_INSIGHTS = {
	# Every Insights role shares a workbook with colleagues, and that share carries its queries, charts and dashboards with it.
	"Insights Workbook": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_USER: (1, 1, 1, 1, 0, 0, 1),
	},
	# `share` here is insights' own gate on `update_access`, which shares one dashboard or chart outside its workbook and publishes it to the internet.
	"Insights Dashboard v3": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_USER: (1, 1, 1, 1),
	},
	"Insights Chart v3": {
		SYSTEM_MANAGER: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_ADMIN: (1, 1, 1, 1, 0, 0, 1),
		INSIGHTS_USER: (1, 1, 1, 1),
	},
	"Insights Query v3": "INSIGHTS_BUILD",
	# A workbook's sidebar label (title, order, expanded); insights does not row-scope it, and it holds no data.
	"Insights Folder": "INSIGHTS_BUILD",
	# The data a builder queries; admins connect sources, and the team's resource permissions narrow WHICH rows each user reads.
	"Insights Table v3": "INSIGHTS_READ",
	"Insights Table Link v3": "INSIGHTS_READ",
	"Insights Data Source v3": "INSIGHTS_READ",
	# The team roster itself: an author curates it, a consumer reads their own membership.
	"Insights Team": "INSIGHTS_READ",
	# An alert runs as its author (`permission_user`) and insights row-scopes it to that author, so every Insights role builds its own.
	"Insights Alert": "INSIGHTS_BUILD",
	# Append-only trail of what ran.
	"Insights Query Execution Log": {SYSTEM_MANAGER: (1, 1, 1, 1), INSIGHTS_ADMIN: (1, 0, 0, 0)},
	# Every page loads this Single (AppSidebar reads `enable_data_store`), so a consumer's read is load-bearing.
	"Insights Settings": {
		SYSTEM_MANAGER: (1, 1, 1, 1),
		INSIGHTS_ADMIN: (1, 1, 0, 0),
		INSIGHTS_USER: (1, 0, 0, 0),
	},
	# Loading a spreadsheet into a new table is a platform act, not an authoring one.
	"Insights Table Import": "PLATFORM",
	"Insights Table Import Job": "PLATFORM",
	"Insights Table Import Log": "PLATFORM",
	# Grants the Insights User role to a colleague; `insights_invitation` refuses any address that has no login here, so no login is ever minted.
	"Insights User Invitation": "INSIGHTS",
	# v2. The v3 SPA reads none of these, and denying them closes the old `public_key` surface in api/public.py.
	"Insights Query": "DENIED",
	"Insights Chart": "DENIED",
	"Insights Dashboard": "DENIED",
	"Insights Table": "DENIED",
	"Insights Data Source": "DENIED",
	"Insights Notebook": "DENIED",
	"Insights Notebook Page": "DENIED",
	"Insights Query Chart": "DENIED",
	"Insights Query Reference": "DENIED",
	"Insights Query Result": "DENIED",
}

OPEN = {**_CRM_CORE, **_TATVA, **_HELPDESK, **_WHATSAPP, **_WIKI, **_INSIGHTS, **_LMS, **_PLATFORM_USER}

# Tail rights that ride any role which reads: `email` for communication.email.make, `export` for can_export.
EXTRA_PTYPES = {
	"CRM Lead": ("email", "export", "print"),
	"CRM Deal": ("email", "export"),
	"CRM Task": ("export", "print"),
	"CRM Call Log": ("export",),
	"FCRM Note": ("export",),
	"CRM Organization": ("export",),
	"Contact": ("export",),
	# Insights' Download button checks `export` on the query; every Insights role that reads a query may download its rows.
	"Insights Query v3": ("export",),
	# A right given as {right: roles} rides only those readers: helpdesk records export for the staff who work support, never a portal customer.
	"HD Ticket": {"export": (SYSTEM_MANAGER, AGENT_MANAGER, AGENT)},
	"HD Ticket Comment": {"export": (SYSTEM_MANAGER, AGENT_MANAGER, AGENT)},
	"HD Ticket Activity": {"export": (SYSTEM_MANAGER, AGENT_MANAGER, AGENT)},
	"HD Customer": {"export": (SYSTEM_MANAGER, AGENT_MANAGER, AGENT)},
}


def extra_ptypes_for(doctype):
	"""The tail rights this doctype grants on top of r/w/c/d — empty for everything not named above."""
	return EXTRA_PTYPES.get(doctype, ())


def bucket_for(doctype):
	"""The bucket name this doctype resolves to, or None when OPEN gives it explicit rows."""
	entry = OPEN.get(doctype, DEFAULT_BUCKET)
	return entry if isinstance(entry, str) else None


def rows_for(doctype):
	"""The `{role: tuple}` this doctype must be rebuilt to — THE one reader of OPEN.

	A doctype absent from OPEN resolves to DEFAULT_BUCKET, which is how the inversion is expressed:
	the caller asks about any doctype and always gets an answer, and that answer is closed."""
	entry = OPEN.get(doctype, DEFAULT_BUCKET)
	return dict(BUCKETS[entry]) if isinstance(entry, str) else dict(entry)


def is_declared(doctype):
	"""Has a human deliberately opened this doctype? False means it resolves to DENIED by default."""
	return doctype in OPEN


def grants_all_write(rows):
	"""Does this row set hand `All`/`Guest` a non-if_owner write? That is the breach shape (POLICY §5).

	An if_owner grant is own-records-only and sanctioned; only an unscoped one opens every row."""
	for role, perms in rows.items():
		if role not in (ALL, "Guest"):
			continue
		write, create, delete = perms[1], perms[2], perms[3]
		if_owner = perms[4] if len(perms) > 4 else 0
		if (write or create or delete) and not if_owner:
			return True
	return False
