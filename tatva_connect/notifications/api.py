"""Whitelisted endpoints the CRM SPA calls: the rep's own notification settings (system, email, push on frappe's per-user Notification Settings) and this browser's FCM enrolment."""
import json

import frappe
from frappe.utils import cint, get_system_timezone, get_time, now_datetime

from tatva_connect.access.ledger import AGENT_MANAGER, SALES_MANAGER
from tatva_connect.notifications import dispatch, sender, types
from tatva_connect.utils import CheckReport, app_script, is_desk_user, spend_rate_limit

SETTINGS = "CRM Push Settings"
SUBSCRIPTION = "CRM Push Subscription"

_RATE_LIMIT_MESSAGE = "Too many requests. Please try again in a minute."


def _throttle(counter, limit):
	"""Rate-limit per signed-in caller (frappe's decorator keys on IP, one budget per office line); silent outside a request."""
	if frappe.request:
		spend_rate_limit(f"push-rl:{counter}", frappe.session.user, limit, 60, _RATE_LIMIT_MESSAGE)



# ── The user's notification settings: ONE row, frappe's own per-user `Notification Settings` ──────────

USER_SETTINGS = "Notification Settings"
_MASTER = "enabled"  # frappe's own master: off, no Notification Log is written, so no bell, email or push
_EMAIL_MASTER = "enable_email_notifications"
PUSH_MASTER = "enable_push_notifications"  # ours, beside frappe's email master
# A channel's types are a list of Notification Types on the user's row: frappe's own for email, the same shape for push.
EMAIL_TYPES_FIELD, PUSH_TYPES_FIELD = "email_notification_types", "push_notification_types"
BELL_TYPES_FIELD = "bell_notification_types"  # the notices we write reach the bell only when ticked here, as email and push do
LEAD_FIELD = "due_soon_lead"  # the rep's own task-reminder lead time, its options read as `N unit(s)`
LEAD_DEFAULT_MINUTES = 60  # a rep who never picked one hears an hour ahead
MOVING_LEAD_FIELD = "moving_soon_lead"  # the rep's own warning lead time before an unworked record moves, in the same `N unit(s)` wording
MOVING_DEFAULT_MINUTES = 10  # a rep who never picked one hears ten minutes ahead
WAITING_LEAD_FIELD = "work_waiting_lead"  # a manager's own wait before they hear that work sits with nobody to take it
WAITING_DEFAULT_MINUTES = 30  # a manager who never picked one hears after half an hour
WAITING_TOLD_FIELD = "work_waiting_told_until"  # the newest waiting record this manager was already told about
# Who hears that work waits with nobody to take it, by the kind of record: the managers of its line.
WAITING_ROLES = {"CRM Lead": SALES_MANAGER, "HD Ticket": AGENT_MANAGER}
_MINUTES_PER = {"minute": 1, "hour": 60, "day": 1440}
_TYPE_KEY = "{field}::{type}"  # a cell's key in the SPA payload, so one type on two channels never collides
# The CRM's notices, in the app's wording; Helpdesk's own types stay out of this grid.
_TYPES = (
	("Assignment", "Assignment", "A lead, task or ticket is assigned to you."),
	("Mention", "Mention", "A colleague tags you in a comment."),
	("Share", "Share", "A colleague shares a lead or a view with you."),
	(types.WHATSAPP, "WhatsApp message", "A patient writes on one of your leads."),
	(dispatch.MISSED_CALL, "Missed call", "One of your leads called and nobody answered."),
	(dispatch.TASK_DUE_SOON, "Task due soon", "A task of yours is about to fall due."),
	(dispatch.TASK_OVERDUE, "Task overdue", "A task of yours is past its due date."),
	(dispatch.LEAD_MOVING_SOON, "Work moving soon", "A lead or ticket of yours moves to someone else soon unless you work it: start its task or call the lead, reply on the ticket or change its status."),
	(dispatch.LEAD_MOVED, "Work moved", "A lead or ticket of yours moved to someone else because it was not worked in time."),
	(dispatch.WORK_WAITING, "Work waiting", "Leads or tickets in your lines wait in a pool with nobody here to take them."),
	(dispatch.EVALUATION_DONE, "Evaluation done", "Calls you sent for AI evaluation are scored."),
)
# The rows an agent can receive, for Helpdesk's own settings page; the CRM's page asks for no app and keeps every row.
_APP_TYPES = {"helpdesk": {"Assignment", "Mention", dispatch.TASK_DUE_SOON, dispatch.TASK_OVERDUE, dispatch.LEAD_MOVING_SOON, dispatch.LEAD_MOVED, dispatch.WORK_WAITING}}
# A notice only some roles can receive is offered only to them; every other row is everyone's.
_TYPE_ROLES = {dispatch.WORK_WAITING: set(WAITING_ROLES.values())}
# A feature with no Notification Type keeps its own email checkbox (frappe's `is_email_enabled_for_feature`); it has no push.
_EMAIL_FEATURES = (("enable_email_event_reminders", "Meeting reminder", "Before a meeting you are invited to."),)


def _my_notification_settings(for_update=False):
	"""The caller's own row, created on first read so the doctype defaults decide its ship-state."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	if not frappe.db.exists(USER_SETTINGS, user):
		from frappe.desk.doctype.notification_settings.notification_settings import (
			create_notification_settings,
		)

		create_notification_settings(user)
	return frappe.get_doc(USER_SETTINGS, user, for_update=for_update)


def start_ours_off(doc, method=None):
	"""Notification Settings before_insert: frappe pre-ticks every type for email; the notices we write start unticked there, as on bell and push."""
	doc.set(EMAIL_TYPES_FIELD, [r for r in doc.get(EMAIL_TYPES_FIELD) if r.notification_type not in dispatch.TYPES])


def _switch(key, label, description, enabled):
	return {"fieldname": key, "label": frappe._(label), "description": frappe._(description), "enabled": bool(enabled)}


def _cell(key, enabled):
	return {"fieldname": key, "enabled": bool(enabled)}


def _chosen(doc, field) -> set:
	return {r.notification_type for r in doc.get(field)}


def _grid(doc, app=None):
	"""One row per notice of the app's page, with an email and a push cell; a notice we write is `available` only while the switch is on."""
	emailed, pushed, belled, armed = _chosen(doc, EMAIL_TYPES_FIELD), _chosen(doc, PUSH_TYPES_FIELD), _chosen(doc, BELL_TYPES_FIELD), dispatch.armed()
	roles = set(frappe.get_roles(doc.name))
	rows = [
		{
			"type": t, "label": frappe._(label), "description": frappe._(desc), "available": armed or t not in dispatch.TYPES,
			"email": _cell(_TYPE_KEY.format(field=EMAIL_TYPES_FIELD, type=t), t in emailed),
			"push": _cell(_TYPE_KEY.format(field=PUSH_TYPES_FIELD, type=t), t in pushed),
			# Only the notices we write have a bell tick; frappe's and crm's own reach the bell as they always have.
			"bell": _cell(_TYPE_KEY.format(field=BELL_TYPES_FIELD, type=t), t in belled) if t in dispatch.TYPES else None,
		}
		for t, label, desc in _TYPES
		if (t not in _TYPE_ROLES or _TYPE_ROLES[t] & roles) and t in _APP_TYPES.get(app, {t})
	]
	if app in _APP_TYPES:
		return rows  # the features below are the CRM's own
	features = [
		{"type": f, "label": frappe._(label), "description": frappe._(desc), "available": True, "email": _cell(f, doc.get(f)), "push": None, "bell": None}
		for f, label, desc in _EMAIL_FEATURES
	]
	return rows + features


def minutes(option):
	"""Minutes an `N unit(s)` option spells (`1 hour` -> 60); None for any other wording."""
	number, _sep, unit = (option or "").partition(" ")
	per = _MINUTES_PER.get(unit.rstrip("s"))
	return cint(number) * per if number.isdigit() and per else None


def lead_options(field=LEAD_FIELD) -> list:
	"""The lead times the field itself declares, in order."""
	return [o for o in (frappe.get_meta(USER_SETTINGS).get_field(field).options or "").split("\n") if o]


def _lead(doc, field=LEAD_FIELD, default_minutes=LEAD_DEFAULT_MINUTES):
	"""The rep's lead time, shown as the option in effect: a rep who never picked one sees the default they get."""
	options = lead_options(field)
	default = next((o for o in options if minutes(o) == default_minutes), "")
	return {"fieldname": field, "value": doc.get(field) or default, "options": [{"label": frappe._(o), "value": o} for o in options]}


def _hhmm(value):
	return get_time(value).strftime("%H:%M") if value is not None else ""  # 00:00 reads back as a falsy timedelta


def _quiet(doc):
	"""The person's quiet hours as the screen shows them: From and To as HH:MM, the chosen days, and the time zone they are read in."""
	from tatva_connect.notifications import quiet_hours as q

	days = [d for d in q.WEEK if d in {r.day for r in doc.get(q.DAYS)}]
	return {
		"on": q.is_on(doc.get(q.FROM), doc.get(q.TO), days),
		"from": _hhmm(doc.get(q.FROM)), "to": _hhmm(doc.get(q.TO)), "days": days,
		"time_zone": frappe.get_cached_value("User", doc.name, "time_zone") or get_system_timezone(),
		"available": dispatch.armed(),
	}


@frappe.whitelist()
def get_my_notification_settings(app=None):
	"""The caller's masters, the notice × channel grid and their reminder lead time — one row, one read; `app` keeps the grid to the notices that app's users receive."""
	doc = _my_notification_settings()
	can_push = dispatch.armed() and sender.configured()
	return {
		"master": _switch(_MASTER, "System notifications", "Your bell in the CRM, and every email and push alert sent from it.", doc.get(_MASTER)),
		"email": _switch(_EMAIL_MASTER, "Email", "Send the notices you tick below to your email.", doc.get(_EMAIL_MASTER)),
		"push": {
			**_switch(PUSH_MASTER, "Push", "Send the notices you tick below as alerts to your phone and desktop.", doc.get(PUSH_MASTER)),
			"available": can_push,
			# Every notice counts, whichever app asks: the CRM and Helpdesk share one browser registration, so neither may drop it for the other.
			"wanted": bool(can_push and doc.get(_MASTER) and doc.get(PUSH_MASTER) and any(row["push"] and row["push"]["enabled"] for row in _grid(doc))),
		},
		"bell": {"label": frappe._("Bell"), "description": frappe._("Show the notices you tick below in your bell. One ticked for email or push shows here too.")},
		"grid": _grid(doc, app),
		"lead": _lead(doc),
		"moving_lead": _lead(doc, MOVING_LEAD_FIELD, MOVING_DEFAULT_MINUTES),
		"waiting_lead": _lead(doc, WAITING_LEAD_FIELD, WAITING_DEFAULT_MINUTES) if _TYPE_ROLES[dispatch.WORK_WAITING] & set(frappe.get_roles(doc.name)) else None,
		"quiet": _quiet(doc),
	}


@frappe.whitelist()
def get_bell_types():
	"""The notices a person ticks for their bell: only the ones we write; frappe's and crm's own always reach it."""
	return list(dispatch.TYPES)


@frappe.whitelist(methods=["POST"])
def save_my_notification_settings(values, app=None):
	"""Write only the switches sent onto the caller's OWN row, locked so rapid toggles queue rather than collide, and answer with the row as stored."""
	if isinstance(values, str):
		values = json.loads(values)  # ALLOWLIST 2026-08-15: keep raw — surfaces a clean error on a malformed payload; parse_json won't raise.
	values = values or {}
	doc = _my_notification_settings(for_update=True)
	for fieldname in {_MASTER, _EMAIL_MASTER, PUSH_MASTER, *(f for f, _, _ in _EMAIL_FEATURES)} & values.keys():
		doc.set(fieldname, int(bool(values[fieldname])))
	for field in {LEAD_FIELD, MOVING_LEAD_FIELD, WAITING_LEAD_FIELD} & values.keys():
		doc.set(field, values[field] or None)  # the field's own Select validation refuses a value it does not offer
	_set_quiet(doc, values)
	for field in (EMAIL_TYPES_FIELD, PUSH_TYPES_FIELD, BELL_TYPES_FIELD):
		sent = {t: values[k] for t, _, _ in _TYPES if (k := _TYPE_KEY.format(field=field, type=t)) in values}
		if sent:  # a type outside the CRM grid (ticked in Desk) is kept as it was
			chosen = (_chosen(doc, field) - sent.keys()) | {t for t, on in sent.items() if on}
			doc.set(field, [{"notification_type": t} for t in sorted(chosen)])
	doc.save()  # authz-ok: tier-c — rides frappe's own Notification Settings.has_permission (own row only)
	return get_my_notification_settings(app)


def _set_quiet(doc, values):
	"""The quiet hours sent: From and To (blank clears them; the Time field validates the rest) and the days, kept to the seven."""
	from tatva_connect.notifications import quiet_hours as q

	for field in {q.FROM, q.TO} & values.keys():
		doc.set(field, values[field] or None)
	if q.DAYS in values:
		chosen = set(values[q.DAYS] or ())
		doc.set(q.DAYS, [{"day": d} for d in q.WEEK if d in chosen])


# ── Device registration (FCM transport enrolment) ─────────────────────────────────────


@frappe.whitelist()
def push_client():
	"""The one browser push layer every app loads (CRM, Helpdesk), versioned as presence's is; None for anyone but a desk user."""
	return {"url": app_script("push.js")} if is_desk_user() else None


@frappe.whitelist(methods=["POST"])
def register_token(fcm_token, device_label=None):
	"""Bind this browser's FCM token to the caller; a shared machine's token deliberately changes hands so the last rep's pushes stop."""
	_throttle("register", 20)
	user = frappe.session.user
	if not fcm_token or user == "Guest":
		return {"ok": False}

	name = frappe.db.get_value(SUBSCRIPTION, {"fcm_token": fcm_token}, "name")
	if name:
		doc = frappe.get_doc(SUBSCRIPTION, name)
		doc.user = user  # the browser changed hands; the row follows it (see the docstring)
		doc.device_label = device_label or doc.device_label
		doc.last_seen = now_datetime()
		doc.save(ignore_permissions=True)  # authz-ok: tier-c — the row is pinned to session.user; the previous owner is unsubscribed by the same write, never left pointing at a browser they no longer hold
	else:
		frappe.get_doc(
			{
				"doctype": SUBSCRIPTION,
				"user": user,
				"fcm_token": fcm_token,
				"device_label": device_label,
				"last_seen": now_datetime(),
			}
		).insert(ignore_permissions=True)  # authz-ok: tier-c — self-scoped: user pinned to session.user; creates only the caller's own device row
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def unregister_token(fcm_token):
	"""Drop the caller's own device row for this token; scoped to the session user."""
	name = frappe.db.get_value(SUBSCRIPTION, {"fcm_token": fcm_token, "user": frappe.session.user}, "name")
	if name:
		frappe.delete_doc(SUBSCRIPTION, name, ignore_permissions=True, force=True)  # authz-ok: tier-c — self-scoped: name resolved with {user: session.user}, deletes only the caller's own device row
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def validate_push_config():
	"""Prove the push config against Firebase by minting a fresh OAuth token, the step every send makes."""
	_throttle("validate", 10)
	frappe.only_for("System Manager")
	settings = frappe.get_cached_doc(SETTINGS)
	report = CheckReport()
	check = report.check

	info = sender._service_account_info()
	if not check("Service account JSON parses", bool(info), "" if info else "Blank, or neither JSON nor base64-of-JSON."):
		return report.as_dict()
	check("Service account names a project", bool(info.get("project_id")), info.get("project_id") or "No project_id inside the key.")
	check("Service account identity", True, info.get("client_email") or "")

	frappe.cache().delete_value(sender._ACCESS_TOKEN_CACHE_KEY)
	token = sender._access_token(info)
	if not check("Firebase accepts the key (OAuth token minted)", bool(token), "" if token else "Firebase refused it — the key is wrong, revoked, or the project is disabled."):
		return report.as_dict()

	web_api_key = settings.get_password("web_api_key", raise_exception=False)
	vapid = settings.get_password("vapid_key", raise_exception=False)
	for label, value in (
		("Web API Key", web_api_key),
		("Auth Domain", settings.web_auth_domain),
		("Project ID", settings.web_project_id),
		("Messaging Sender ID", settings.web_messaging_sender_id),
		("Web App ID", settings.web_app_id),
		("VAPID Key", vapid),
	):
		check(f"{label} filled", bool(value), "" if value else "The browser cannot register for push without it.")

	same_project = settings.web_project_id == info.get("project_id")
	check(
		"Browser config and service account name the SAME project",
		same_project,
		"" if same_project else f"Browser says '{settings.web_project_id}', the key says '{info.get('project_id')}' — a push would be refused as a sender mismatch.",
	)

	devices = frappe.db.count(SUBSCRIPTION, {"user": frappe.session.user})
	check(
		"This user has a registered device",
		devices > 0,
		f"{devices} device(s)." if devices else "Sign in to the CRM, turn on Push in Notifications settings with a notice ticked, and allow this browser to notify.",
	)

	return report.as_dict()


@frappe.whitelist(methods=["POST"])
def send_test_push():
	"""Push a real message to the caller's own devices, through the SAME sender every event uses."""
	_throttle("test-send", 5)
	frappe.only_for("System Manager")
	tokens = sender.devices([frappe.session.user]).get(frappe.session.user)
	if not tokens:
		return {"ok": False, "sent": 0, "detail": "No device is registered for you — sign in to the CRM, turn on Push in Notifications settings with a notice ticked, and allow this browser to notify."}
	sender.send_to_tokens(
		tokens,
		title="TatvaCare CRM",
		body="Test push — your Firebase credentials work.",
		data={"route": "/crm"},
	)
	return {"ok": True, "sent": len(tokens), "detail": f"Sent to {len(tokens)} device(s). Nothing arriving means the browser blocked notifications, or the device token is stale (it is pruned automatically)."}


@frappe.whitelist()
def get_web_config():
	"""The browser SDK's Firebase web config and VAPID key; `enabled` once the switch is on and both keys are filled, so no browser registers while push cannot send."""
	if not dispatch.armed():
		return {"enabled": False}
	s = frappe.get_cached_doc(SETTINGS)
	api_key = s.get_password("web_api_key", raise_exception=False)
	vapid_key = s.get_password("vapid_key", raise_exception=False)
	return {
		"apiKey": api_key,
		"authDomain": s.web_auth_domain,
		"projectId": s.web_project_id,
		"messagingSenderId": s.web_messaging_sender_id,
		"appId": s.web_app_id,
		"vapidKey": vapid_key,
		"enabled": bool(api_key and vapid_key),
	}
