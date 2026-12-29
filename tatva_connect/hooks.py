from tatva_connect.access import ledger as access_ledger
from tatva_connect.notifications import types as notification_types
from tatva_connect.whatsapp import roles as whatsapp_roles
from tatva_connect.workflow_engine import thresholds as workflow_thresholds

app_name = "tatva_connect"
app_title = "Tatva Connect"
app_publisher = "TatvaCare"
app_description = "Backend for TatvaCare CRM — doctypes, APIs, integrations, and business logic. Part of TatvaCare One."
app_email = "pareekshith.bompally@tatvacare.in"
app_license = "AGPLv3"

# App logo (desk switcher header + /apps tile); ships as a committed asset, republished by `bench build` each deploy.
app_logo_url = "/assets/tatva_connect/images/tatva-connect.png"

# An app's manager adds colleagues with that app's roles (frappe's own invitation + User form); read as a union by access/user_admin.py.
user_invitation = {"allowed_roles": {role: list(grants) for role, grants in access_ledger.USER_ADMINS.items()}}

# The one Tatva Connect app: its dock (dock/tatva_connect) lists every space. The route is a desk page that lands on the first one the person can open, as the desk does.
add_to_apps_screen = [
	{
		"name": "tatva_connect",
		"title": "Tatva Connect",
		"logo": "/assets/tatva_connect/images/tatva-connect.png",
		"route": "/desk/tatva-connect",
		"has_permission": "tatva_connect.api.apps.check_app_permission",
	}
]

# Internal modules ship no navigation; each opens in the desks that list its doctypes, home desk first. Intake stays out: its forms' tables are made at runtime.
code_only_modules = {
	"Taxonomy": ["CRM Setup"],
	"Lead": ["CRM Reports", "External Leads"],
	"Tasks": ["CRM Setup"],
	"Partner API": ["External Leads"],
	"WhatsApp": ["Communications"],
	"Telephony": ["Communications"],
	"Storage": ["Infrastructure", "Communications"],
	"Location": ["Infrastructure", "CRM Setup"],
	"Activity": ["CRM Reports"],
	"Notifications": ["Communications"],
	"Smartview": ["Infrastructure"],
	"Lead Import": ["Data Tools", "External Leads"],
	"Search": ["Infrastructure"],
	"Voice": ["Communications"],
	"MCP": ["Infrastructure"],
}

# WhatsApp channel — route frappe_whatsapp through the account's own channel adapter (never Meta): Message sends, Notification sends, Templates neutralise Meta create/edit/fetch.
override_doctype_class = {
	# A Notification rule's email and bell stay quiet for work a batch that ticked Don't Notify Assignees covers (notifications/batch.py).
	"Notification": "tatva_connect.notifications.notification_rule.QuietNotification",
	# A notice's email waits for the end of its recipient's quiet hours (notifications/quiet_hours.py).
	"Notification Log": "tatva_connect.notifications.quiet_hours.QuietNotificationLog",
	"WhatsApp Message": "tatva_connect.whatsapp.message.ChannelWhatsAppMessage",
	"WhatsApp Notification": "tatva_connect.whatsapp.notification.ChannelWhatsAppNotification",
	"WhatsApp Templates": "tatva_connect.whatsapp.templates.ChannelWhatsAppTemplates",
	# Read offloaded file bytes from Azure Blob; no-op for local files and when the storage kill-switch is off.
	"File": "tatva_connect.storage.file_override.FileOverride",
	# Grain-gate CRM Lead assignment: a grain-tagged rule fires only on a matching-grain lead; stock otherwise.
	"Assignment Rule": "tatva_connect.lead.assignment_rule.TatvaAssignmentRule",
	# The crm SPA's own dashboard, carrying the role/cards custom fields — one dashboard doctype, not a second beside it.
	"CRM Dashboard": "tatva_connect.dashboard.overrides.CRMDashboardOverride",
	# One extension per account on a rep, and one rep per extension on an account.
	"CRM Telephony Agent": "tatva_connect.telephony.agent.TatvaTelephonyAgent",
	# Every app's invitation goes only to a Tatva Platform Settings domain, through one contract (access/invitations.py).
	"User Invitation": "tatva_connect.access.invitations.TatvaUserInvitation",
	"CRM Invitation": "tatva_connect.access.invitations.TatvaCRMInvitation",
	# An Insights invite may only reach an existing enabled login; upstream mints a User for ANY address and logs it in from the link.
	"Insights User Invitation": "tatva_connect.access.insights_invitation.TatvaInsightsUserInvitation",
	# The dashboard preview written with its bytes at insert (upstream's empty File never offloads), and a public dashboard's filter values reachable by a guest (insights #1422, drop on upgrade).
	"Insights Dashboard v3": "tatva_connect.access.insights_dashboard.TatvaInsightsDashboardv3",
	# Facebook discovery/crawl through our Graph layer: Meta's reason surfaces, no silent empty, no token in logs.
	"Lead Sync Source": "tatva_connect.lead_sync.source.TatvaLeadSyncSource",
	# A question maps to a catalog field_key, checked against the form's contract; upstream compares bare fieldnames and throws on every edit.
	"Facebook Lead Form": "tatva_connect.lead_sync.form.TatvaFacebookLeadForm",
	# A retry re-fetches the lead from Meta and folds it through the contract; upstream replays a payload we no longer keep, through a class that reads no grain.
	"Failed Lead Sync Log": "tatva_connect.lead_sync.failure_log.TatvaFailedLeadSyncLog",
	# A gated partner may raise a ticket for the contact it names; stock refuses any non-agent naming one.
	"HD Ticket": "tatva_connect.helpdesk.ticket.TatvaHDTicket",
	# A team save keeps a Credit Weighted rule's members in step, with each one's weight, cap, pause and shift; stock otherwise.
	"HD Team": "tatva_connect.helpdesk.team.TatvaHDTeam",
	# Webhook ingress: derive the indexed token digest and refuse a config that would reject every
	# call. Auth is infrastructure, never a toggleable automation, so it is bound here rather than
	# in doc_events. CRM Telephony Account gets the same two calls from its own controller.
	"WhatsApp Account": "tatva_connect.whatsapp.account.ChannelWhatsAppAccount",
	# `OAuth Client` redirect-URI normalisation archived in .archive/oauth-client-redirect-delimiter-2026-09-29: frappe's own delimiter stands.
	# Mask secrets on every Error Log row, whichever app wrote it: frappe's own make_request logs the
	# failing URL before our handler runs. Infrastructure, never a toggleable automation, hence bound here.
	"Error Log": "tatva_connect.observability.error_log.MaskedErrorLog",
	# Audit Aug'26 F8 (IDOR): `member` names the SUBJECT and arrives from the request, while if_owner only guards the row the forger already owns. A controller, not a doc_event, because lms's own before_insert validates duplicates and eligibility against `member` and every hook lands after it (document.py:1580).
	"LMS Enrollment": "tatva_connect.access.lms_enrollment.TatvaLMSEnrollment",
	# A new batch names its creator as instructor, the line LMS Course already has and LMS Batch does not.
	"LMS Batch": "tatva_connect.access.lms_batch.TatvaLMSBatch",
	# The five listing declarations are ours, so they live here: get_controller is the ONE function the list payload, the saved-view seeder and the rep pickers all already call.
	"CRM Lead": "tatva_connect.list_engine.columns.TatvaCRMLead",
	"CRM Task": "tatva_connect.list_engine.columns.TatvaCRMTask",
	"CRM Call Log": "tatva_connect.list_engine.columns.TatvaCRMCallLog",
	"FCRM Note": "tatva_connect.list_engine.columns.TatvaFCRMNote",
	"CRM Deal": "tatva_connect.list_engine.columns.TatvaCRMDeal",
	# A profile link reaches the DOM as an href, so its scheme is judged at write time; infrastructure, never a toggleable automation, hence bound here.
	"User": "tatva_connect.access.user_links.TatvaUser",
}

# Rewire frappe_whatsapp's "Sync templates" endpoint to pull from the account's provider (read-only mirror), not Meta — for the desk button and any caller.
override_whitelisted_methods = {
	# Guest doorman over frappe's upload endpoint; BOTH spellings frappe resolves to the same function (dotted via get_attr, bare via globals()) — the web form posts each in one submission.
	"upload_file": "tatva_connect.intake.guards.upload_file",
	"frappe.handler.upload_file": "tatva_connect.intake.guards.upload_file",
	# Intake's submit limits ride the web-form submit itself, then run whichever submit it replaced (payments forks it).
	"frappe.website.doctype.web_form.web_form.accept": "tatva_connect.intake.guards.accept",
	"frappe_whatsapp.frappe_whatsapp.doctype.whatsapp_templates.whatsapp_templates.fetch": "tatva_connect.whatsapp.templates_sync.sync_templates",
	# The CRM bell reads frappe's Notification Log through frappe's own API; the old reroute is in .archive/notifications-tray-2026-10-31.
	# The call UI calls tatva_connect.telephony.bridge.make_a_call directly, so crm's Exotel alias is gone; this one stays for the recording player.
	"crm.fcrm.doctype.crm_call_log.crm_call_log.get_call_log": "tatva_connect.telephony.bridge.get_call_log",
	# Mirror LSQ: surface Task created/closed in the Lead/Deal activity timeline (native omits it); derived on read, nothing stored.
	"crm.api.activities.get_activities": "tatva_connect.api.activities.get_activities",
	# The dashboard a ROLE is shown, not the one a person authored: declared cards through one gated get_list door.
	"crm.api.dashboard.get_dashboard": "tatva_connect.dashboard.api.get_dashboard",
	# Attach the standard _link_titles map so list/Kanban cells show a Link's clean title (its
	# doctype title_field) instead of the composite :: PK. Generic; delegates to native get_data.
	"crm.api.doc.get_data": "tatva_connect.api.list_link_titles.get_data",
	# Honour frappe's own `max_report_rows`, which frappe declares in System Settings and enforces nowhere on the server.
	"frappe.desk.reportview.export_query": "tatva_connect.api.list_export.export_query",
	# The CRM Task list lenses resolve through CRM Task.default_list_data() so no slot or operational column reaches a rep picker; every other doctype delegates to native untouched.
	"crm.api.doc.get_filterable_fields": "tatva_connect.api.task_lenses.get_filterable_fields",
	"crm.api.doc.get_group_by_fields": "tatva_connect.api.task_lenses.get_group_by_fields",
	"crm.api.doc.sort_options": "tatva_connect.api.task_lenses.sort_options",
	# The fifth field menu; it reads doctype meta directly, so a derived field reaches it only through here — at the position the rep's stored choice gives it, never appended.
	"crm.api.doc.get_quick_filters": "tatva_connect.api.task_lenses.get_quick_filters",
	# Choosing that field records the choice natively but writes no in_standard_filter Property Setter — there is no DocField for one to describe.
	"crm.api.doc.update_quick_filters": "tatva_connect.api.task_lenses.update_quick_filters",
	# The vite door to the boot bag; the rendered-page door is `update_website_context` below. A rep's field menus are cached with no expiry, so the declaration version is what retires them when an operator authors a field.
	"crm.www.crm.get_context_for_dev": "tatva_connect.api.boot.get_context_for_dev",
	# Agent Manager is a helpdesk role, not a site administrator — native hands out System Manager with it.
	"helpdesk.helpdesk.doctype.hd_agent.hd_agent.update_agent_role": "tatva_connect.access.helpdesk_roles.update_agent_role",
	# A contact made from the helpdesk is found first by phone or email, so one person is never two contacts.
	"helpdesk.api.contact.create_contact": "tatva_connect.helpdesk.contact.create_contact",
	# An edited phone is read as the stored form first, so an agent types `98765…` without a `+country code`.
	"helpdesk.api.contact.edit_contact": "tatva_connect.helpdesk.contact.edit_contact",
	# The helpdesk contacts list filters by name, mobile and email as well as the ID stock offers alone.
	"helpdesk.api.doc.get_quick_filters": "tatva_connect.helpdesk.contact.get_quick_filters",
	# A Helpdesk list cell and group header show a grain-keyed master by its label, as the CRM list does.
	"helpdesk.api.doc.get_list_data": "tatva_connect.helpdesk.lists.get_list_data",
	"helpdesk.api.doc.get_filterable_fields": "tatva_connect.helpdesk.lists.get_filterable_fields",
	# An open ticket gets the Field Dependency scripts stock serves only to the new-ticket page, so its side panel narrows fields too.
	"helpdesk.helpdesk.doctype.hd_ticket.api.get_ticket_customizations": "tatva_connect.helpdesk.customizations.get_ticket_customizations",
	# Saving a kanban board grouped by a derived field: native resolves its columns through frappe.get_meta, which has never heard of one; a real column_field reaches native untouched.
	"crm.fcrm.doctype.crm_view_settings.crm_view_settings.create": "tatva_connect.list_engine.views.create",
	"crm.fcrm.doctype.crm_view_settings.crm_view_settings.create_or_update_standard_view": "tatva_connect.list_engine.views.create_or_update_standard_view",
	"crm.fcrm.doctype.crm_view_settings.crm_view_settings.fetch_and_update_kanban_columns": "tatva_connect.list_engine.views.fetch_and_update_kanban_columns",
	# VAPT hardening — native crm methods that BYPASS the permission engine; intercept -> has_permission gate -> delegate to the unchanged native fn (no crm fork).
	"crm.api.doc.get_assigned_users": "tatva_connect.access.native_guards.get_assigned_users",
	# A removal from the lead page is silent and takes the share with it, as every other removal does.
	"crm.api.doc.remove_assignments": "tatva_connect.access.native_guards.remove_assignments",
	"crm.api.doc.get_linked_docs_of_document": "tatva_connect.access.native_guards.get_linked_docs_of_document",
	"crm.integrations.api.add_task_to_call_log": "tatva_connect.access.native_guards.add_task_to_call_log",
	"crm.integrations.api.add_note_to_call_log": "tatva_connect.access.native_guards.add_note_to_call_log",
	"crm.integrations.api.get_recording_url": "tatva_connect.access.native_guards.get_recording_url",
	"crm.integrations.api.set_default_calling_medium": "tatva_connect.access.native_guards.set_default_calling_medium",
	"crm.integrations.api.get_contact_by_phone_number": "tatva_connect.access.native_guards.get_contact_by_phone_number",
	"crm.integrations.api.get_contact_lead_or_deal_from_number": "tatva_connect.access.native_guards.get_contact_lead_or_deal_from_number",
	"crm.fcrm.doctype.crm_deal.crm_deal.create_deal": "tatva_connect.access.native_guards.create_deal",
	"crm.fcrm.doctype.crm_deal.api.get_deal_contacts": "tatva_connect.access.native_guards.get_deal_contacts",
	"crm.api.whatsapp.get_whatsapp_messages": "tatva_connect.access.native_guards.get_whatsapp_messages",
	"crm.api.assignment_rule.get_assignment_rules_list": "tatva_connect.access.native_guards.get_assignment_rules_list",
	"crm.api.views.get_views": "tatva_connect.access.native_guards.get_views",
	# VAPT hardening — Helpdesk (agent-only internal): the KB stats endpoint bypasses the engine (S.7).
	"helpdesk.api.article.get_article_stats": "tatva_connect.access.native_guards.get_article_stats",
	# Every change request in any space, from get_all with no gate (page-history and insights v2 upload guards archived in .archive/2026-12-23-upstream-removed-endpoints).
	"wiki.frappe_wiki.doctype.wiki_change_request.wiki_change_request.list_change_requests": "tatva_connect.access.native_guards.list_change_requests",
	# Insights spreadsheet import is off: client-named tables overwrite each other and the upload leaves a File nothing owns. The file layer is untouched.
	"insights.api.get_file_data": "tatva_connect.access.insights_uploads.get_file_data",
	"insights.api.import_csv_data": "tatva_connect.access.insights_uploads.import_csv_data",
	# A dashboard preview kept in Azure has a `?` in its URL, where the native endpoint cuts it.
	"insights.api.view.get_dashboard_preview": "tatva_connect.access.insights_dashboard.get_dashboard_preview",
	# VAPT hardening — LMS (internal training, Mode 2): allow_guest + engine-bypass catalog reads; the
	# wrapper NARROWS a non-privileged caller to what they are IN (access/lms_visibility.py) and strips
	# the creator email from job details. Can't be locked via DocPerm (methods bypass the engine).
	"lms.lms.utils.get_courses": "tatva_connect.access.native_guards.get_courses",
	# Home 'my courses' falls back to featured/popular (ALL published) when the caller has none — scope it to membership so home matches the Courses list.
	"lms.lms.api.get_my_courses": "tatva_connect.access.native_guards.get_my_courses",
	# Same fallback: home 'my batches' -> get_upcoming_batches (ALL published) when the caller has none — scope to membership.
	"lms.lms.api.get_my_batches": "tatva_connect.access.native_guards.get_my_batches",
	"lms.lms.utils.get_batches": "tatva_connect.access.native_guards.get_batches",
	"lms.lms.utils.get_programs": "tatva_connect.access.native_guards.get_programs",
	# The DETAIL half of the same rule: native shows a published batch/program to anyone, the list does not.
	"lms.lms.utils.get_batch_details": "tatva_connect.access.native_guards.get_batch_details",
	"lms.lms.utils.get_batch_courses": "tatva_connect.access.native_guards.get_batch_courses",
	"lms.lms.utils.get_program_details": "tatva_connect.access.native_guards.get_program_details",
	"lms.lms.api.get_job_details": "tatva_connect.access.native_guards.get_job_details",
	# VAPT Aug'26: the certified-participant directory is cross-member PII (name/username/avatar/open_to) readable by any login; internal training staff only.
	"lms.lms.api.get_certified_participants": "tatva_connect.access.native_guards.get_certified_participants",
	# Audit Aug'26 F2: get_reviews has NO gate of any kind and returns each reviewer's name and avatar.
	"lms.lms.utils.get_reviews": "tatva_connect.access.native_guards.get_reviews",
	# Audit Aug'26 F3: the outline of any course was readable by any login. The guard also carries the
	# upstream-race shim (learning/outline.py) that recovers a missing course from the Referer.
	"lms.lms.utils.get_course_outline": "tatva_connect.access.native_guards.get_course_outline",
	# Audit Aug'26 F6: check_answer is the one quiz endpoint that never asks can_access_quiz, so the key
	# was walkable option-by-option; the guard adds course membership AND "you are taking it right now".
	"lms.lms.doctype.lms_quiz.lms_quiz.check_answer": "tatva_connect.access.native_guards.check_answer",
	# The lesson editor drops any block type it cannot represent, so an embed must never be STORED — the reader is served one instead, the way get_lesson already rewrites private media URLs.
	"lms.lms.utils.get_lesson": "tatva_connect.learning.embeds.get_lesson",
	# VAPT Jul — quiz assessment integrity: submit_quiz gets an atomic single-attempt guard (N2 race) +
	# a best-effort server-side timer (N6); get_quiz_with_questions stamps the open time the timer reads.
	"lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz": "tatva_connect.access.native_guards.submit_quiz",
	"lms.lms.utils.get_quiz_with_questions": "tatva_connect.access.native_guards.get_quiz_with_questions",
	# lms gates user administration on `Moderator`, its staff test rather than an admin tier — these five are platform.
	"lms.lms.api.save_role": "tatva_connect.access.native_guards.save_role",
	"lms.lms.api.delete_member": "tatva_connect.access.native_guards.delete_member",
	"lms.lms.api.get_members": "tatva_connect.access.native_guards.get_members",
	"lms.lms.api.update_sidebar_item": "tatva_connect.access.native_guards.update_sidebar_item",
	"lms.lms.api.delete_sidebar_item": "tatva_connect.access.native_guards.delete_sidebar_item",
	# An account is made by one tier, whichever app asks: an accepted invitation (helpdesk invites agents this way) inserts a User with permissions ignored.
	"frappe.core.api.user_invitation.invite_by_email": "tatva_connect.access.native_guards.invite_by_email",
	"crm.api.invite_by_email": "tatva_connect.access.native_guards.crm_invite_by_email",
	# `contact.invite_user` names no role at all — read on the Contact was the whole gate, so any rep or agent could mint a Website User.
	"frappe.contacts.doctype.contact.contact.invite_user": "tatva_connect.access.native_guards.invite_user",
	# Granting and revoking a role is the same tier as creating the account it rides on.
	"crm.api.user.update_user_role": "tatva_connect.access.native_guards.update_user_role",
	"crm.api.user.remove_crm_roles_from_user": "tatva_connect.access.native_guards.remove_crm_roles_from_user",
	# A CRM Task Type carrying disable_bulk_complete refuses the list's bulk complete AT THE ENTRY POINT — core's _bulk_action swallows a per-doc validate throw into `failed` and the rep still sees success.
	"frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs": "tatva_connect.tasks.tasks.submit_cancel_or_update_docs",
	# Grain is an entitlement, not a free pick: the Create Lead form hides its three axis fields server-side (GrainSelect stamps them) and hides a section left with nothing visible.
	"crm.fcrm.doctype.crm_fields_layout.crm_fields_layout.get_fields_layout": "tatva_connect.lead.quick_entry.get_fields_layout",
	"crm.fcrm.doctype.crm_fields_layout.crm_fields_layout.save_fields_layout": "tatva_connect.lead.quick_entry.save_fields_layout",
}

# Smart Views — the grain surface; read-only whitelisted endpoints AND the same permission_query_conditions into every list+count (fail-closed), reading the live CRM Lead API Field catalog.

# Child doctypes have no native list scoping (crm scopes only Lead/Deal); mirror each child's parent Lead/Deal visibility onto lists + single-doc reads. Policy lives once in access/visibility.py.
permission_query_conditions = {
	"CRM Task": "tatva_connect.tasks.permissions.get_task_permission_query_conditions",
	"CRM Call Log": "tatva_connect.telephony.permissions.get_call_log_permission_query_conditions",
	"FCRM Note": "tatva_connect.notes.permissions.get_note_permission_query_conditions",
	"WhatsApp Message": "tatva_connect.whatsapp.permissions.get_whatsapp_message_permission_query_conditions",
	# Picklist Engine: clamp any generic list read of CRM Picklist Value to the caller's entitled grains, so get_list can't bypass the scoped picklist_query.
	"CRM Picklist Value": "tatva_connect.access.picklist.get_picklist_value_permission_query_conditions",
	# A colleague is not a customer: frappe makes one Contact per User, so this hides the staff ones (linked User is a System User) from the CRM list, the Convert picker and Helpdesk's contact search at once.
	"Contact": "tatva_connect.access.contact_scope.get_contact_permission_query_conditions",
	# The Definition is scoped by the grain it DECLARES, not through a parent lead — it has none. Who may see a workflow is a different question from whose leads it acts on; the engine reads workflows with get_all and is untouched by this.
	"CRM Workflow": "tatva_connect.workflow_engine.permissions.get_workflow_permission_query_conditions",
	"CRM Workflow Journey": "tatva_connect.workflow_engine.permissions.get_journey_permission_query_conditions",
	"CRM Workflow Signal": "tatva_connect.workflow_engine.permissions.get_signal_permission_query_conditions",
	"CRM Workflow Step Log": "tatva_connect.workflow_engine.permissions.get_step_log_permission_query_conditions",
	"CRM Workflow Version": "tatva_connect.workflow_engine.permissions.get_version_permission_query_conditions",
	"CRM Workflow Node": "tatva_connect.workflow_engine.permissions.get_node_permission_query_conditions",
	# Smart Views: restrictive backstop — the SAME predicate the SPA endpoints grant through (smartview/permissions.py), so Desk can never see more than the app door.
	"CRM Smart View": "tatva_connect.smartview.permissions.get_smart_view_permission_query_conditions",
	# A ticket's task is listed exactly when its ticket is, by helpdesk's own ticket rule.
	"HD Ticket Task": "tatva_connect.helpdesk.tasks.get_task_permission_query_conditions",
	# LMS (audit Aug'26 F1/F4/F5/F7/F9): internal training is membership-scoped, never `published`. These
	# three ALSO close the child-table reads — frappe resolves a Batch Course / LMS Program Member /
	# LMS Program Course list against the PARENT and applies the parent's conditions (database/query.py:275,
	# 1547-1558) — and the quiz COUNT, which wraps the same filtered subquery (desk/reportview.py:70).
	"LMS Batch": "tatva_connect.access.lms_permissions.get_batch_permission_query_conditions",
	"LMS Program": "tatva_connect.access.lms_permissions.get_program_permission_query_conditions",
	"LMS Quiz": "tatva_connect.access.lms_permissions.get_quiz_permission_query_conditions",
	# Analytics facts about a person follow crm's Sales Hierarchy on that person, as their leads do (access/visibility.py `Team`).
	"Tatva Lead Allocation Fact": "tatva_connect.tatva_analytics.permissions.get_lead_allocation_permission_query_conditions",
	"Tatva Shift Activity Fact": "tatva_connect.tatva_analytics.permissions.get_shift_activity_permission_query_conditions",
}
has_permission = {
	"CRM Task": "tatva_connect.tasks.permissions.has_task_permission",
	"CRM Call Log": "tatva_connect.telephony.permissions.has_call_log_permission",
	"CRM Workflow": "tatva_connect.workflow_engine.permissions.has_workflow_permission",
	"CRM Workflow Journey": "tatva_connect.workflow_engine.permissions.has_journey_permission",
	"CRM Workflow Signal": "tatva_connect.workflow_engine.permissions.has_signal_permission",
	"CRM Workflow Step Log": "tatva_connect.workflow_engine.permissions.has_step_log_permission",
	"CRM Workflow Version": "tatva_connect.workflow_engine.permissions.has_version_permission",
	"CRM Workflow Node": "tatva_connect.workflow_engine.permissions.has_node_permission",
	"FCRM Note": "tatva_connect.notes.permissions.has_note_permission",
	"WhatsApp Message": "tatva_connect.whatsapp.permissions.has_whatsapp_message_permission",
	"HD Ticket Task": "tatva_connect.helpdesk.tasks.has_task_permission",
	"Tatva Lead Allocation Fact": "tatva_connect.tatva_analytics.permissions.has_fact_permission",
	"Tatva Shift Activity Fact": "tatva_connect.tatva_analytics.permissions.has_fact_permission",
	# Smart Views: deny-only; write/share/delete are the owner's, and frappe's DocShare fallback (run AFTER this) admits share holders.
	"CRM Smart View": "tatva_connect.smartview.permissions.has_smart_view_permission",
	# LMS: the single-doc twin of the conditions above — frappe.client.get reads through has_permission, lists do not.
	"LMS Batch": "tatva_connect.access.lms_permissions.has_batch_permission",
	"LMS Program": "tatva_connect.access.lms_permissions.has_program_permission",
	"LMS Quiz": "tatva_connect.access.lms_permissions.has_quiz_permission",
}

# Global spotlight search — a native Frappe FTS5 search class. List-valued hook: this ADDS our class
# alongside helpdesk's and wiki's, each writing its own index db. Dormant until CRM Search Settings is on.
sqlite_search = ["tatva_connect.search.index.CRMLeadSearch"]

# Event-driven automations: each side-effect lives in its feature module; providers persist only their own records, every side-effect hangs off here.
doc_events = {
	# Every path that makes or edits a Contact stores a new or changed phone as E.164, so one person is found by one number.
	"Contact": {"before_validate": "tatva_connect.helpdesk.contact.canonical_phones"},
	# An inbox's own Create Contact makes a contact for every address on a mail; HD Settings' sender-only tick is the way in.
	"Email Account": {"validate": "tatva_connect.helpdesk.contact.refuse_inbox_contacts"},
	# The type every new ticket is born with stays on every business line, or other lines' new tickets are refused.
	"HD Ticket Type": {"validate": "tatva_connect.helpdesk.classification.keep_default_type_on_every_line"},
	"HD Settings": {"validate": "tatva_connect.helpdesk.classification.keep_default_type_on_every_line"},
	# Two enabled Letter Heads on one grain would leave its tasks unprintable; the second is refused.
	"Letter Head": {"validate": "tatva_connect.activity.task_print.refuse_same_grain"},
	# A finished lead_import job stamps its outcome back onto the CRM Lead Import it came from.
	"CRM Bulk Job": {"on_update": "tatva_connect.lead_import.api.follow_job_status"},
	# The email a notice sends inside its recipient's quiet hours takes the hours' end as its send_after.
	"Email Queue": {"before_insert": "tatva_connect.notifications.quiet_hours.hold_email"},
	# A new person's row starts with the notices we write unticked for email, as they are for bell and push.
	"Notification Settings": {"before_insert": "tatva_connect.notifications.api.start_ours_off"},
	# frappe mails a Desk form link for every assignment and mention; point it at the app the record lives in
	"Notification Log": {
		"before_insert": [
			"tatva_connect.notifications.deep_link.point_at_the_app",
			# push state shows from the first moment: Pending, then Sent, Skipped or Expired
			"tatva_connect.notifications.push.mark_pending",
		],
	},
	# Ownership-spoof IDOR: these LMS doctypes ship a `pass` controller, so client.insert trusts `member`; pin it to the caller. Add a doctype here to close it. LMS Enrollment is cured by its own class override above.
	"LMS Batch Feedback": {"validate": "tatva_connect.access.lms_member_guard.enforce_member"},
	"LMS Lesson Note": {"validate": "tatva_connect.access.lms_member_guard.enforce_member"},
	"LMS Programming Exercise Submission": {"validate": "tatva_connect.access.lms_member_guard.enforce_member"},
	"LMS Video Watch Duration": {"validate": "tatva_connect.access.lms_member_guard.enforce_member"},
	# A team change reaches every worker now, not when Insights' 24h per-worker grant cache expires.
	"Insights Team": {
		"on_change": "tatva_connect.access.insights_team.broadcast_grant_change",
		"after_delete": "tatva_connect.access.insights_team.broadcast_grant_change",
	},
	"CRM Lead": {
		# stamp/clamp the lead's grain from the acting user's entitlement (single->auto, manager->validated pick),
		# THEN canonicalise empty routing fields (''->None) BEFORE dedup, so the {mobile, vertical, group} anchor + stored leads agree (NULL, never '').
		"before_validate": [
			"tatva_connect.lead.leads.stamp_entitled_grain",
			"tatva_connect.lead.leads.canonicalize_routing_fields",
		],
		# canonicalise phones (+E.164) first, then dedup on the canonical value
		"validate": [
			"tatva_connect.lead.leads.normalize_lead_phones",
			"tatva_connect.lead.leads.dedup_guard",
			"tatva_connect.lead.leads.validate_stage",
			# a user-facing field rendered as a link/redirect may only carry https:// — changed values only
			"tatva_connect.access.link_scheme.guard_link_schemes",
		],
		# a lead notes the last bulk action that created or changed it, so that action's notice opens exactly its leads
		"before_save": ["tatva_connect.notifications.batch.stamp"],
		# A tracked grain's doctor is pinned where the rep created them; before the wildcard, so a Created-entry workflow reads a lead that already has coordinates.
		"after_insert": [
			"tatva_connect.location.api.capture_on_create",
		],
		# the lead is gone, so every grant on it goes too — after_delete, because on_trash still sees the row
		"after_delete": ["tatva_connect.access.record_access.on_subject_deleted"],
		"on_update": [
			# the spotlight index copies the lead's name onto its child rows; restamp them
			"tatva_connect.search.index.reindex_on_lead_context_change",
			# a new owner is a changed grant: the access index moves with the save, never after it
			"tatva_connect.access.record_access.on_subject_saved",
			# a lead that changed grain is a different population: its journeys end rather than carry on frozen against a grain it no longer has
			"tatva_connect.workflow_engine.triggers.on_lead_grain_changed",
			# an owner emptied loses the share too
			"tatva_connect.lead.assignment.withdraw_owner_share",
		],
		# A merge, from the Merge button or Desk's own Rename, stays in one grain and ends the dropped lead's journeys.
		"before_rename": "tatva_connect.merge.api.before_rename",
		# The lead is going, so every journey about it ends with it. Runs BEFORE the wildcard on_trash (doctype hooks compose first, document.py:1598), so a Deleted-entry workflow starting on this delete survives it.
		"on_trash": [
			"tatva_connect.workflow_engine.triggers.on_lead_deleted",
			# A generated document is about this person, so it dies with them — and only the document path reclaims its blob (M1).
			"tatva_connect.tatva_connect.doctype.crm_campaign_document.crm_campaign_document.drop_for_lead",
		],
	},
	"CRM Task": {
		# (Automation engine fires from the wildcard router below - doc_events["*"] - not a per-doctype hook.)
		# a task handed to a new assignee is theirs to be reminded about: the old assignee's reminder stamps clear
		# a task moving to Done records when (Completed On); reopened, it clears
		"validate": ["tatva_connect.notifications.events.reset_reminder_stamps", "tatva_connect.tasks.tasks.stamp_completed_on"],
		# a task notes the last bulk action that created or changed it, as a lead does
		"before_save": ["tatva_connect.notifications.batch.stamp"],
		# a task printed with no Letter Head picked (SPA preview, printview, PDF) gets its grain's; Desk's print page keeps its own pick
		"before_print": ["tatva_connect.activity.task_print.stamp_letter_head"],
		"on_update": [
			# Review flow: copy a Document Review task's Approved/Rejected verdict onto its File (badge).
			"tatva_connect.tasks.review_mirror.mirror_review_outcome",
			# a task a rep works is lead work (routing.lead_work): their pool has room again, wake its waiting leads
			"tatva_connect.lead.routing.on_lead_work",
		],
		"on_trash": [
			"tatva_connect.activity.timeline.drop_event",
		],
		"after_insert": [
			"tatva_connect.activity.timeline.index_event",
		],
	},
	"WhatsApp Message": {
		# Re-pin the account-matched lead that crm's validate clobbers to first-by-phone; runs after crm validate, before db_insert; inbound-only (flag-gated).
		"before_save": "tatva_connect.whatsapp.webhook.pin_inbound_reference",
		"after_insert": [
			"tatva_connect.activity.timeline.index_event",
		],
		"on_trash": "tatva_connect.activity.timeline.drop_event",
		# The inbound follow-up task is RETIRED here — WhatsApp Message is now an automation subject, so
		# the follow-up is a user-built rule (On WhatsApp Message Created → Create Task). The wildcard
		# router below carries the after_insert; no per-message code side-effect remains.
	},
	# A pool reads holiday lists through frappe's doctype map; this crm-owned doctype drops it on save and delete.
	"CRM Holiday List": {
		"on_update": "tatva_connect.lead.assignment_rule.clear_pool_map",
		"on_trash": "tatva_connect.lead.assignment_rule.clear_pool_map",
	},
	# SSRF-guard a partner's bulk-job completion webhook URL (scoped to CRM Bulk Job webhooks only), and refuse a scheduled_batch webhook that is not JSON; its delete and rename guard is the workflow-master one below.
	"Webhook": {
		"validate": [
			"tatva_connect.api.partner_bulk_job.guard_webhook_url",
			"tatva_connect.observability.batched_webhooks.validate_batch",
		],
		"on_trash": "tatva_connect.integrity.field_usage.guard_record",
		"before_rename": "tatva_connect.integrity.field_usage.guard_record",
	},
	# A master a workflow node names by docname: deleting or renaming it would orphan a draft or a runnable version (integrity.field_usage.guard_record).
	"Assignment Rule": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"CRM AI Voice Account": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"CRM Lead Section": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"CRM Task Type": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"Email Template": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"Web Template": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	"WhatsApp Templates": {"on_trash": "tatva_connect.integrity.field_usage.guard_record", "before_rename": "tatva_connect.integrity.field_usage.guard_record"},
	# URL scheme safety: a user-facing field rendered as a link/redirect may only carry https://. Guarded at write time (validate), only changed values, so a legacy row saved for an unrelated reason is never blocked.
	# CRM Lead and CRM Intake Form carry this guard inside their OWN blocks above/below — a second entry keyed by the same doctype does not merge, it SHADOWS, and Python keeps the last one silently.
	"CRM Deal": {
		# the deal owner is half of who may read it; the access index is written in the same transaction as the save
		# on_update only: frappe runs it on insert too (document.py:429), so an after_insert twin would
		# just do the same work a second time on every record created.
		"on_update": ["tatva_connect.access.record_access.on_subject_saved"],
		"after_delete": ["tatva_connect.access.record_access.on_subject_deleted"],
		# a deal is the customer a lead became, so it is anchored to that lead and grained by it before anything reads the grain
		"before_validate": [
			"tatva_connect.deal.deals.require_lead",
			"tatva_connect.deal.deals.stamp_grain_from_lead",
		],
		"validate": [
			"tatva_connect.deal.deals.guard_deals_enabled",
			"tatva_connect.deal.deals.guard_conversion_point",
			"tatva_connect.deal.deals.one_deal_per_lead",
			"tatva_connect.deal.deals.stamp_renewal_dates",
			"tatva_connect.deal.deals.normalize_deal_phones",
			"tatva_connect.access.link_scheme.guard_link_schemes",
		],
	},
	"CRM Organization": {
		"validate": "tatva_connect.access.link_scheme.guard_link_schemes",
	},
	# osm_tile_url is rendered as the map tile src; operator-set, https-only. New key (no existing CRM Maps Settings block, so nothing to shadow).
	"CRM Maps Settings": {
		"validate": "tatva_connect.access.link_scheme.guard_link_schemes",
	},
	# A tile and a workspace link are navigation targets any Desk User may save; an in-site path is fine, a scheme is not.
	"Desktop Icon": {
		"validate": "tatva_connect.access.link_scheme.guard_link_schemes",
	},
	"Workspace": {
		"validate": "tatva_connect.access.link_scheme.guard_link_schemes",
	},
	# A Custom Field's fieldname becomes a SQL column — reject an illegal one on before_validate (fires even under ignore_validate, document.py:1352), so a broken-schema/XSS fieldname cannot be planted via any ORM write.
	"Custom Field": {
		"before_validate": "tatva_connect.access.custom_field_guard.guard_custom_field",
	},
	# Per-form intake sinks are runtime custom DocTypes with no code hook — a single wildcard after_insert processes them; early-returns cheaply (cached set test) for every non-intake doctype.
	# The workflow engine rides the wildcard: Created and Updated on on_update, Deleted on on_trash while the row still exists; each handler returns early unless an active workflow watches the doctype.
	"*": {
		# Frappe's own XSS filter skips a tag that never closes (html_utils.py:162); this re-runs it without that skip.
		"validate": [
			"tatva_connect.access.xss_guard.sanitize_unterminated_tags",
		],
		"after_insert": [
			"tatva_connect.intake.intake.route_submission",
		],
		"on_update": [
			# Bond an offloaded file to the record whose Attach field names it — core's linker skips remote URLs.
			"tatva_connect.storage.file_events.link_attach_fields",
			# Workflow engine: run/start a Flow when a Created-entry Definition's grain + When match. ON `on_update`, NOT `after_insert`, and the ONE reason is ORDER: frappe registers `assignment_rule.apply` on `on_update` only (frappe/hooks.py:155-166), and `after_insert` runs BEFORE `on_update` on an insert — so a Created flow hooked there raised its tasks before the lead had any owner, and every one of them landed unassigned. `on_created` guards on `in_insert`, so it still fires exactly once, at creation, exactly as an author reads it — assignment simply now happens first, which is the order LeadSquared itself used (Distribute is the first node of every automation, ahead of every Create Task).
			"tatva_connect.workflow_engine.triggers.on_created",
			"tatva_connect.workflow_engine.triggers.on_updated",
			# Workflow engine: a CRM Task reaching a terminal status emits its outcome, correlated by the token its node stamped; dormant + in_workflow-guarded, cheap early-return otherwise.
			"tatva_connect.workflow_engine.triggers.on_task_done",
		],
		"on_trash": [
			"tatva_connect.workflow_engine.triggers.on_trash",
		],
	},
	# The wildcard router's guard set is DERIVED from enabled intake forms; bust its cache on any form add/toggle/remove so it never serves a stale set.
	"CRM Intake Form": {
		# URL scheme safety, declared HERE and not in the link_scheme group — this doctype already owns a block, and a second one keyed the same shadows it.
		"validate": "tatva_connect.access.link_scheme.guard_link_schemes",
		# On save: scaffold/sync the per-form DocType + Web Form from the contract, then refresh the wildcard-router guard set so the new sink routes immediately.
		"on_update": [
			"tatva_connect.intake.builder.sync_form",
			"tatva_connect.intake.intake.bust_intake_doctype_cache",
		],
		"on_trash": "tatva_connect.intake.intake.bust_intake_doctype_cache",
	},
	"CRM Call Log": {
		# NO workflow trigger here: the engine dispatches from the `*` block, which frappe CONCATENATES with
		# this one (document.py composer), so a second entry would start every journey twice.
		# an outbound call is lead work (routing.lead_work; on_update too: the CDR fills the caller later); a live call keeps its agent present (presence.working)
		"on_update": ["tatva_connect.notifications.events.on_call_missed", "tatva_connect.lead.routing.on_lead_work", "tatva_connect.presence.on_working_doc"],
		"after_insert": ["tatva_connect.activity.timeline.index_event", "tatva_connect.presence.on_working_doc"],
		# The media row is a POINTER to this call's artifacts, so it dies with the call; the File and its blob are reclaimed by the call's own attachment cleanup (M1), never from here.
		"on_trash": [
			"tatva_connect.activity.timeline.drop_event",
			"tatva_connect.storage.call_media.drop_for_call",
		],
	},
	"ToDo": {
		"after_insert": [
			# a rule's pick is a ToDo; `lead_owner` is what four reporting surfaces read, so stamp it when blank
			"tatva_connect.lead.assignment.on_assignment_set_owner",
			# a lead's open tasks move with it, silently — no per-task notification
			"tatva_connect.tasks.tasks.on_lead_reassignment_handover",
			# the same assignment is the other half of the read grant
			"tatva_connect.access.record_access.on_assignment",
			# a pool pick changes the holder's check-in card (untouched-limit pause): tell their tabs
			"tatva_connect.lead.checkin.on_pool_assignment",
		],
		"on_update": [
			# a person taken off a lead loses its share too
			"tatva_connect.lead.assignment.withdraw_share",
			# a ticket's open tasks follow it from the agent taken off to the one who holds it; frappe runs on_update on insert too
			"tatva_connect.helpdesk.tasks.follow_holder",
			"tatva_connect.access.record_access.on_assignment_change",
			"tatva_connect.lead.checkin.on_pool_assignment",
		],
		# after_delete, NOT on_trash: on_trash runs while the ToDo is still in the table, so recomputing there re-grants the assignment being revoked.
		"after_delete": [
			"tatva_connect.access.record_access.on_assignment",
		],
	},
	# Azure Blob offload: push bytes after the row + local file exist, delete the blob on File delete; gated by the CRM Azure Storage Settings kill-switch.
	"File": {
		# Privacy + screening are NOT here on purpose: a doc_event runs after the controller, i.e. after core has already written the bytes — both live in FileOverride.before_insert.
		"after_insert": [
			"tatva_connect.storage.file_events.after_insert",
			"tatva_connect.activity.timeline.index_event",
		],
		"on_trash": [
			"tatva_connect.storage.file_events.on_trash",
			"tatva_connect.activity.timeline.drop_event",
		],
	},
	# The lead Activity rail's index — one pointer row per thing that happened, so the rail is ONE seek
	# instead of a read-time merge across six tables that grows a leg with every new type. A pointer, never
	# a copy: content is hydrated from the source row, so only insert and delete are events. What a rail
	# event IS lives once, in timeline.event_row; these lines only say which doctypes feed it.
	"FCRM Note": {
		"after_insert": "tatva_connect.activity.timeline.index_event",
		"on_trash": "tatva_connect.activity.timeline.drop_event",
	},
	# A save is an event: without this the rail read frappe's ten-row Version window and could never page past it.
	"Version": {
		"after_insert": "tatva_connect.activity.timeline.index_event",
		"on_trash": "tatva_connect.activity.timeline.drop_event",
	},
	"Comment": {
		"after_insert": "tatva_connect.activity.timeline.index_event",
		"on_trash": "tatva_connect.activity.timeline.drop_event",
	},
	"Communication": {
		# An agent's reply works the ticket a pool gave them (lead/routing.lead_work).
		"on_update": "tatva_connect.lead.routing.on_lead_work",
		"after_insert": "tatva_connect.activity.timeline.index_event",
		"on_trash": "tatva_connect.activity.timeline.drop_event",
	},
	"Integration Request": {
		"after_insert": "tatva_connect.activity.timeline.index_event",
		"on_trash": "tatva_connect.activity.timeline.drop_event",
	},
	# An availability change made in Helpdesk is a check-in row; inert without helpdesk, as the HD Ticket override above is.
	"HD Agent": {"on_update": "tatva_connect.lead.checkin.from_helpdesk"},
	# A record change reaches each record action that follows it, such as a closed ticket resolving its Jira issues.
	"HD Ticket": {"on_update": ["tatva_connect.record_actions.on_update", "tatva_connect.lead.routing.on_lead_work", "tatva_connect.helpdesk.tasks.follow_merge"], "on_trash": "tatva_connect.helpdesk.tasks.drop_with"},
}

# Safety-net: re-sync every account's templates every 6h so the local mirror stays current (the manual Sync button stays real-time).
scheduler_events = {
	# Hourly on the long lane: queue each analytics job whose own cadence (Tatva Analytics Control) is due (dormant — gated on Analytics::Pipeline::runs).
	"hourly_long": ["tatva_connect.tatva_analytics.engine.dispatch"],
	"cron": {
		# Every 6h, offset off :00 so it never queues alongside SWEEP_CRON: template mirror refresh + roll the raw API/webhook log into the immortal CRM API Metric table (observability plane).
		"3 */6 * * *": [
			"tatva_connect.whatsapp.templates_sync.scheduled_sync_all",
			"tatva_connect.observability.rollup.run",
		],
		# Every 15 min, OFFSET off the quarter-hour: re-ask for media a message is still owed, on a widening backoff (dormant — gated on WhatsApp::Channel::media-retry). A bare `*/15` would collide with workflow_thresholds.SWEEP_CRON, and a duplicate dict key silently deletes whichever entry is written first.
		"5,20,35,50 * * * *": ["tatva_connect.whatsapp.media_retry.sweep"],
		# Daily, offset off :30 so it never queues alongside SWEEP_CRON: sweep abandoned email-draft staging files.
		"38 2 * * *": ["tatva_connect.api.email.purge_draft_attachments"],
		# Hourly: delete Guest-uploaded intake files never bonded to a record, past the 30-min TTL (dormant — gated on Intake::RateLimit::enforcement); bounded batch, drains across ticks.
		"25 * * * *": ["tatva_connect.intake.guards.reap_guest_orphans"],
		# Daily, offset off :00 so it never queues alongside SWEEP_CRON: drop expired partner-API idempotency records.
		"3 4 * * *": ["tatva_connect.api._base.purge_idempotency_keys"],
		# Hourly, offset off :45 so it never queues alongside SWEEP_CRON: drop a search index that can no longer be READ, which is the one damaged state frappe's own 3-hourly check cannot see (it asks whether the file exists, not whether it opens).
		"8 * * * *": ["tatva_connect.search.index.sweep_index_health"],
		# Nightly, offset off :15 so it never queues alongside SWEEP_CRON: fail async bulk jobs stranded InProgress past their worker timeout, and purge finished jobs + results + payload past retention (gated on Partner::AsyncBulk::jobs).
		"23 4 * * *": [
			"tatva_connect.api.partner_bulk_worker.reap_stranded_jobs",
			"tatva_connect.api.partner_bulk_job.purge_expired_jobs",
		],
		# Meta conversions, one entry per CRM Meta Dataset send_frequency, each off every minute above (dormant — gated on Lead::Meta::conversions).
		"12-59/15 * * * *": ["tatva_connect.lead_sync.conversions.send_every_15_minutes"],
		"11 * * * *": ["tatva_connect.lead_sync.conversions.send_hourly"],
		"11 2 * * *": ["tatva_connect.lead_sync.conversions.send_daily"],
		# Every 15 min: the workflow drain's backstop (book a pass if work is waiting, reap the inbox); chase up voice calls whose outcome webhook never arrived (dormant — gated on AI Voice::Channel::reconcile). Cadence DECLARED in workflow_engine.thresholds (W4.3), never restated here.
		workflow_thresholds.SWEEP_CRON: [
			"tatva_connect.workflow_engine.wakeups.sweep",
			"tatva_connect.voice.reconcile.sweep",
			"tatva_connect.storage.call_media.sweep",
		],
		# Every 5 min, offset off SWEEP_CRON: task reminders, one notice per rep (dormant — gated on Notify::Tatva::live).
		"4-59/5 * * * *": ["tatva_connect.notifications.events.sweep_reminders"],
		# Every minute: push the new Notification Log rows a rep picked for push (gated on Notify::Tatva::live), and tell each batch's quiet waves once per person.
		"* * * * *": ["tatva_connect.notifications.push.drain", "tatva_connect.notifications.batch.flush"],
		# Scheduled batch Webhooks, one entry per Batch Frequency, each off SWEEP_CRON; the cadence IS the window width (dormant — gated on Notify::Webhook::batches). They replace the partner-silence email, archived in .archive/2026-10-17-partner-silence-email.
		"1-59/5 * * * *": ["tatva_connect.observability.batched_webhooks.run_every_5_minutes"],
		"7-59/10 * * * *": ["tatva_connect.observability.batched_webhooks.run_every_10_minutes"],
		"9-59/15 * * * *": ["tatva_connect.observability.batched_webhooks.run_every_15_minutes"],
		"13 * * * *": ["tatva_connect.observability.batched_webhooks.run_hourly"],
		"17 */4 * * *": ["tatva_connect.observability.batched_webhooks.run_every_4_hours"],
		"19 1 * * *": ["tatva_connect.observability.batched_webhooks.run_daily"],
		# Daily just after midnight, clear of SWEEP_CRON: check out every check-in user still Active with no shift open (dormant — gated on Checkin::Status::automatic).
		"1 0 * * *": ["tatva_connect.lead.checkin.close_the_day"],
	},
}

# Ship the CRM Form Scripts from their .js source files on every migrate — keeps them version-controlled and in sync.
# Runs after frappe registers new modules and before it syncs files: a module map cached before the module existed would skip its reports, workspaces and sidebars.
before_migrate = ["tatva_connect.schema_setup.refresh_module_map"]

# Each Frappe Flow `@tool` this app offers; Flow writes them as locked rows on migrate, and an agent has only the ones a site attaches. A Frappe without Flow never reads this.
flow_tools = [
	*(f"tatva_connect.mcp.flow_tools.{name}" for name in ("search_handbook", "read_handbook_page")),
	*(f"tatva_connect.workflows.flow_tools.{name}" for name in ("list_workflow_nodes", "get_workflow_node", "find_workflows", "read_workflow", "find_workflow_fields", "find_setup_records", "check_workflow_outputs", "save_workflow_draft")),
	*(f"tatva_connect.smart_setup.flow_tools.{name}" for name in ("list_grains", "check_grain", "list_grain_records", "test_grain_copy", "read_grain_copy")),
	*(f"tatva_connect.flow.tools.{name}" for name in ("handbook", "find_setup", "read_setup", "check_setup", "try_setup", "save_setup")),
]
# The three TatvaCare agents, synced by Flow after migrate with their skills from `skills/`; none on a site without a Flow server or model.
flow_agents = ["tatva_connect.flow.agents.agents"]

after_migrate = [
	# FIRST: field_target routes through these rows, and apply_schema below runs steps that ask it. Seeded ahead of everything so no step ever sees an empty catalog. Its own inputs are CRM Task columns, which sync_fixtures has already landed by now.
	"tatva_connect.taxonomy.task_field_seed.ensure_rows",
	# BEFORE apply_schema, not after: add_task_answer_question_index reads the key-value CRM Task Section rows to know which tables to index, so seeded later it found none on a fresh site and the index landed a whole migrate late. Depends only on the doctype and the fixture Table fields on CRM Task, both present by now on either path.
	"tatva_connect.taxonomy.task_section_seed.ensure_rows",
	# Structural patches (indexes/Select options/custom fields); install-app baselines patches.txt WITHOUT running it, so re-run them here (idempotent). Schema before data.
	"tatva_connect.schema_setup.apply_schema",
	# Lock the stock-open doctype permission matrix on shared/core doctypes (Layer-1 VAPT fix); structural + idempotent, same reason as schema_setup above.
	"tatva_connect.access.lockdown.apply",
	# Fixture Property Setters land in sync_fixtures, AFTER sync_all's updatedb — so a widened fieldtype needs its column rebuilt here or it never follows the meta. A patch cannot do this: patches run before fixtures.
	"tatva_connect.lead_sync.schema.reconcile_fieldtypes",
	# The seven lead sections a field key is routed by; before any catalog row that Links to one.
	"tatva_connect.partner_api.section_seed.ensure_rows",
	# The three catalog rows the Facebook fold stamps by field_key; a key with no row has no declared home.
	"tatva_connect.lead_sync.catalog_seed.ensure_rows",
	# The two seeded Facebook Notifications archived in .archive/2026-10-11-facebook-alert-seed: an alert is operator data, never seeded.
	# Connections panel on Facebook Lead Form: a CUSTOM DocType Link, so a form crawled by no source says so.
	"tatva_connect.lead_sync.desk_links.ensure_rows",
	# Per-grain INTERNAL visibility contracts (is_internal=1) moved OUT of after_migrate to the seed tail (db-seeds/2026-07-24-internal-contracts.bench-console.py): they derive from the taxonomy MASTERS + the lead-field CATALOG, both MANUAL seeds that land AFTER migrate, so on a fresh Day-0 site after_migrate ran with no masters and (via the _masters_exist guard) built NOTHING silently — every rep saw zero grain fields. Built at the tail of apply-seeds now, where masters + catalog exist. ensure_internal_contracts stays additive + idempotent.
	# Master-data seeds run BEFORE the drift asserts below so a registry-drift throw never skips them; depend only on schema + fixtures (already applied); idempotent.
	"tatva_connect.seeds.seed_master_data",
	# Dashboard cards + the one seeded role layout; after master data because a layout Links to a Role, and after fixtures because a card names custom_* columns that land in sync_fixtures.
	"tatva_connect.dashboard.seed.ensure_rows",
	# One Tatva Analytics Control row per model in code, created off; never overwrites an operator edit.
	"tatva_connect.tatva_analytics.engine.sync_controls",
	# Every account lists its adapter's webhook events, all unticked, so the operator ticks them without a first save.
	"tatva_connect.channels.switches.sync_accounts",
	# Automation control plane: seed the catalog rows, then assert no doc_event/scheduler path drifts out of the registry (catalog after schema, drift after rows exist).
	"tatva_connect.automation.seed.sync_catalog",
	# Sync toggle-owned infrastructure (log-clear registration, scheduled-job stopped flag) to each row's state.
	"tatva_connect.automation.seed.reconcile_activations",
	# One check-out job per distinct shift end time and one pool-wake job per start time; a shift save keeps them current.
	"tatva_connect.lead.checkin.sync_shift_jobs",
	# Same idea for the FTS index: it is a FILE, not a table, so no patch can reshape it and CREATE VIRTUAL TABLE IF NOT EXISTS silently keeps the old columns — an index whose stamped schema is stale is dropped and rebuilt here, every migrate, for ever.
	"tatva_connect.search.activation.reconcile_index_schema",
	# Stop the third-party jobs this site can never use (docs/investigations/scheduled-jobs-audit.md); after the toggles settle, and disjoint from them (lock test archived 2026-11-02, pending rebuild).
	"tatva_connect.scheduler_denylist.apply",
	"tatva_connect.automation.drift.assert_registered",
	# An analytics model whose query drifted from its table, or a Control row with no model, fails the migrate.
	"tatva_connect.tatva_analytics.engine.assert_models",
	# The notification switch has a registry row, every type we write is a Notification Type, and the rep's row declares every field we read.
	"tatva_connect.notifications.drift.assert_registered",
	# M2 guard: a file's bytes are in Azure, so a new call site that reads one off the local disk fails the migrate — ask FileOverride, never the disk.
	"tatva_connect.storage.drift.assert_no_disk_reads",
	# Layer-4 guard: fail the migrate if a locked doctype drifts open to All/Guest.
	"tatva_connect.access.lockdown.assert_locked",
	# A site that ARMED the workflow engine without registering its `workflow` worker lane writes timer alarms into a queue nothing services — every run parks, every alarm is set, and none of them ever fires. Silent everywhere except here.
	"tatva_connect.workflow_engine.wakeups.assert_lane_registered",
	# Same guard, other lane: a site that OPENED the async bulk tier without its `partner_bulk` worker answers every submit with 202 and drains nothing.
	"tatva_connect.api.partner_bulk_worker.assert_lane_registered",
	"tatva_connect.form_scripts_seed.seed",
	"tatva_connect.client_scripts_seed.seed",
	"tatva_connect.api.email.ensure_draft_folder",
	# The stock "Learning" and "Wiki" workspaces ship open to all; append the roles that may open them. Idempotent.
	"tatva_connect.access.workspace_roles.reconcile",
	# Drop wiki's install-time demo space ("Wiki" at /docs): it sorts above the handbook in wiki's own
	# space switcher, and /docs is the API reference site. A patch cannot do this — install_app marks
	# patches completed WITHOUT running them, so a fresh site would keep it for ever. Idempotent; the
	# space is left alone if anyone has written a real page under it.
	"tatva_connect.wiki_reconcile.reconcile",
	# Phase 3 of the task-sections plan: every answer a task ALREADY carries gets the home field_target names. Here and not only in its patch because the answers land in fixture Table fields routed by the section seed above — both AFTER post-model-sync patches, so on the upgrade that carries the whole chain in one migrate the patch runs before its own prerequisites and is logged applied. Idempotent; writes only what is missing.
	"tatva_connect.activity.backfill.ensure_section_rows",
	# Finish the custom_is_planned stamp. Here and not only in its patch because the column ships in custom_field.json, so the post-model-sync patch ALWAYS runs before sync_fixtures lands it, no-ops and is logged applied — dead. One-shot: the due date is sound evidence only for rows written before the stamp, so the pass marks itself done and never judges a row twice.
	"tatva_connect.tasks.plan_origin.backfill_is_planned",
	# LAST, deliberately: apply_schema records a failed structural step instead of throwing on the spot, because it is entry two of twenty-four and a throw there skipped every seed, drift assert and the lockdown behind it. The run still fails — after everything else has had its chance to land.
	"tatva_connect.schema_setup.assert_schema_applied",
]

# The SAME chain on the install path: `after_sync` fires at installer.py:343, after sync_fixtures (:339) — where after_migrate sits on the upgrade path. `after_install` (:332) was rejected: it runs BEFORE fixtures, and section_seed/reconcile_fieldtypes would skip on fields that do not exist yet. One list, two doors.
after_sync = after_migrate

# Schema-as-code: the custom_provider Select on WhatsApp Account ships as a fixture (the CRM WhatsApp Settings doctype ships as its own doctype JSON).
fixtures = [
	# Desk STRUCTURE (Workspace + Sidebar, one module per desk under <module>/workspace and <module>/sidebar) is NOT fixtures — migrate's remove_orphan_entities() prunes any standard space with no backing FILE, so each ships as STANDARD FILES (model-sync auto-imports them). Only dashboard CONTENT below stays fixtures.
	# EDITING ONE: bump its `modified` in the JSON, or the edit does NOT ship. import_file.py:141 skips a standard file whose `modified` is <= the DB row's, so a Workspace/Sidebar edit migrates silently green and changes nothing. DocTypes are EXEMPT from that skip (they compare by migration_hash, import_file.py:130), which is why doctype JSONs need no bump.
	# Observability dashboard records — charts/cards aren't in IMPORTABLE_DOCTYPES (no module-folder sync), so they ship as name-scoped fixtures (the Dashboard Chart SOURCE is module-standard and syncs on migrate); name-filtered so export never vacuums other apps'.
	# Partner API leads-by-vertical and Observability's Error Log group-by, embedded in their workspace content.
	{"dt": "Dashboard Chart", "filters": [["name", "in", [
		# Tatva Analytics: runs by job and outcome, and what the call audit found.
		"Analytics Runs by Job", "Analytics Runs by Status", "Calls by Why Not Valid", "Agents by Risk Tier",
		# Observability, Notifications: each channel and type over 30 days.
		"Notifications per Day by Type", "Notification Read Rate per Day", "Push Outcome per Day", "Notifications per Day by App",
		# HD Reports and HD Setup: tickets and contacts in reports, setup changes in setup.
		"Agents by Availability", "Ticket Types by Priority",
		# Tatva Setup: feature flags and deploys.
		"Flags On by Area", "Flags Changed per Day",
		# Desk home standard (docs/conventions/frontend/desk-home-standard.md).
		"Users by Vertical", "Users by Program", "Visits Audited per Day", "Tickets Created per Day", "Tickets by Source", "Tickets by Priority", "Queries Created per Day", "Charts by Type", "Documents Created per Day", "Change Requests by Status", "Bulk Actions per Day", "Lead Imports by Contract", "Intake Forms by Program", "Field Maps by Target", "Tasks Created per Day", "Tasks Completed per Day", "Leads by Owner", "Tasks Completed by Rep", "Actions by Type", "Workflows by State", "Files by Record Type", "WhatsApp Sends by Status", "Step Exceptions by Outcome", "Recordings Abandoned per Day", "WhatsApp Media Abandoned per Day", "Files Not Offloaded by Doctype", "Integrations Failed per Day", "Records Deleted per Day", "Records Deleted by Doctype",
		"API Error Rate (Daily)",
		"p95 Latency per Day", "API p95 Latency (Hourly)", "API Requests by Endpoint",
		"Journeys by Grain",
		"Partner Leads by Vertical", "Errors by Reference Doctype",
		"Journeys by Status", "API Requests by Channel", "Visits by Verdict",
		"Files Blocked by Verdict", "Push Devices Registered",
		# ADR 03 — the External Leads + Automations desk cut (docs/plans/desk-dashboards/).
		"Partner Hits per Day", "Partner Errors per Day", "Syncs Failed per Day",
		"Leads by Source", "Errors by Endpoint", "Journeys Run per Day",
		"Journeys Failed per Day", "Tasks Raised per Day", "WhatsApp Sent per Day",
		"WhatsApp Failed per Day", "Sends by Template", "Journeys by Workflow",
		"Node Outcomes",
		"Journeys Failed by Workflow",
		# Observability: the two inbound lanes, and who is on each of them.
		"Webhook Hits per Day", "Webhook Errors per Day",
		"Hits by partner", "Errors by partner",
		"Hits by provider", "Errors by provider", "Quota Refusals by Partner",
		# Communications: what left, and whether it arrived.
		"Calls per Day", "Calls by Status", "Calls by Medium", "WhatsApp Errors by Type",
		# Assets, Jobs and External Leads: what completed, and the lanes leads arrive through.
		"Inbound by Path", "Intake Faults per Day", "Queue by Lane", "Jobs In Flight", "Schedules by State", "Errors per Day",
		# CRM Setup: how lead stages spread across programs.
		"Lead Stages by Program", "Reps by Grain",
		# Access: who is on the team, and how they got their roles.
		"Users by Role Profile", "Users Created per Day",
		# Insights Setup: how long queries take, and how many time out.
		"Average Query Time per Day", "Query Timeouts per Day",
		# Communications and Delivery: traffic and failures per day, one line per channel.
		"Outbound per Day", "Inbound per Day", "Failures per Day",
		# External Leads: every new lead per day, the same catch-all count as the Leads In cards.
		"Leads Created per Day",
		# Intake: what screening made of the files forms received.
		"Intake File Scans by Verdict",
		# Infrastructure: files coming in.
		"Files Created per Day",
		# HD, Insights, LMS, Wiki Setup and Data Tools: what each app holds, and how it is used.
		"Tickets by Type", "Tickets by Status", "Query Runs per Day", "Queries by Workbook", "Enrolments per Day", "Enrolments by Course", "Documents by Space", "Feedback by Type", "Lead Imports per Day", "Bulk Actions by Type",
	]]]},
	{"dt": "Number Card", "filters": [["name", "in", [
		# Tatva Analytics: the pipeline's health, and the call audit's tables.
		"Analytics Jobs On", "Analytics Jobs Failing", "Analytics Runs 7d", "Analytics Runs Failed 7d",
		"Calls Audited", "Calls Flagged", "Agents Scored", "Agents High Risk",
		# Observability, Notifications: where notices did not reach people, read off Notification Log.
		"Push Not Reached 24h", "Devices Stale Now", "Notifications Unread 30d", "Push Not Reached 7d", "Push Skipped 7d", "Notifications Sent 7d", "Notifications Read 7d", "Notification Read Rate 7d", "Push Sent 7d",
		# HD Reports and HD Setup: tickets and contacts in reports, setup changes in setup.
		"Tickets", "Contacts", "Customers", "Open Tickets", "Agents Added 30d", "Teams Changed 30d", "Transitions Changed 30d",
		# Tatva Setup: feature flags and deploys.
		"Feature Flags", "Flags Off", "Flags Changed 7d", "Flags Changed 30d",
		# Desk home standard (docs/conventions/frontend/desk-home-standard.md).
		"Facebook Leads Created Today", "Facebook Leads Created 7d", "Facebook Leads Created 30d", "Outbound Failed 7d", "Check-ins Today", "Visits Audited Today", "Calls Refused 7d", "WhatsApp Refused 7d", "Integrations Failed Now", "Integrations Queued Now",
		# Desk home standard (docs/conventions/frontend/desk-home-standard.md).
		"Users Active Today", "Users Active 7d", "Users Active 30d", "Users Created 30d", "Permissions Created 30d", "Invitations Sent 30d", "Separations Created 30d", "Visits Audited 7d", "Visits Accepted 7d", "Visits Rejected 7d", "Check-ins 7d", "Tickets Created Today", "Tickets Created 7d", "Tickets Created 30d", "Tickets Resolved Today", "Tickets Resolved 7d", "Tickets Resolved 30d", "Query Runs Today", "Query Runs 30d", "Queries Created 30d", "Charts Created 30d", "Dashboards Created 30d", "Certificates Issued 30d", "Documents Created 7d", "Documents Created 30d", "Change Requests 7d", "Change Requests 30d", "Feedback Received 7d", "Feedback Received 30d", "Data Imports 7d", "Leads Synced Today", "Leads Synced 7d", "Leads Synced 30d", "Ticket Intake Forms", "Intake Forms Created 7d", "Intake Forms Updated 7d", "Leads", "Owned Leads", "Tasks", "Leads Updated Today", "Leads Updated 7d", "Leads Updated 30d", "Tasks Completed Today", "Tasks Completed 7d", "Tasks Completed 30d", "Versions Created 7d", "Actions Run 7d", "Files Created 7d", "Files Created 30d", "Patches Run 7d", "Deploy Steps Run 7d", "Inbound Queued Now", "Inbound Failed Now", "Inbound Declined Now", "Partner Errors 7d", "Webhook Errors 7d", "Outbound Sent 7d", "Outbound Errors 7d", "Slowest Call 24h", "Calls Open Now", "WhatsApp Unconfirmed Now", "Emails Queued Now", "Calls Not Recorded 7d", "Journeys Stuck Now", "Journeys Overdue Now", "Signals Pending Now", "Files Not Offloaded", "Files Not Offloaded 7d", "Files Not Offloaded 30d", "Recordings Abandoned 7d", "Recordings Abandoned 30d", "WhatsApp Media Abandoned 7d", "WhatsApp Media Abandoned 30d", "Files Blocked 7d", "Data Imports Failed 7d", "Exports Failed 7d", "Bulk Actions Failed 7d", "Errors 30d", "Integrations Failed 24h", "Integrations Failed 7d", "Integrations Failed 30d", "Records Deleted 24h", "Records Deleted 7d", "Records Deleted 30d",
		"Error Rate 24h", "p95 Latency 24h",
		# ADR 03 — the External Leads + Automations desk cut (docs/plans/desk-dashboards/).
		"Leads Created Today", "Leads Created 7d", "Leads Created 30d",
		"API Errors Today", "API Errors 7d", "API Errors 30d",
		"Journeys Run Today", "Journeys Run 7d", "Journeys Run 30d",
		"Journeys Failed Today", "Journeys Failed 7d", "Journeys Failed 30d",
		"Sync Failures 30d", "Parked Now",
		"Conversions Sent 7d", "Conversions Failed 7d",
		"Stuck Webhooks", "Active Flows",

		# Observability: hits per lane, the two triplets the page opens with.
		"Partner Hits Today", "Partner Hits 7d", "Partner Hits 30d",
		"Partner Errors 30d", "Webhook Errors 30d",
		"Slowest Call (24h)", "Calls Over 5s (24h)",
		# Silence has no log line, so it is counted: how many integrations have gone quiet.
		"Integrations Silent Now", "Quota Refusals 30d",
		"Calls Placed Today", "Calls Placed 7d", "Calls Placed 30d",
		"Calls Received Today", "Calls Received 7d", "Calls Received 30d",
		"WhatsApp Sent Today", "WhatsApp Sent 7d", "WhatsApp Sent 30d",
		"Outbound Calls Not Connected 30d", "Inbound Calls We Missed 30d",
		"WhatsApp Failed 30d", "WhatsApp Never Confirmed 30d",
		"WhatsApp Not Recorded 7d", "WhatsApp Receipts Unmatched 7d",
		"Webhook Hits Today", "Webhook Hits 7d", "Webhook Hits 30d",
		# Assets, Jobs, Communications and Automations: what completed, and what faulted.
		"Recordings Retrying", "Recordings Unpublished", "Recordings Abandoned",
		"WhatsApp Media Retrying", "WhatsApp Media Abandoned", "WhatsApp Media Without a Source",
		"Files on VM Disk", "Site Storage", "Scheduler Halted", "Unserved Lanes",
		"Jobs Failed 7d", "Jobs Queued Now", "Errors 24h", "Errors 7d", "Inbound Sources Declared",
		"Calls Without Lead 7d", "Calls Without Media 7d", "WhatsApp Dropped 7d", "Sends With No Status 7d",
		"Automation Faults 24h", "Workflow Errors 7d",
		# CRM Setup: who can take leads right now.
		"Active Reps", "Reps Checked In", "Reps On Leave Today", "Active Pools",
		# Access: who can sign in, who is joining and who is leaving.
		"Enabled Users", "Pending Invitations", "Separations Failed 7d", "Users Not Signed In 30d",
		# Insights Setup: query health; Communications: email sent.
		"Insights Queries", "Query Timeouts 7d", "Average Query Time 7d", "Slowest Query 24h", "Emails Sent Today", "Emails Sent 7d", "Emails Sent 30d",
		# Each desk's totals row, with Frappe's since-last-week line: counts of what exists, never a rolling window.
		"Role Profiles", "User Permissions", "Hierarchy Members", "Programs", "Grains", "Lead Stages", "Task Types", "Batches", "Badges", "Enrolments", "Change Requests", "Feedback Received", "Derived Fields", "Filter Presets", "Intake Forms", "Field Maps", "Intake Files Scanned", "API Mappings", "Lead Sync Sources", "Facebook Pages", "Facebook Lead Forms", "Workflows", "Workflow Versions", "Journeys", "Steps Run", "Lead Imports", "Data Imports", "Export Jobs", "Bulk Actions",
		# Automations and Observability › Automation Health: workflows, activity and outcomes, read off journeys and the step log.
		"Active Workflows", "Suspended Workflows", "Draft Workflows", "Flags On", "Journeys Completed 7d", "Steps Run 7d", "Tasks Raised 7d", "Records Assigned 7d", "Fields Updated 7d", "Messages Sent 7d", "Not Assigned 7d", "Sends Suppressed 7d", "Journeys Waiting Over 1 Day", "Signals Expired 7d", "Journeys Stopped 7d",
		# Communications and Delivery: accounts, traffic and failures per channel, from communications.traffic.
		"Telephony Accounts", "WhatsApp Accounts", "Email Accounts", "All Accounts", "All Outbound 7d", "WhatsApp Received 7d", "Emails Received 7d", "All Inbound 7d", "Calls Failed 7d", "WhatsApp Failed 7d", "Emails Failed 7d", "All Failed 7d",
		# Intake: forms live, leads in, files refused, faults.
		"Active Intake Forms", "Intake Leads 7d", "Intake Files Blocked 30d", "Intake Faults 7d",
		# Infrastructure: files, search and deploys.
		"Files Stored", "Files Blocked 30d", "Records Indexed", "Search Aliases", "Patches Run 30d", "Deploy Steps Run 30d",
		# HD, Insights, LMS, Wiki Setup and Data Tools: what is set up and running.
		"Active Agents", "Helpdesk Teams", "Ticket Types", "Ticket Transitions", "Active Data Sources", "Insights Teams", "Insights Dashboards", "Query Runs 7d", "Published Courses", "Live Batches", "Enrolments 30d", "Badges Assigned 30d", "Published Spaces", "Published Documents", "Open Change Requests", "Open Feedback", "Lead Imports 7d", "Lead Imports Failed 7d", "Export Jobs 7d", "Bulk Actions 7d",
	]]]},
	# Workspace-P2: the grain x log-source heatmap was a Custom HTML Block; retired. Health-by-grain
	# is now a native Dashboard Chart (chart_type=Custom, source "Journeys by Grain").
	{
		"dt": "Custom Field",
		# Full parity (schema-as-code): ship EVERY custom field we add to these native doctypes so a fresh migrate reproduces the entire schema; every Custom Field here is ours; workflow_state is Frappe-managed (excluded).
		# The five lead child profiles are OUR OWN doctypes (module Lead, app tatva_connect), so a wholesale export cannot sweep another app's field — there is no other app writing to them. They belong here and not in the by-name list below, which exists only for doctypes somebody else owns.
		"filters": [
			["dt", "in", ["CRM Lead", "CRM Deal", "CRM Task", "CRM Program", "CRM Call Log", "CRM Telephony Agent", "WhatsApp Account", "File", "CRM Dashboard",
			              "CRM Acquisition Profile", "CRM Care Providers Profile", "CRM Lab Profile", "CRM Lead Activity Metrics", "CRM Plan Profile"]],
			["fieldname", "!=", "workflow_state"],
		],
	},
	# Shared doctypes (frappe_whatsapp / frappe-core / crm own them): ship ONLY our custom fields BY NAME —
	# never the dt-in vacuum — so export never sweeps the owner's fields. custom_provider_message_id backs
	# the WhatsApp dedup/composite index; grain_* drive grain-scoped assignment; custom_lsq_activity_id is
	# the LSQ idempotency key (notes; the CRM Task copy ships via the CRM Task dt-in filter above).
	{"dt": "Custom Field", "filters": [["name", "in", [
		"WhatsApp Message-custom_failed_reason",
		"WhatsApp Message-custom_provider_message_id",
		# An interactive reply's machine-readable identity — the two facts the upstream doctype has nowhere to put.
		"WhatsApp Message-custom_button_id",
		"WhatsApp Message-custom_button_title",
		# The run+node that sent this message — what makes a delivery receipt wake THAT run and no other.
		"WhatsApp Message-custom_workflow_correlation",
		# What an inbound button tap points back at. NOT custom_provider_message_id, which carries WATI's internal `id` and is the cross-path dedup key.
		"WhatsApp Message-custom_outbound_wamid",
		# A native Webhook on the scheduled_batch Doc Event: how often it posts, and whether rows or their absence trigger it.
		"Webhook-batch_frequency",
		"Webhook-send_when",
		# Retire a lead source without deleting it; `disabled` is the field frappe's Link search hides.
		"CRM Lead Source-disabled",
		"Assignment Rule-scope_section",
		"Assignment Rule-grain_vertical",
		"Assignment Rule-grain_group",
		"Assignment Rule-grain_program",
		# A pool a workflow's Distribute node draws from, and the Credit Weighted strategy's state and member controls.
		"Assignment Rule-assigned_by_workflow",
		"Assignment Rule-credits",
		"Assignment Rule-require_checkin",
		"Assignment Rule-max_untouched",
		"Assignment Rule-waiting_order",
		# The form's own sections: pool behaviour under the members grid, engine state collapsed, the scope two across.
		"Assignment Rule-pool_behaviour_section",
		"Assignment Rule-engine_state_section",
		"Assignment Rule-scope_column_break",
		"Assignment Rule User-daily_cap",
		"Assignment Rule User-paused",
		"Assignment Rule User-work_shift",
		# A holiday list closes the pools its grain covers; blank grain = every pool.
		"CRM Holiday List-applies_to_section",
		"CRM Holiday List-grain_vertical",
		"CRM Holiday List-grain_column_group",
		"CRM Holiday List-grain_group",
		"CRM Holiday List-grain_column_program",
		"CRM Holiday List-grain_program",
		# A Letter Head prints on the tasks its grain covers; blank grain = left to frappe's default.
		"Letter Head-applies_to_section",
		"Letter Head-grain_vertical",
		"Letter Head-grain_column_group",
		"Letter Head-grain_group",
		"Letter Head-grain_column_program",
		"Letter Head-grain_program",
		"FCRM Note-custom_lsq_activity_id",
		# The SKU's plan length and the sale row's dates — renewal is derived from the two, never typed. By name, not dt-in: crm owns the product catalog and a vacuum would sweep its own fields the day it adds one.
		"CRM Product-custom_duration_days",
		# A SKU belongs to a product line: the axes make the catalog scope itself, exactly as they do on a lead.
		"CRM Product-custom_vertical",
		"CRM Product-custom_group",
		"CRM Product-custom_current_program",
		"CRM Products-custom_start_date",
		"CRM Products-custom_renewal_date",
		# A B2B sale is invoiced, so the line carries its invoice — the transaction and what was bought are one row.
		"CRM Products-custom_invoice_no",
		"CRM Products-custom_invoice_date",
		# The contract a Facebook form's leads are created against — the ONE place its grain and field set are declared.
		"Lead Sync Source-routing_section",
		"Lead Sync Source-api_mapping",
		# The app a source is read through: its token and Graph settings, since a source holds no credential.
		"Lead Sync Source-facebook_app",
		# Provenance of the stored Page token, not ownership: a Business owns Pages and apps alike.
		"Facebook Page-facebook_app",
		# The app a form's Page is read through, fetched from the Page, so a list of several apps' forms can be told apart.
		"Facebook Lead Form-facebook_app",
		# What Meta says about the form, written only by discovery.store_meta_state; the source carries its form's status.
		"Facebook Lead Form-meta_status",
		"Facebook Lead Form-meta_leads_count",
		"Lead Sync Source-meta_status",
		# What a SKU includes, so a plan's services are a property of the product and not typed per sale.
		"CRM Product-custom_diet_services",
		"CRM Product-custom_physio_services",
		# The device a sale shipped and how it was paid — facts about the line, which crm's own row has nowhere to put.
		"CRM Products-custom_cgm_brand",
		"CRM Products-custom_sensor_count",
		"CRM Products-custom_transmitter_count",
		"CRM Products-custom_payment_id",
		"CRM Products-custom_payment_date",
		# The migrated note's id in the source system — the idempotency key beside custom_lsq_activity_id.
		"FCRM Note-custom_external_id",
		# The media half of a WhatsApp message: an image can arrive after the text or never, so the row carries the artifact's state and its retry clock.
		"WhatsApp Message-custom_media_state",
		"WhatsApp Message-custom_media_type",
		"WhatsApp Message-custom_media_ref",
		"WhatsApp Message-custom_media_attempts",
		"WhatsApp Message-custom_media_next_attempt_at",
		# The patient a workflow-raised ticket is about, and the partner ticket API's grain fence + caller label.
		"HD Ticket-custom_lead",
		"HD Ticket-custom_vertical",
		"HD Ticket-custom_group",
		"HD Ticket-custom_current_program",
		# A ticket type may belong to one business line; blank means every line, and a ticket picker offers only the types its grain covers.
		"HD Ticket Type-custom_grain_section",
		"HD Ticket Type-custom_vertical",
		"HD Ticket Type-custom_column_break_group",
		"HD Ticket Type-custom_group",
		"HD Ticket Type-custom_column_break_program",
		"HD Ticket Type-custom_program",
		"HD Ticket-custom_external_id",
		"HD Ticket-custom_ticket_source",
		"HD Ticket-custom_ticket_sub_type",
		"HD Ticket-custom_ticket_bucket",
		"HD Ticket-custom_internal_team",
		"HD Ticket-custom_resolution_reason",
		# The staff member who submitted a support-form ticket for the patient; the form's Guest owner cannot say who, and raised_by is the patient.
		"HD Ticket-custom_staff_email",
		"HD Ticket-custom_staff_name",
		"HD Ticket Comment-custom_external_id",
		# Partner API ticket comments live in core Comment since Helpdesk v1.31.0, and carry the caller's label there.
		"Comment-custom_external_id",
		# A Facebook question's answer set, held as text: the form declares its own options and no master can.
		"Facebook Lead Form Question-options",
		# The helpdesk switchboard's Tatva tab: the sub type priority switch, and the emails that never get a contact.
		"HD Settings-custom_tatva_connect_tab",
		"HD Settings-custom_ticket_priority_section",
		"HD Settings-custom_apply_sub_type_priority",
		"HD Settings-custom_contacts_section",
		"HD Settings-custom_create_contact_from_email",
		"HD Settings-custom_contacts_column",
		"HD Settings-custom_no_contact_emails",
		# A rep's bell types, push switch and push types, the same shape as frappe's own email list on the same per-user row, and their task-reminder lead time.
		"Notification Settings-push_section",
		"Notification Settings-enable_push_notifications",
		"Notification Settings-push_notification_types",
		"Notification Settings-push_notification_types_html",
		"Notification Settings-bell_section",
		"Notification Settings-bell_notification_types",
		"Notification Settings-bell_notification_types_html",
		"Notification Settings-due_soon_lead",
		"Notification Settings-moving_soon_lead",
		"Notification Settings-work_waiting_lead",
		"Notification Settings-work_waiting_told_until",
		# The three reminder lead times in one row, in their own section.
		"Notification Settings-reminders_section",
		"Notification Settings-reminders_column",
		"Notification Settings-reminders_column_2",
		# A person's own quiet hours on their own tab: no push or email inside them (notifications/quiet_hours.py).
		"Notification Settings-quiet_tab",
		"Notification Settings-quiet_section",
		"Notification Settings-quiet_from",
		"Notification Settings-quiet_to",
		"Notification Settings-quiet_column",
		"Notification Settings-quiet_days_section",
		"Notification Settings-quiet_days",
		# Where push is on each bell row: Pending, Sent, Skipped with its reason, or Expired.
		"Notification Log-push_state",
	]]]},
	# Field-property overrides on CRM data-model doctypes (option-less profile Select fields -> free-text, so form-written values store AND display).
	{"dt": "Property Setter", "filters": [["name", "in", [
		# HD Ticket fields the HD Reports filter on: search_index keeps their single-column indexes through every schema sync (schema.py:311 drops one without it).
		"HD Ticket-contact-search_index", "HD Ticket-opening_date-search_index", "HD Ticket-resolution_date-search_index",
		# Helpdesk locks a ticket's description for everyone once set; an agent may correct one, and a customer is still refused by its own edit guard.
		"HD Ticket-description-set_only_once",
		# The ticket list's quick filters are ID, Subject, Source, Type, Sub Type, Bucket and Contact; stock offers Customer and not Type or Contact.
		"HD Ticket-customer-in_standard_filter", "HD Ticket-ticket_type-in_standard_filter", "HD Ticket-contact-in_standard_filter",
		# Each setup doctype's list and form menu offers Documentation: its handbook page (ours carry the field in their own JSON).
		"Assignment Rule-main-documentation", "CRM Fields Layout-main-documentation", "CRM Holiday List-main-documentation", "CRM Lead Source-main-documentation", "CRM Sales Hierarchy-main-documentation", "CRM Telephony Agent-main-documentation", "Connected App-main-documentation", "Contact-main-documentation", "Email Account-main-documentation", "Email Template-main-documentation", "Facebook Lead Form-main-documentation", "Facebook Page-main-documentation", "HD Customer-main-documentation", "HD Form Script-main-documentation", "HD Settings-main-documentation", "HD Team-main-documentation", "HD Ticket Priority-main-documentation", "HD Ticket Status-main-documentation", "HD Ticket Template-main-documentation", "HD Ticket Type-main-documentation", "Lead Sync Source-main-documentation", "User-main-documentation", "User Permission-main-documentation", "Web Template-main-documentation", "Webhook-main-documentation", "WhatsApp Account-main-documentation", "WhatsApp Templates-main-documentation",
		# Twilio and Exotel fields on crm's CRM Telephony Agent: this deployment calls through Acefone, so the form shows the rep and their extension per account.
		"CRM Telephony Agent-mobile_no-hidden",
		"CRM Telephony Agent-phone_nos-hidden",
		"CRM Telephony Agent-exotel_number-hidden",
		"CRM Telephony Agent-twilio_number-hidden",
		"CRM Telephony Agent-call_receiving_device-hidden",
		"CRM Telephony Agent-default_medium-hidden",
		# No transactional doctype mints its name from an application counter. A naming_series name comes
		# from ONE row in tabSeries whose lock is held until commit, so concurrent creates deadlock on it:
		# 1 of 32 survived a 32-way burst, against 32 of 32 with a hash. autoincrement stays as it is — it
		# uses MariaDB's own sequence, which releases immediately and does not deadlock. Masters and
		# CRM Call Log (whose id is the telephony provider's) are untouched.
		# See patches/hash_name_transactional_doctypes.py.
		# A dashboard is a role's, arranged by an operator: upstream's personal-dashboard fields render nowhere and are hidden rather than left as a trap.
		"CRM Dashboard-layout-hidden",
		"CRM Dashboard-user-hidden",
		"CRM Dashboard-private-hidden",
		"CRM Lead-main-autoname",
		"CRM Lead-main-naming_rule",
		# What a lead is SEARCHED by, declared where frappe reads it: get_search_fields is the answer the Smart View search and every native link search both ask, so neither holds a list of its own.
		"CRM Lead-main-search_fields",
		# A contact is searched by mobile and email as well as its name, in every native link picker.
		"Contact-main-search_fields",
		# Desk's New Contact opens the full form, whose save checks for an existing holder; the quick-entry pop-up skips form checks.
		"Contact-main-quick_entry",
		"CRM Deal-main-autoname",
		"CRM Deal-main-naming_rule",
		# P9: nivo_indication moved Plan -> Drug Program Profile; its free-text override follows the field (migration recreates here + drops the stale Plan ones).
		"CRM Drug Program Profile-nivo_indication-fieldtype",
		"CRM Drug Program Profile-nivo_indication-options",
		# A partner filename past varchar(140) is refused by MariaDB as a 500 with nothing stored; 255 is the ceiling every filesystem enforces anyway, and storage.file_names.fit trims the rare name beyond it.
		"File-file_name-length",
		# Facebook question label/key are Data(140); live Goodflip forms carry 292-char qualification questions. The key is FB's slug of the label, so it is always the same length and widens with it — truncating it would silently stop the field_data match. See docs/plans/2026-07-16-facebook-lead-sync-remediation.md.
		"Facebook Lead Form Question-label-fieldtype",
		"Facebook Lead Form Question-key-fieldtype",
		# The page token is derived from a long-lived User token and never expires on its own; it is stored encrypted, not as plaintext Small Text.
		"Facebook Page-access_token-fieldtype",
		# "Unconfigured Form": the crawl's word for a source pointing at a form Facebook no longer reports.
		"Failed Lead Sync Log-type-options",
		# Upstream defaults enabled to 1; every automation surface here ships dormant and the operator turns it on.
		"Lead Sync Source-enabled-default",
		# When a source last brought a lead, so a quiet one stands out in the list.
		"Lead Sync Source-last_synced_at-in_list_view",
		# Scoping fix: exclude the secondary (history) Link fields from User Permission matching so a scoped user is filtered by the CURRENT field only (else blank/different history HIDES valid in-scope leads).
		"CRM Lead-custom_previous_program-ignore_user_permissions",
		"CRM Lead-custom_origin_vertical-ignore_user_permissions",
		# Program is rep-editable within a line: drop its field-level lock (permlevel 1 -> 0); vertical + group stay permlevel 1 (only managers/integration move a lead between lines).
		"CRM Lead-custom_current_program-permlevel",
		# Identity fields (name/mobile/gender/dob) and lab results stay editable on the create form; see patches/drop_lead_identity_read_only.py and patches/unlock_lab_profile_fields.py.
		# custom_patient_id stays read-only: it is minted by the source-system API, never typed on create.
		"CRM Lead-custom_patient_id-read_only",
		"CRM Lab Profile-report_date-in_list_view",
		"CRM Lab Profile-hba1c-in_list_view",
		"CRM Lab Profile-fbs-in_list_view",
		"CRM Plan Profile-policy_number-in_list_view",
		"CRM Plan Profile-member_id-in_list_view",
		"CRM Plan Profile-payment_link-in_list_view",
		"CRM Plan Profile-plan_name-in_list_view",
		# Provider Bearer tokens are long JWTs (>300 chars); raise the token field's form length cap (300 -> 1000) so an operator can paste a real token (column is already TEXT — form-validation only).
		"WhatsApp Account-token-length",
		# Declutter: hide frappe_whatsapp's Meta-handshake fields we never use, so the form shows just our custom_webhook_token (values hidden, not dropped).
		"WhatsApp Account-webhook_verify_token-hidden",
		"WhatsApp Account-app_id-hidden",
		"WhatsApp Account-business_id-hidden",
		"WhatsApp Account-phone_id-hidden",
		"WhatsApp Account-version-hidden",
		# crm's tray types are Mention/Task/Assignment/WhatsApp; a missed call and a stage move are neither, so the Select is EXTENDED (never rewritten) and the SPA renders them with the default avatar.
		"CRM Notification-type-options",
		# insert_after moves a custom field, never a standard one — only field_order lifts upstream's url/token out of our ingress section into their own credentials section.
		"WhatsApp Account-main-field_order",
		"WhatsApp Account-url-label",
		"WhatsApp Account-url-description",
		"WhatsApp Account-token-label",
		"WhatsApp Account-token-description",
		# Provider + url + token is the minimum that can send; gated on the provider so an account with no adapter is never forced to carry another provider's fields.
		"WhatsApp Account-url-mandatory_depends_on",
		"WhatsApp Account-token-mandatory_depends_on",
		# Declutter WhatsApp Notification: hide Meta media/header/button/print fields our text-template path doesn't use, so the form shows just template + variable mapping + account.
		"WhatsApp Notification-code-hidden",
		"WhatsApp Notification-attach_document_print-hidden",
		"WhatsApp Notification-custom_attachment-hidden",
		"WhatsApp Notification-attach-hidden",
		"WhatsApp Notification-file_name-hidden",
		"WhatsApp Notification-header_type-hidden",
		"WhatsApp Notification-attach_from_field-hidden",
		"WhatsApp Notification-button_fields-hidden",
		# Insights stores a dashboard preview as a data URI, which overruns the Attach Image field it ships; Code holds it. Owned by the insights app, so it is named here and never swept.
		"Insights Dashboard v3-preview_image-fieldtype",
		# Email ships OFF like every other switch (invariant 6); frappe defaults all five to 1. A default decides what a NEW row is born with and never touches an existing one — patches/default_email_notifications_off baselines those, once, and the rep owns it after that.
		"Notification Settings-enable_email_notifications-default",
		"Notification Settings-enable_email_assignment-default",
		"Notification Settings-enable_email_mention-default",
		"Notification Settings-enable_email_share-default",
		"Notification Settings-enable_email_event_reminders-default",
		# The Desk form edits a Credit Weighted pool: its weights grid shows for it, and a workflow pool needs no assign condition.
		"Assignment Rule-weighted_users-depends_on",
		"Assignment Rule-weighted_users-mandatory_depends_on",
		"Assignment Rule-assign_condition-reqd",
		"Assignment Rule-assign_condition-mandatory_depends_on",
		# Members run full width with the engine's own state collapsed below: no column break, and Last User only where Round Robin reads it.
		"Assignment Rule-column_break_mkgo-hidden",
		"Assignment Rule-last_user-depends_on",
		"Assignment Rule-main-field_order",
		# The members grid runs full width, so five columns fit: user, weight, cap, paused, work shift.
		"Assignment Rule User-user-columns",
		"Assignment Rule User-weight-columns",
		# How a ticket was resolved is asked of a ticket that exists: a status means there is one, and the create form has none.
		"HD Ticket-resolution_details-depends_on",
		# Bookkeeping columns kept out of the report column picker: a name series, an SLA stamp, a provider's id and the dynamic-link pair a person never picks by hand.
		"CRM Lead-naming_series-report_hide",
		"CRM Lead-sla_creation-report_hide",
		"CRM Deal-naming_series-report_hide",
		"CRM Deal-sla_creation-report_hide",
		"CRM Call Log-id-report_hide",
		"CRM Call Log-medium-report_hide",
		"CRM Call Log-reference_doctype-report_hide",
		"CRM Task-reference_doctype-report_hide",
		"FCRM Note-reference_doctype-report_hide",
		# The Facebook ids a synced lead carries: the crawl's own keys, not a column anybody reports on.
		"CRM Lead-facebook_form_id-report_hide",
		"CRM Lead-facebook_lead_id-report_hide",
		# Upstream's own gender field is hidden from reports; the migrated one (custom_gender) is what every surface reads.
		"CRM Lead-gender-report_hide",
		# A dynamic link reads as what it always points at here, so the column says Lead rather than the doctype's word.
		"CRM Call Log-reference_docname-label",
		"CRM Task-reference_docname-label",
		"FCRM Note-reference_docname-label",
		# Option-less Selects on migrated columns become Autocomplete, so a value LeadSquared carried both stores and displays.
		"CRM Lead-custom_age_group-fieldtype",
		"CRM Lead-custom_gender-fieldtype",
		# Upstream's source token is neither required nor shown: the CRM Facebook App holds the one credential.
		"Lead Sync Source-access_token-reqd",
		"Lead Sync Source-access_token-hidden",
	]]]},
	# NOTE: only schema-as-code ships as fixtures (Custom Field columns + Property Setter overrides); business/master DATA is NOT seeded — it ships as manual db-seeds/ SQL the operator runs, so the app comes up DORMANT (CRM City is the one intrinsic exception, via seed_india_cities).
	# WhatsApp capability roles — definitions only (name-filtered so export never vacuums other roles); ship DORMANT, assigned to nobody. Operator grants them. See tatva_connect.whatsapp.roles.
	{"dt": "Role", "filters": [["name", "in", [whatsapp_roles.WHATSAPP_USER, whatsapp_roles.WHATSAPP_ADMIN]]]},
	# The notice types crm's notify_user writes to frappe's Notification Log, whose `type` links here; Assignment, Mention and Share are frappe's own.
	{"dt": "Notification Type", "filters": [["name", "in", list(notification_types.SHIPPED)]]},
]

# WhatsApp capability policy (the ONE brain) — the crm fork's validate_access() reads this hook to
# decide who may use WhatsApp, so the allow-list lives here, not in the fork. See whatsapp/roles.py.
whatsapp_capability_roles = whatsapp_roles.CAPABILITY_ROLES

# Surface visibility (the ONE rule) — the crm fork's get_boot() calls this to put the answer on the page it
# already serves, so the menu is correct at first paint with no gate call. See access/surfaces.py.
crm_surfaces = "tatva_connect.access.surfaces.my_surfaces"

# Apps
# ------------------

# Hard deps: we override frappe_whatsapp doctypes and extend crm; declaring them enforces install order so the custom_field fixture never aborts and drops the CRM Lead fields.
required_apps = ["crm", "frappe_whatsapp"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "tatva_connect",
# 		"logo": "/assets/tatva_connect/logo.png",
# 		"title": "Tatva Connect",
# 		"route": "/tatva_connect",
# 		"has_permission": "tatva_connect.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/tatva_connect/css/tatva_connect.css"
# Shared Desk helpers for the webhook account forms (token generator + URL banner); both account Client Scripts call this one asset.
# A bundle, not a raw /assets path: esbuild hashes the filename, so a deploy can never leave a browser on a cached copy.
app_include_js = "tatva_connect.bundle.js"

# The rendered-page door to the app's boot bag: frappe's own context hook, so no line of crm/www/crm.py moves.
update_website_context = "tatva_connect.api.boot.website_context"

# include js, css files in header of web template
# web_include_css = "/assets/tatva_connect/css/tatva_connect.css"
# web_include_js = "/assets/tatva_connect/js/tatva_connect.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "tatva_connect/public/scss/website"

# include js, css files in header of web form
# (none — intake bot defence is server-side rate limiting, NOT a client widget; no DOM code)
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
app_include_icons = ["/assets/tatva_connect/icons/tatva-duotone.svg"]

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# The "Task Form" Print Format reads a task's tabs, sections, columns and shown answers through this.
jinja = {"methods": ["tatva_connect.activity.task_print.task_print_layout"]}

# Installation
# ------------

# before_install = "tatva_connect.install.before_install"
# Fresh-install seeding runs on `after_sync`, declared beside `after_migrate` above — NOT on `after_install`, which fires BEFORE sync_fixtures and would run the chain against fields that do not exist yet. This comment said the opposite for months: `install-app` never fires `after_migrate` (migrate.py:202 is its only caller), so a fresh site ran NONE of it.
# after_install = "tatva_connect.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "tatva_connect.uninstall.before_uninstall"
# after_uninstall = "tatva_connect.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "tatva_connect.utils.before_app_install"
# after_app_install = "tatva_connect.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "tatva_connect.utils.before_app_uninstall"
# after_app_uninstall = "tatva_connect.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "tatva_connect.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways (the active hooks live up top, near the other overrides).

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"tatva_connect.tasks.all"
# 	],
# 	"daily": [
# 		"tatva_connect.tasks.daily"
# 	],
# 	"hourly": [
# 		"tatva_connect.tasks.hourly"
# 	],
# 	"weekly": [
# 		"tatva_connect.tasks.weekly"
# 	],
# 	"monthly": [
# 		"tatva_connect.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "tatva_connect.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "tatva_connect.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "tatva_connect.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# CRM Call Media holds a call's artifact state and points at the File holding its audio. That pointer must never be able to REFUSE a delete: the blob's life is the call's life (M1), so deleting a call has to reach `File.on_trash` and reclaim the bytes, and a Link check would leave patient audio in the container for ever. Frappe's own hook for exactly this, and the same reason Communication and ToDo are on core's list.
# A derived execution record must not PIN the record it is about: the journey/event Dynamic Links to the subject made frappe refuse to delete any lead that had ever entered a workflow. The journeys are stopped on the lead's own on_trash first, and the event inbox is aged out by its reaper.
# A visit audit is the compliance trail and outlives the task it names, so it never refuses that task's delete.
# A Smart Setup's verdict and export rows name records as history, so they never refuse a delete: a restore removes what its apply created.
# Analytics facts and summaries are derived and rebuilt by their jobs, so a row never blocks deleting the record it was read from.
ignore_links_on_delete = ["CRM Call Media", "CRM Workflow Journey", "CRM Workflow Signal", "CRM Visit Audit", "Tatva Smart Setup",
                          "Tatva Call Fact", "Tatva Call Summary", "Tatva Lead Allocation Fact", "Tatva Pool Backlog Summary",
                          "Tatva Shift Activity Fact"]

# Request Events
# ----------------
# Observability: stamp a monotonic start on every request; the after_request logger reads it to compute latency for watched endpoints.
before_request = [
	"tatva_connect.observability.capture.stamp_start",
	# frappe_whatsapp rebuilds its notification map on each of its ELEVEN wildcard doc_events; memoise it for the request.
	"tatva_connect.whatsapp.notification_map.install",
	# A SCORM tree is a cache of its File, not storage: rebuild it from the blob when the disk no longer has it.
	"tatva_connect.storage.scorm_rehydrate.install",
]
# Rewrite framework-layer errors on partner-API paths into the unified error contract, then log one raw row per partner-API/webhook hit (runs last); both no-op for other endpoints.
after_request = [
	"tatva_connect.api._base.normalise_partner_response",
	# The same rewrite for the MCP endpoint, into its JSON-RPC envelope; a Guest's 403 answers 401 with a `token` challenge.
	"tatva_connect.mcp.server.normalise_mcp_response",
	"tatva_connect.observability.capture.log_request",
	# M2: delete the temp copies get_full_path() hydrated for this request — the other half of "cached per request".
	"tatva_connect.storage.file_override.discard_hydrated",
	# Last, because it commits: every refusal a visitor meets on an intake form becomes one Error Log row.
	"tatva_connect.intake.guards.log_refusal",
]

# Job Events
# ----------
# A worker saves documents too, so it pays the same per-event map rebuild a request does.
before_job = [
	"tatva_connect.whatsapp.notification_map.install",
]

# M2: a worker hydrates too (offload, imports, exports) — the same cleanup, or the bytes outlive the job.
after_job = [
	"tatva_connect.storage.file_override.discard_hydrated",
	# frappe closes Chromium after a PDF but not after a screenshot, so a preview job left one running in the worker.
	"tatva_connect.infrastructure.chromium.close_after_job",
]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# A connected AI agent's OAuth token reaches the MCP endpoint only; nginx checks the path, this checks the `cmd` that would sidestep it.
auth_hooks = ["tatva_connect.mcp.server.refuse_bearer_cmd"]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# NO default_log_clearing_doctypes hook: LogSettings.validate() re-appends every hooked doctype (add_default_logtypes), so the hook would defeat the activators' deregistration and run retention while the toggle is off. capture.apply_logging and file_screening.apply_scan_logging own this, tied to the operator toggle.

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

