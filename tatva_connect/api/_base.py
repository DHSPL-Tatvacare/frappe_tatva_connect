"""Shared foundation for the gated partner API — entity-agnostic plumbing.

The partner contract is config-driven by ONE `CRM Lead API Mapping` row per partner
(partner_user, enabled, source, vertical, crm_group, program, allowed_programs,
allowed_fields). That SINGLE enabled mapping + its grain governs EVERY entity API —
leads, activities, files, calls — via the SAME `_resolve_caller`. A partner enabled
for a grain can use every entity API for that grain with the SAME API key. There is
NO per-entity enablement; this module is the one brain all entity modules call.

Holds:
  * `_resolve_caller`  — (user, mapping-or-None, is_sysmgr); 403 if neither
  * `_norm_phone`      — phone normaliser
  * `_ok` / `_fail`    — unified success / failure response writers
  * `checked_code`     — the closed-vocabulary gate every `error.code` writer passes through
  * `throw_field`      — the ONE refusal that names the offending input in `error.fields`
  * `cast_declared` + `cast_declared_row` + `DECLARED_TYPES` — the ONE type contract: a value must be
    a value OF the type the schema already publishes for its field, or the call is refused by name
  * `_classify` + `_ERROR_MAP` — exception -> (code, http, message, fields, detail)
  * `request_error`    — the ONE error verdict for this request, for observability to read
  * `_api`             — endpoint decorator (rate limit + unified-error wrapper)
  * `_cfg`             — cached read of the CRM Partner API Settings Single (DEFAULTS + 0-rules)
  * `_rate_check`      — per-token + global token-bucket limiter (cost = records)
  * `_bulk_rate_check` — the SEPARATE bulk bucket: how many bulk writes may be in flight (capacity 1)
  * `_run_bulk`        — per-record savepoint -> partial success (writes)
  * `_bulk_read`       — per-record read -> the SAME partial-success envelope (reads)
  * `_list_ok`         — the ONE list envelope every entity emits
  * `_page`            — the ONE limit/offset clamp every list endpoint calls
  * `_order_by`        — the ONE order string, ending on the unique leaf so pages stay disjoint
  * `_read_list`       — parse a JSON-list request arg
  * `normalise_partner_response` — after_request gateway-error normaliser
  * `resolve_lead`     — the ONE grain-scoped lead resolver every entity API calls
  * `EXTERNAL_ID_FIELD` + `stamp_external_id` — the caller's own label (never an address)
"""
import contextlib
import functools
import hashlib
import time
from collections import Counter
from http import HTTPStatus

import frappe
from frappe import _
from frappe.model import (
	child_table_fields,
	data_fieldtypes,
	default_fields,
	optional_fields,
	table_fields,
)
from frappe.utils import (
	add_to_date,
	cint,
	cstr,
	get_datetime,
	get_time,
	getdate,
	make_filter_tuple,
	now_datetime,
	sbool,
)

from tatva_connect import automation
from tatva_connect.taxonomy import grain
from tatva_connect.utils import date_value
from tatva_connect.whatsapp.phone import to_e164

# -- identity ----------------------------------------------------------------
# Every record is addressed by `name`, the primary key of its underlying table. `external_id` is the
# caller's own label: one column across every entity, optional, stored and echoed back, never
# interpreted and never resolved by. Retry safety is the Idempotency-Key header, and nothing else.
EXTERNAL_ID_FIELD = "custom_external_id"

# The ONE action vocabulary every endpoint reports. No entity invents its own verb.
ACTION_CREATED = "created"
ACTION_UPDATED = "updated"
ACTION_FETCHED = "fetched"
ACTION_DELETED = "deleted"


def throw_field(message, fields, exc=frappe.ValidationError, title=None):
	"""Refuse a request and NAME the inputs that caused it, in `error.fields` — the ONE way this API
	says which key was wrong.

	frappe.throw() carries a message and nothing else (its other parameters are Desk-dialog hints), so
	the offending fieldnames ride on the exception and `_classify` lifts them onto the envelope. Every
	refusal that is ABOUT a specific input goes through here — a caller should never have to parse
	English prose to learn which key it sent wrong. `fields` is a list; there is no scalar form.

	`title` is frappe.throw's own Desk-dialog heading and never reaches the API envelope; it is carried
	so a rule that fires on BOTH surfaces keeps its Desk dialog while gaining `error.fields`."""
	e = exc(message)
	e.fields = fields
	frappe.throw(message, e, title=title)


def throw_by_audience(desk_message, api_message, fields, exc=frappe.ValidationError, title=None):
	"""ONE refusal, worded for whoever is actually reading it — the seam for a rule that guards BOTH the
	Desk form and the partner API.

	The rule stays in one place and fires once; only the sentence differs, because the two audiences can
	take different actions. A rep can open the task and tick a box; an HTTP caller has no task list, no
	form and no button, and needs a field name and a call to make instead. Writing the rule twice so each
	surface could word it is what put a Desk dialog in an HTTP 400 body.

	`in_partner_lane` is the ONE answer to which lane this request is on, never re-derived."""
	if not in_partner_lane():
		frappe.throw(desk_message, exc, title=title)
	throw_field(api_message, fields, exc)


def in_partner_lane():
	"""True inside a gated partner-API request: `frappe.local.partner_ctx` is set by the @_api preamble and nowhere else."""
	return getattr(frappe.local, "partner_ctx", None) is not None


# -- shared refusals ---------------------------------------------------------
# One CONDITION reads identically in every lane. Each of these fires in two or three places (sync bulk,
# inline job, file payload), and each drifted into a differently-worded twin before it was named here.

def record_cap_message(limit, received, lane):
	"""The record-cap refusal, worded once for the sync call, the inline job and the file payload."""
	return _(
		"This {0} carries {1} records and at most {2} are accepted. Split it into batches of {2} or "
		"fewer and send them one after another."
	).format(lane, received, limit)


def base64_message():
	"""The base64 refusal, worded once for the single attach and the async job submit."""
	return _(
		"`content_base64` did not decode as base64. Send standard base64, padded to a multiple of four "
		"characters and with no line breaks."
	)


def file_size_message(limit_mb):
	"""The oversize-file refusal, worded once for the single attach and the async job submit."""
	return _(
		"The file is larger than the {0} MB limit. Send a file of {0} MB or less, or split it across "
		"more than one upload."
	).format(limit_mb)


def validate_external_id(doctype, external_id):
	"""Guard the caller's label before the entity writes anything — the one check every per-record core
	runs, so one input gets one answer. Three of the four entities write the label with db.set_value
	after the insert, which bypasses Document._validate_length()."""
	if not external_id:
		return
	field = frappe.get_meta(doctype).get_field(EXTERNAL_ID_FIELD)
	limit = (field.length if field else 0) or 0
	if limit and len(str(external_id)) > limit:
		throw_field(
			_("`external_id` holds {1} characters and at most {0} are stored. Send a label of {0} "
			  "characters or fewer.").format(limit, len(str(external_id))),
			["external_id"],
		)


def stamp_external_id(doctype, name, external_id):
	"""Store the caller's label on a row. No-op when the caller sent none (it is optional).
	The value MUST already have passed validate_external_id."""
	if not external_id:
		return
	frappe.db.set_value(doctype, name, EXTERNAL_ID_FIELD, external_id, update_modified=False)

# Field behavior (Google AIP-203). The one reserved set every partner endpoint shares: a partner
# may never send these (Frappe sets the audit and identity stamps). OUTPUT_ONLY means discoverable in
# a schema but ignored on write. Sourced from Frappe's own field lists so new standard fields are
# covered automatically.
# custom_substage and lead_owner are NOT here: each is an ordinary catalog field — a contract that ticks it may send it, one that does not cannot (an owner must be an enabled user the lead's grain entitles).
RESERVED_FIELDS = frozenset(default_fields) | frozenset(optional_fields) | frozenset(
	child_table_fields
)

BEHAVIOR_REQUIRED = "REQUIRED"
BEHAVIOR_OPTIONAL = "OPTIONAL"
BEHAVIOR_OUTPUT_ONLY = "OUTPUT_ONLY"
BEHAVIOR_IMMUTABLE = "IMMUTABLE"  # AIP-203: set on create, never changed after


def is_writable(fieldname):
	"""True if a partner may SEND this field (not a reserved audit/system/assignment field).

	A docfield's `read_only` flag is NOT consulted: in this app it means "a rep may not hand-edit this in
	the Desk form" (21 Property Setters, incl. mobile_no and the whole lab panel), which is a different
	question from what an API may write. A computed column is kept out of a caller's reach by not being
	ticked on the contract — the contract is the allowlist."""
	return fieldname not in RESERVED_FIELDS


def field_behavior(fieldname, required=False):
	"""The AIP-203 field_behavior for a partner-facing descriptor: reserved is OUTPUT_ONLY,
	otherwise REQUIRED or OPTIONAL. One vocabulary across every endpoint's schema."""
	if fieldname in RESERVED_FIELDS:
		return BEHAVIOR_OUTPUT_ONLY
	return BEHAVIOR_REQUIRED if required else BEHAVIOR_OPTIONAL


def select_values(options):
	"""A Select's `options` as the LIST it means. Frappe joins a vocabulary with newlines and spells "blank
	is allowed" as a leading empty line — which `behavior` already says, so it is dropped rather than
	published as an option nobody may pick."""
	return [v.strip() for v in (options or "").split("\n") if v.strip()]


def field_descriptor(fieldname, label, fieldtype, required=False, options=None, allowed_values=None,
                     multi=False, source=None, conditional=False, shown_when=None, required_when=None,
                     controlled_by=None):
	"""The one partner-facing field descriptor shared by every endpoint schema (lead, activity, ...).
	A reserved field is OUTPUT_ONLY; a field with a fixed list publishes it as `allowed_values`.

	`multi` says the field takes a LIST of that type rather than one. It is additive and defaults off, so
	every descriptor this already published is byte-identical — a field that takes many values is still a
	Link at its master, which is what tells a caller where the vocabulary comes from.

	`controlled_by` names the field whose answer narrows THIS field's vocabulary — Salesforce spells it
	`controllerName`. It is the other kind of dependency: `shown_when` decides whether a field is on the
	form at all, `controlled_by` decides which values it may take once it is.

	`source`, `conditional`, `shown_when` and `required_when` are the activity surface's, where a field may
	be a lead SNAPSHOT rather than an answer and may exist only once another answer holds. `conditional`
	stands apart from `shown_when` because a field whose condition is authored text rather than rule rows
	has none to publish, and silence would read as "always shown"."""
	d = {
		"fieldname": fieldname,
		"label": label,
		"type": fieldtype,
		"behavior": field_behavior(fieldname, required),
	}
	if multi:
		d["multi"] = True
	if allowed_values:
		d["allowed_values"] = allowed_values
	elif fieldtype == "Select" and select_values(options):
		d["allowed_values"] = select_values(options)
	if source:
		d["source"] = source
	if conditional:
		d["conditional"] = True
	if shown_when:
		d["shown_when"] = shown_when
	if required_when:
		d["required_when"] = required_when
	if controlled_by:
		d["controlled_by"] = controlled_by
	return d


# -- the declared type, enforced ---------------------------------------------
# The rule, its measurements and where it stops: `cast_declared`. Each caster is frappe's OWN parse for that family with the silent default removed.

def _not_none(read, value):
	"""A frappe parser that answers None rather than throwing still said "not a value of this type"."""
	if read is None:
		raise ValueError(value)
	return read


def _as_float(value):
	"""flt's parse — commas stripped — but it RAISES on a value that is not a number."""
	return float(value.replace(",", "") if isinstance(value, str) else value)


def _as_int(value):
	"""cint's parse — int(), then int(float()) — but it RAISES rather than returning 0."""
	try:
		return int(value)
	except (TypeError, ValueError):
		return int(_as_float(value))


def _as_check(value):
	"""A Check holds 0 or 1. `sbool` is frappe's own true/false vocabulary; `cint(sbool(x))` is what
	silently turned "yes" into false and 7 into 7, so a word outside that vocabulary is refused."""
	if isinstance(value, bool):
		return int(value)
	read = sbool(value)
	if isinstance(read, bool):
		return int(read)
	read = _as_int(value)  # a JSON 0/1 never reaches sbool: an int has no .lower()
	if read not in (0, 1):
		raise ValueError(value)
	return read


def _as_date(value):
	"""getdate, which throws on an unparseable string but answers None for the zero dates — and a
	value that is not a date must be refused however frappe chose to say so."""
	return _not_none(getdate(value), value)


def _as_datetime(value):
	read = _not_none(get_datetime(value), value)
	# get_datetime keeps a Z or +05:30 as tzinfo, which MariaDB refuses with a 500 (error 1292), so an offset is refused here.
	if read.tzinfo is not None:
		raise ValueError(value)
	return read


def _as_time(value):
	"""get_time (dateutil), NOT get_timedelta: the latter answers timedelta(0) for "nope"."""
	return _not_none(get_time(value), value)


def _as_table(value):
	"""A child section is an array of row objects. A single object is accepted and wrapped, because
	that convenience predates this contract and is not being taken away; a scalar is not a row."""
	if isinstance(value, str):
		value = frappe.parse_json(value)  # orjson raises ValueError -> a named refusal, not its text
	if isinstance(value, dict):
		return [value]
	if not isinstance(value, list):
		raise ValueError(value)
	return value


def _as_structured(value):
	"""A JSON / Geolocation column legitimately holds an object or an array."""
	return frappe.parse_json(value) if isinstance(value, str) and value.strip() else value


def _as_text(value):
	"""Everything else holds ONE text value. Left exactly as it arrived — the stored form is the
	column's business and a Link's human value is resolved downstream by `taxonomy.picklist`, which
	must see what the caller sent. `cstr` would turn a JSON object into a Python repr, so a container
	is refused rather than stringified."""
	if isinstance(value, list | dict | tuple | set):
		raise ValueError(value)
	return value


# The matrix: these fieldtypes, recognised by this caster, described to the caller as this.
_TYPE_CONTRACT = (
	(("Int", "Long Int", "Duration"), _as_int, "a whole number (for example 42)"),
	(("Float", "Currency", "Percent", "Rating"), _as_float, "a number (for example 6.4)"),
	(("Check",), _as_check, "true or false"),
	(("Date",), _as_date, "a date as YYYY-MM-DD"),
	(("Datetime",), _as_datetime, "a date and time in IST as YYYY-MM-DD HH:MM:SS, with no time zone"),
	(("Time",), _as_time, "a time of day as HH:MM:SS"),
	(table_fields, _as_table, "a JSON array with one object per row"),
	(("JSON", "Geolocation"), _as_structured, "a JSON object or array"),
)
# Everything frappe declares and the matrix does not claim is text — a new fieldtype lands in the strictest family, never in no family at all.
_TEXT_TYPES = tuple(
	sorted(set(data_fieldtypes) - {ft for fts, _c, _s in _TYPE_CONTRACT for ft in fts})
)

# {fieldtype: (caster, the shape a caller is told to send)} — the ONE lookup every consumer resolves through.
DECLARED_TYPES = {
	ft: (caster, shape)
	for fts, caster, shape in (*_TYPE_CONTRACT, (_TEXT_TYPES, _as_text, "a single text value"))
	for ft in fts
}

# The types whose VALUE this layer does not decide, and what does — a stated boundary, not one discovered in production. Here they are held to their SHAPE and to nothing more.
TYPE_VALUE_DECIDED_ELSEWHERE = {
	"Select": "the field's own options — frappe validates on save and lists the legal values",
	"Link": "the target row must exist: frappe's _validate_links on save, and taxonomy.picklist for "
	        "a grain-scoped composite PK (which DROPS an unmatched value rather than refusing it)",
	"Dynamic Link": "as Link, against the doctype its companion field names",
}

_ECHO_MAX = 60


def _echo(value):
	"""The caller's own value, quoted back so they can find it in their payload, and CAPPED. A refusal
	is copied into the response, the request log and a bulk `results` array, so mirroring a megabyte of
	payload is how one bad record becomes three large writes."""
	text = cstr(value)
	return '"{}"'.format(text[:_ECHO_MAX] + "…" if len(text) > _ECHO_MAX else text)


def not_named_message(label):
	"""The ONE refusal for a call that names no record: send the `name` its create returned."""
	return _("No {0} was named. Send `name`, the id returned when the {0} was created.").format(label)


def missing_message(missing):
	"""The ONE refusal for required fields a create left out, naming each one."""
	return _("Required and not sent: {0}. Read `behavior` from the schema response and send every field marked "
	         "{1} on create.").format(", ".join(f"`{m}`" for m in missing), BEHAVIOR_REQUIRED)


def not_allowed_message(fieldname, value, allowed):
	"""The ONE refusal for a value outside a field's list, naming the values it takes when there are any."""
	return _("`{0}` reads {1}, which is not one of the values it takes here.{2}").format(
		fieldname, _echo(value), _(" Send one of: {0}.").format(", ".join(allowed)) if allowed else "")


def cast_declared(doctype, fieldname, value, fieldtype=None):
	"""ONE value, held to the ONE type its schema declares. Returns it in that type, or refuses and
	names the field in `error.fields`.

	THE RULE, and there is only one: `field_descriptor` PUBLISHES a `type` for every field on every
	schema this API serves, so a value that cannot be a value of that type is refused. Not per-field
	validation, not range checking — the type is already published; this is where it is honoured, and
	the declaration is therefore the enforcement.

	Nothing used to hold a caller to it, and what looked like enforcement was three unrelated
	mechanisms each catching their own case (a Select's own options, the picklist resolver's grain
	check, an email regex). Measured across six fields, one class of mistake had five outcomes: a
	Float took "high" and stored 0.0, a Date took "not-a-date" and answered 500 from the database
	driver, a Link that named nothing was dropped in silence under a 200, a child section sent as a
	string leaked orjson's own text.

	Frappe's own coercions are the hole rather than the fix — `flt` documents "Return 0 if input can
	not be converted", `cint` returns 0, `get_timedelta` returns timedelta(0) — so each caster is
	frappe's parse for that family with the silent default removed, and the contract is never
	narrower than what already works (flt strips commas, so "1,234.5" is still a Float).

	WHERE IT STOPS: this decides the TYPE. Whether a Link's value names a real row is decided
	downstream and is declared in TYPE_VALUE_DECIDED_ELSEWHERE.

	`fieldtype` overrides the meta lookup, for a field that is declared but is not a column — a
	`FieldSpec` with `target=None` (partner_note's `creation`), or an activity answer typed by
	`CRM Task Type Field`. A field neither meta nor the caller types is passed through: this layer
	enforces a declaration, it does not invent one.

	A blank is never a type error. An empty string is "not sent" everywhere in this API, and a
	refusal here would turn every client that serialises an absent field as "" into a 400."""
	if value is None or value == "":
		return value
	if fieldtype is None:
		df = frappe.get_meta(doctype).get_field(fieldname)
		if not df:
			return value
		fieldtype = df.fieldtype
		# Frappe refuses a bad Select on save too, but without naming the field; this is that check, with `fields`.
		allowed = select_values(df.options) if fieldtype == "Select" else None
		if allowed and cstr(value).strip() and cstr(value).strip() not in allowed:
			throw_field(not_allowed_message(fieldname, value, allowed), [fieldname])
	rule = DECLARED_TYPES.get(fieldtype)
	if rule is None:
		return value  # a layout fieldtype (Section Break, ...) — no schema publishes one
	caster, shape = rule
	try:
		return caster(value)
	# What a PARSE fails with (getdate throws through frappe.throw, orjson raises ValueError); anything else is a fault in US and goes up to _classify rather than being blamed on the caller.
	except (frappe.ValidationError, ValueError, TypeError, OverflowError):
		frappe.clear_last_message()  # a caster that threw left its own Desk sentence in message_log
		throw_field(
			_("`{0}` is declared as {1} and the value sent, {2}, is not one. Send `{0}` as {3}, or "
			  "leave it out.").format(fieldname, fieldtype, _echo(value), shape),
			[fieldname],
		)


def cast_declared_row(doctype, values, types=None):
	"""One payload, every value held to the type `doctype` declares for it — the ONE call an ingestion
	seam makes, whatever the resource. Returns a NEW dict; the caller's is untouched.

	`types` ({fieldname: fieldtype}) overrides the meta lookup per key, for the non-column fields a
	resource declares itself. A key the doctype does not declare is passed through: WHAT a caller may
	send is the contract's business (`is_writable`, the field grid), never this layer's."""
	types = types or {}
	return {
		fieldname: cast_declared(doctype, fieldname, value, fieldtype=types.get(fieldname))
		for fieldname, value in (values or {}).items()
	}


@contextlib.contextmanager
def trusted_permissions():
	"""Run a block with Frappe permission checks bypassed, for the partner API and the intake fold ONLY.

	The partner is already authorized by the mapping and grain gate (_resolve_caller + resolve_lead),
	and is a role-less user who fails every native role check by design, so a shared engine brain
	(the activity brain, ...) must run trusted here. This is the SAME posture the lead and call
	endpoints take with ignore_permissions=True on their writes; it only ever runs inside a partner
	endpoint that has already gated the caller, or inside the fold of a submission to a published, enabled
	intake form (the form is the gate; the visitor is a Guest by design). The flag is server-set (never
	from the request body), and resets on exit."""
	prev = frappe.flags.ignore_permissions
	frappe.flags.ignore_permissions = True  # authz-ok: server-set only, never from the request; entered post-gate
	try:
		yield
	finally:
		frappe.flags.ignore_permissions = prev

# Config ---------------------------------------------------------------------
# Every numeric knob lives on the `CRM Partner API Settings` Single, read from frappe's document cache
# via _cfg(). DEFAULTS is the fallback for a Single that has never been saved; each field carries the
# same value as its doctype default (Frappe casts an unset Int to 0, and 0 on a rate means unlimited,
# so a blank form save must not reach here). The two lists are drift-locked in tests/api.
#
# 0-rules, applied in _cfg and never at a call site:
#   rate + record -> 0 = unlimited for that dimension
#   burst         -> a capacity, not a dimension: 0 falls back to DEFAULT, clamped to >= its rate
#   caps          -> 0 = DEFAULT
_SETTINGS = "CRM Partner API Settings"
_RATE_ENFORCEMENT = "Partner::RateLimit::enforcement"
_ASYNC_BULK = "Bulk::Jobs::engine"  # dormant master switch for the async bulk-job tier
_ASYNC_BULK_PARTNERS = "Bulk::Jobs::partners"  # the partner submit tick under it
ASYNC_BULK_QUEUE = "partner_bulk"  # the bulkhead lane, named once: the submit enqueues onto it, the migrate guard asserts it

DEFAULTS = {
	"window_seconds": 60,
	"per_token_rate": 120,
	"per_token_burst": 240,
	"global_rate": 300,
	"global_burst": 600,
	# Bulk has its OWN bucket. A bulk call used to cost 1 against the general call rate — the same as
	# reading one lead — so hundreds could legally run at once, and concurrent bulk inserts deadlock
	# on the lead dedup index. A burst of 1 refuses the SECOND concurrent bulk call before it opens a
	# transaction, so two can never collide.
	"bulk_window_seconds": 5,
	"bulk_rate": 1,
	"bulk_burst": 1,
	"bulk_max_records": 25,
	# A file is not a row: measured ~1s each, so 25 of them is a 20-35s request the gateway kills.
	"file_bulk_max_records": 5,
	"list_max_page": 200,
	"list_default_page": 20,
	"file_download_timeout_seconds": 30,
	"file_download_max_mb": 25,
	# Volume dimension — rows/window, read + write, per-token + global (records global = 5x per-token). Single + bulk both charge their row count here.
	"records_window_seconds": 86400,
	"per_token_read_records": 10000,
	"global_read_records": 50000,
	"per_token_write_records": 10000,
	"global_write_records": 50000,
	# Idempotency (opt-in write-dedup): how long a stored key/response is honoured for replay.
	"idempotency_window_hours": 24,
	# Async bulk-job tier (partner_bulk worker), dormant until Bulk::Jobs::engine; own volume budget.
	"async_inline_max_records": 10000,
	"async_file_max_records": 50000,
	"async_file_max_mb": 50,
	"async_concurrent_jobs_per_partner": 5,
	"async_global_queue_max": 25,
	"async_chunk_records": 50,
	"async_job_timeout_seconds": 3600,
	"async_results_retention_days": 7,
	"async_per_token_write_records": 1000000,
	"async_global_write_records": 5000000,
}
# The DIMENSIONS: 0 here means "unlimited", and the limiter skips that bucket entirely. A burst is NOT in this list — it is the bucket's capacity, so a 0 falls back to its DEFAULT (see the 0-rules).
_UNLIMITED_WHEN_ZERO = (
	"per_token_rate", "global_rate", "bulk_rate",
	"per_token_read_records", "global_read_records",
	"per_token_write_records", "global_write_records",
)


# bulk_burst is pinned, and it is capacity not budget: at 2 two concurrent bulk inserts deadlock on the lead dedup index and the losing batch is rolled back whole. Every other knob is the operator's, at any value, in either direction.
_PINNED = {"bulk_burst": 1}


def assert_within_ceiling(doc):
	"""Refuse a settings save that would break a correctness invariant — only `_PINNED`. Every other
	knob takes any value; DEFAULTS is what a blank field falls back to, never a ceiling."""
	for field, pinned in _PINNED.items():
		value = cint(doc.get(field))
		if value != pinned:
			frappe.throw(_(
				"{0} must be {1}. It is the number of bulk writes allowed in flight at once; above {1} "
				"two concurrent bulk calls deadlock on the lead dedup index and the batch is lost."
			).format(_meta_label(doc, field), pinned))


def _meta_label(doc, field):
	df = doc.meta.get_field(field)
	return df.label if df else field


def _cfg():
	"""The partner-API numeric config, from frappe's document cache (frappe drops it when
	the Single is saved or set, so an edit applies on the very next call with no hook of
	ours). Blank -> DEFAULTS; then the 0-rules above. Any read error -> the DEFAULTS (fail-open)."""
	try:
		row = frappe.get_cached_doc(_SETTINGS)
	except Exception:
		frappe.log_error(title="Partner API _cfg read failed")
		return dict(DEFAULTS)
	cfg = {}
	for field, default in DEFAULTS.items():
		val = row.get(field)
		val = default if val in (None, "") else int(val)
		if field not in _UNLIMITED_WHEN_ZERO and val == 0:
			val = default          # cap field: 0 is a footgun -> fall back to the default
		cfg[field] = val
	return cfg


# -- caller resolution -------------------------------------------------------

def _norm_phone(raw):
	"""The E.164 form of a number a partner is SEARCHING BY — one brain, `whatsapp.phone.to_e164`, keeping
	the falsy passthrough (None/'' unchanged) and the str() coercion (a JSON-number mobile_no still shapes).

	A lookup swallows the refusal a WRITE would raise. Asking for a lead by a malformed number has an
	answer — no such lead — and answering it with a 500 would tell a partner their integration is broken
	when it is their query that is. The unshapeable value is passed through, so the filter is built from a
	string no stored (canonical) number can equal and the search comes back empty."""
	if not raw:
		return raw
	try:
		return to_e164(str(raw))
	except frappe.ValidationError:
		frappe.clear_last_message()
		return str(raw)


def _resolve_caller():
	"""(user, mapping-or-None, is_sysmgr) — the gate, memoised for the life of one request.

	The @_api preamble runs _load_caller() once and stashes it; everything downstream reads the stash,
	so the gate costs one DB read. Outside the wrapper there is no stash and every call loads fresh."""
	ctx = getattr(frappe.local, "partner_ctx", None)
	if ctx is not None:
		return ctx
	return _load_caller()


def _load_caller():
	"""The gate itself: resolve the caller, or raise 403. Called ONCE per request, by the preamble.

	The contract is resolved by the partner_user COLUMN, never by the row's name — the name is the
	grain composite. `mp.name` is carried so the child grids (allowed_fields / allowed_programs) can be
	read by parent. This is the SINGLE enablement gate for ALL entity APIs (leads/activities/files/calls):
	one enabled `CRM Lead API Mapping` row + its grain governs every entity."""
	user = frappe.session.user
	mp = frappe.db.get_value(
		"CRM Lead API Mapping", {"partner_user": user, "enabled": 1},
		["name", "source", "ticket_source", "vertical", "crm_group", "program", "program_optional", "bulk_lane"], as_dict=True,
	)
	roles = frappe.get_roles(user)
	is_sysmgr = "System Manager" in roles
	# Defense-in-depth (2nd independent gate): an EXTERNAL partner must carry the marker
	# `Partner API User` role — a grant-nothing role (no DocPerm), so it can't re-open
	# /api/resource. The mapping alone is not enough; a user without the role is refused
	# even if a mapping row exists. (System Manager = trusted internal caller, exempt.)
	if mp and not is_sysmgr and "Partner API User" not in roles:
		frappe.throw(
			_("The API key for {0} does not carry the Partner API User role. Ask the operator to add "
			  "that role to the user, then retry the call.").format(user),
			frappe.PermissionError,
		)
	if not mp and not is_sysmgr:
		frappe.throw(
			_("No enabled CRM Lead API Mapping exists for {0}. Ask the operator to create a mapping for "
			  "this user on the grain being addressed and enable it, then retry the call.").format(user),
			frappe.PermissionError,
		)
	return user, mp, is_sysmgr


def no_lead_message(key):
	"""The ONE refusal for a call that names no lead, worded for the key that call addresses a lead by."""
	return _("No lead was named. Send `{0}`, the lead's id returned when it was created, or `mobile_no`, "
	         "its phone number in E.164.").format(key)


def resolve_lead(mp, is_sysmgr, data, key="lead"):
	"""Resolve ONE lead's CRM name from a payload, grain-scoped. The shared lead-
	resolution brain every entity API (activity/file/call) calls so an entity always
	attaches to a lead the caller is actually scoped to.

	Resolves by `data[key]` (a CRM Lead name; `key` is what the caller sent it as) OR `data["mobile_no"]`:
	  * partner mapping -> FORCE custom_vertical=mp.vertical, custom_group=mp.crm_group
	    so a partner can only reach leads on their own line/group.
	  * trusted sysmgr (no mapping) -> the lead as-is, unscoped.
	Missing AND out-of-scope both raise the SAME generic not-found (no probing)."""
	filters = {}
	if data.get(key):
		filters["name"] = data.get(key)
	elif data.get("mobile_no"):
		filters["mobile_no"] = _norm_phone(data.get("mobile_no"))
	else:
		throw_field(no_lead_message(key), [key, "mobile_no"])
	filters.update(grain_fence(mp, "CRM Lead"))
	lead_name = frappe.db.get_value("CRM Lead", filters, "name")
	if not lead_name:
		# ONE answer for missing and for out-of-scope: a refusal must never confirm that an id exists.
		by = key if data.get(key) else "mobile_no"
		throw_field(
			not_found_message("lead", by, hint=_(
				"Check the value against a lead_get_bulk response, or create the lead with lead_create first.")),
			[by], frappe.DoesNotExistError,
		)
	return lead_name


def grain_fence(mp, doctype):
	"""The caller's line as a filter on `doctype`: the mapping's vertical + group on the record's own grain columns (`grain.own_columns`). Trusted caller -> no fence."""
	if not mp:
		return {}
	vertical, group, _program = grain.own_columns(doctype)
	return {vertical: mp.vertical, group: mp.crm_group}


def not_found_message(label, key="name", hint=None):
	"""The ONE sentence for a record this key cannot reach.

	Missing and out-of-scope answer identically, so a refusal never confirms that an id exists somewhere
	a caller cannot see. It was written out once per resource, which is how the same decision came to be
	phrased seven different ways; `hint` carries the only part that genuinely differs — where the caller
	looks the value up."""
	base = _("No {0} matching `{1}` is reachable with this API key.").format(label.lower(), key)
	return f"{base} {hint}" if hint else base


def reference_lead(record):
	"""The lead a record hangs off by `reference_doctype` / `reference_docname`, or None."""
	return record.reference_docname if record.reference_doctype == "CRM Lead" else None


def scoped_by_lead(lead_name, mp, is_sysmgr, label):
	"""The ONE visibility rule every sub-entity obeys: a record is visible if, and only if, the lead it
	hangs off is on the caller's line. A record with no lead, and a record on someone else's line, both
	answer with the SAME generic not-found, so an id is never confirmed by the shape of a refusal.

	Each resource keeps its own loader, because they genuinely differ (a call and a note carry their lead
	on reference_docname, an activity is read as a row, a file finds its lead through the task or note it
	hangs off). What must NOT differ, and used to be written out once per resource, is this decision.
	Returns the lead name so a caller can reuse it.
	"""
	message = not_found_message(label, hint=_(
		"Check the id against the matching get_bulk endpoint for the lead this record hangs off."))
	if not lead_name:
		throw_field(message, ["name"], frappe.DoesNotExistError)
	try:
		return resolve_lead(mp, is_sysmgr, {"lead": lead_name})
	except frappe.DoesNotExistError:
		throw_field(message, ["name"], frappe.DoesNotExistError)


# -- request-arg helpers -----------------------------------------------------

def parse_json_arg(value, key):
	"""Parse a request arg the caller sent as a JSON string — the ONE place a parser failure becomes a
	sentence.

	frappe.parse_json is orjson, and orjson's own text (`invalid literal: line 1 column 1 (char 0)`)
	describes OUR read of the bytes, not anything the caller can act on. Left uncaught it lands in
	_ERROR_MAP as a plain ValueError and that text becomes the partner-facing message."""
	try:
		return frappe.parse_json(value)
	except ValueError:
		throw_field(
			_("`{0}` arrived as text that does not read as JSON. Send `{0}` as a JSON array, one object "
			  "per record, even when there is only one.").format(key),
			[key],
		)


def _read_list(data, key):
	"""Parse a request arg that should be a JSON list."""
	val = data.get(key)
	if val is None:
		return None
	if isinstance(val, str):
		val = parse_json_arg(val, key)
	if not isinstance(val, list):
		val = [val]
	return val


def _read_required_list(data, key):
	"""A bulk body's array, required. A missing key is a 400, never a silent success — `or []` on a
	mistyped key would make _run_bulk emit a 200 with total: 0. The one reader both bulk lanes call."""
	items = _read_list(data, key)
	if items is None:
		throw_field(
			_("The body carries no `{0}` key. Send `{0}` as a JSON array of records.").format(key), [key]
		)
	return items


def _page(data):
	"""(limit, offset) for a list request, clamped at BOTH ends. The ONE pagination brain every list
	endpoint calls — no module-local clamping. `cint("-1")` is a truthy -1, so an unclamped negative
	reached the query as `LIMIT -1` and the driver error, unmapped, answered a caller's typo with a
	500. An unusable number is treated as an absent one, which is what `limit=0` has always meant."""
	cfg = _cfg()
	limit = min(max(cint(data.get("limit")), 0) or cfg["list_default_page"], cfg["list_max_page"])
	offset = max(cint(data.get("offset") or data.get("limit_start")), 0)
	return limit, offset


SORT_LEAF = "name"  # the primary key — the ONE column guaranteed unique, so it decides every tie


def _order_by(column, direction="desc"):
	"""The ONE order string every paged list passes to get_all: the column, then the unique leaf.

	`modified` and `creation` are not unique — a bulk load stamps one timestamp on thousands of rows — so
	tied rows have no defined order and LIMIT/OFFSET can read one on two pages or on none. Same leaf and
	same reasoning as `smartview.api.get_data`. `file_list` pages through qb and spells `SORT_LEAF` itself."""
	return f"{column} {direction}, {SORT_LEAF} {direction}"  # one direction, so the page is read off the index (InnoDB ends every index on `name`)


# -- response contract -------------------------------------------------------
# Every endpoint emits a TOP-LEVEL body (no {"message": ...} wrapper): it writes
# frappe.local.response and returns None (handler.py only adds "message" when a
# value is returned; build_response drops the empty "docs" key). Success ->
# {"status":"success",...}; failure -> {"status":"error","error":{code,message}}.

def _ok(action=None, data=None, **extra):
	resp = {"status": "success"}
	if action:
		resp["action"] = action
	if data is not None:
		resp["data"] = data
	resp.update(extra)
	frappe.local.response.update(resp)


def checked_code(code):
	"""THE closed-vocabulary gate. Every path that puts a string in `error.code` — the response envelope
	(`_fail`) and the batch verdict (`_stamp_bulk_failures`) alike — passes through here, so a code a
	partner cannot look up cannot reach either the caller or the request log.

	The vocabulary is closed: a code the caller cannot look up is worse than no code. Emitting an
	undeclared one is a bug in US, so it is logged and degrades to the generic code rather than
	shipping a string no partner can branch on.

	It NEVER raises. Both callers run inside the failure path — `_fail` from `@_api`'s own `except` —
	so a raise here escaped the wrapper: no envelope, and the `_idempotency_release` on the next line
	never ran, stranding the claim at `pending` until it went stale. The set is enforced where that is
	free, by `tests/api/test_openapi_matches_reality.py`; at runtime the only safe move is to degrade."""
	if code in ERROR_CODES:
		return code
	frappe.log_error(title=f"Partner API: undeclared error code {code!r}")
	return "server_error"


def error_object(code, message, **extra):
	"""The ONE error object every lane emits — the endpoint lane, the bulk lane and the gateway lane.

	Whitespace is collapsed HERE because a framework message is assembled from parts we do not own: a
	Select refusal is built as `{label} {fieldname} cannot be ...` and a blank label leaves the sentence
	starting with a space. Trimming the one field it was noticed on would leave every other doctype and
	every future message carrying the same seam, so the whole class is closed at the point the message
	becomes partner-facing. No partner message carries a deliberate newline."""
	return {"code": code, "message": " ".join((message or "").split()), **extra}


def _fail(code, message, http, **extra):
	code = checked_code(code)
	frappe.clear_messages()
	frappe.local.error_log = []
	err = error_object(code, message, **extra)
	frappe.local.response.update({"status": "error", "error": err})
	frappe.local.response["http_status_code"] = http
	return True  # denial sentinel for throttle guards; body already set, so guards bare-`return`


def request_error():
	"""The ONE error verdict for this request, exactly as the API decided it — never re-derived.

	Two places hold it, because a bulk call answers 200 by contract even when every record failed:
	the response envelope (`_fail`), and the batch verdict `_stamp_bulk_failures` stashes for a call
	whose HTTP status cannot tell the truth. Observability reads THIS, so the log and the caller can
	never tell two stories."""
	error = frappe.local.response.get("error") or {}
	# A JSON-RPC envelope (MCP) carries the contract object in `data`; its own `code` is the transport's number.
	return error.get("data") or error or getattr(frappe.local, "partner_bulk_error", None) or {}


# -- error mapping + rate limit ----------------------------------------------
# Partners get the unified error contract, never a raw Frappe traceback. The
# exception type maps to a stable code + HTTP status; the message is the throw()'s
# own text (we author those — safe), and anything unexpected is logged server-side
# and returned generically so internals never leak.
# A LOOKUP keyed by exception class, resolved through the raised exception's own MRO — never a first-match isinstance() scan, under which the broad ValidationError entry answered for every frappe descendant registered after it and each such registration was silently dead.
_ERROR_MAP = {
	frappe.PermissionError: ("forbidden", 403),
	frappe.DoesNotExistError: ("not_found", 404),
	frappe.ValidationError: ("validation_error", 400),
	# Our own outage, not the caller's file: the native 503 exception (http_status_code = 503) reuses the retryable server_busy code rather than telling a partner their upload was invalid.
	frappe.ServiceUnavailableError: ("server_busy", 503),
	# Python builtins (no frappe equivalent) — Frappe's field coercion raises these on bad input (e.g. a malformed date); the caller's fault -> 400, not an opaque 500.
	ValueError: ("validation_error", 400),
	TypeError: ("validation_error", 400),
}
# A deadlock or a lock-wait timeout is TRANSIENT, not a fault in the request: the database picked one
# of two contending transactions and rolled it back so the other could proceed. Retrying the identical
# call succeeds, so it is 503 server_busy — the same retryable answer shared capacity gets — never an
# opaque 500 the caller cannot act on.
if hasattr(frappe, "QueryDeadlockError"):
	_ERROR_MAP[frappe.QueryDeadlockError] = ("server_busy", 503)
if hasattr(frappe, "QueryTimeoutError"):
	_ERROR_MAP[frappe.QueryTimeoutError] = ("server_busy", 503)
if hasattr(frappe, "RateLimitExceededError"):
	_ERROR_MAP[frappe.RateLimitExceededError] = ("rate_limited", 429)
# The SITE is unavailable, not the request wrong: both declare 503 and both derive from ValidationError, so they answered 400 "your body was invalid" while the site was read-only or its queue was full. Registerable only because the lookup is by MRO.
if hasattr(frappe, "InReadOnlyMode"):
	_ERROR_MAP[frappe.InReadOnlyMode] = ("server_busy", 503)
if hasattr(frappe, "QueueOverloaded"):
	_ERROR_MAP[frappe.QueueOverloaded] = ("server_busy", 503)

# THE error vocabulary — every code the API may put in `error.code`, declared once.
#
# A caller branches on this string, so a code the API emits and the docs do not list is a lie by
# omission. It lived in three places (this module, the OpenAPI enum, the errors page) and drifted:
# `conflict`, which every idempotency collision returns, was emitted for months and published in
# neither. Declaring it here makes the three provable against each other, and _fail refuses a code
# that is not in the set — so a new one cannot be invented without being published.
ERROR_CODES = frozenset({
	"validation_error",   # 400 — a field failed validation
	"bad_request",        # 400 — the body was malformed
	"unauthorized",       # 401 — missing or invalid key
	"forbidden",          # 403 — the key may not make this call
	"not_found",          # 404 — no such record, or out of the caller's grain
	"conflict",           # 409 — an Idempotency-Key is in flight; 422 — reused with a different body
	"duplicate",          # 409 — a unique constraint was violated
	"cannot_delete",      # 409 — the record has linked records
	"rate_limited",       # 429 — the CALLER's own budget is exhausted
	"server_error",       # 500 — unexpected, and logged
	"server_busy",        # 503 — the service is at capacity; not the caller's fault, nothing spent
	"write_conflict",     # 503 — a concurrent write rolled the batch back; nothing was saved
})


def _classify(e, fn_name, log=True):
	"""(code, http, message, fields, detail) for an exception. Authored throws keep their
	text; a child-write validation error carries the offending `fields` (else None); a check that
	reached a structured verdict carries `detail` (else None); anything unexpected — including a
	MAPPED exception carrying no sentence — is logged and returned generically as a 500.

	`fields` and `detail` are both read off the exception because frappe.throw() has no seam for
	either — its parameters are Desk-dialog hints. The thrower attaches them; this is the one place
	they are lifted onto the contract.

	Why a blank sentence is not a verdict: 1,225 async bulk failures came back `forbidden`, pointing
	the partner at their credentials — the one thing that was fine — while the cause was an internal
	queue overflow raising a bare PermissionError, and only the UNMAPPED branch logged, so the Error
	Log held zero rows for the lot. A specific code we cannot justify is worse than admitting ours."""
	# A delete blocked by a linked record (LinkExistsError) -> a 409 conflict with a GENERIC message:
	# the native text names the linking doctypes and docs, which would enumerate what exists on the
	# line, so we replace it (never leak the link list). "record", not "lead": _classify is the one
	# error brain for all four entities, and this fired verbatim on an activity, a file or a call.
	if isinstance(e, frappe.LinkExistsError):
		return "cannot_delete", 409, _(
			"This record still has records linked to it, so it cannot be deleted. Delete the records "
			"that hang off it first, then delete this one."
		), None, None
	# A unique-index violation, in either of frappe's two spellings: UniqueValidationError is a ValidationError, so the MRO answered 400 "your body was invalid" for a dedup race the caller must simply retry. Handled here and not in _ERROR_MAP because `str(e)` is a ('CRM Lead', 'name', IntegrityError(...)) tuple — the same leak LinkExistsError sits here to avoid.
	if isinstance(e, (frappe.UniqueValidationError, frappe.DuplicateEntryError)):
		return "duplicate", 409, _(
			"This record already exists. Another write for the same record landed first, so nothing was "
			"saved by this call. Re-send the identical request: it will find the existing record and "
			"update it."
		), None, None
	# The MRO is already ordered most-derived-first, so walking it asks the questions in the TYPE's order rather than the map's — the scan it replaces asked them in the map's.
	for exc_type in type(e).__mro__:
		if exc_type in _ERROR_MAP:
			# A code is a CLAIM: an exception carrying no sentence was raised by code that never meant to answer a partner, so its class is a coincidence and not a verdict — fall through, log it, and answer as ours.
			if not str(e):
				break
			code, http = _ERROR_MAP[exc_type]
			return code, http, str(e), getattr(e, "fields", None), getattr(e, "detail", None)
	# The caller rolls back before classifying, then commits this row on its own; deferring it to redis instead would lose it on an eviction and re-stamp its creation at flush time.
	if log:  # a caller that logs the failure itself, against its own record, asks for the wording only
		frappe.log_error(title=f"Partner API error: {fn_name}")
	return "server_error", 500, _(
		"This call failed for a reason on our side and the failure was logged. Retry the call; if it "
		"repeats, contact support with the time of the call."
	), None, None


# The (global, per-token) bucket pair, evaluated atomically. Each bucket is a HASH
# {tokens, last_refill} refilling rate/window tokens per elapsed second, capped at burst.
#
# Both are tested BEFORE either is debited, so a denial by one never spends the other's budget.
# rate <= 0 means that dimension is unlimited: its bucket is neither tested nor debited. A burst
# below its rate could never pay for one window and would deadlock at 429, so it is clamped up.
#
# KEYS: global, per-token.  ARGV: window cost now g_rate g_burst t_rate t_burst
# Returns {allowed, retry_after, per_token_remaining}; remaining is -1 when per-token is unlimited.
_RL_LUA = """
local window = tonumber(ARGV[1])
local cost   = tonumber(ARGV[2])
local now    = tonumber(ARGV[3])

local function peek(key, rate, burst)
  if rate <= 0 then return nil end
  if burst < rate then burst = rate end
  local data = redis.call('HMGET', key, 'tokens', 'last_refill')
  local tokens = tonumber(data[1])
  local last = tonumber(data[2])
  if tokens == nil then tokens = burst; last = now end
  local elapsed = now - last
  if elapsed > 0 then
    tokens = math.min(burst, tokens + elapsed * (rate / window))
    last = now
  end
  return {key = key, tokens = tokens, last = last, rate = rate}
end

local function deficit(b)
  if b == nil or b.tokens >= cost then return 0 end
  return math.ceil((cost - b.tokens) / (b.rate / window))
end

local function commit(b, spend)
  if b == nil then return end
  if spend then b.tokens = b.tokens - cost end
  redis.call('HMSET', b.key, 'tokens', b.tokens, 'last_refill', b.last)
  redis.call('EXPIRE', b.key, math.ceil(window * 2))
end

local g = peek(KEYS[1], tonumber(ARGV[4]), tonumber(ARGV[5]))
local t = peek(KEYS[2], tonumber(ARGV[6]), tonumber(ARGV[7]))
local gd, td = deficit(g), deficit(t)
local allowed = 0
if gd == 0 and td == 0 then allowed = 1 end

-- The refill clock advances on a denial too, but NOTHING is spent unless both buckets can pay.
commit(g, allowed == 1)
commit(t, allowed == 1)

local remaining = -1
if t ~= nil then remaining = math.floor(t.tokens) end

-- WHICH bucket denied decides what the caller is told. Their own bucket means they sent too many
-- (429). The shared one means the service is at capacity through no fault of theirs (503).
local by_shared = 0
if allowed == 0 and td == 0 then by_shared = 1 end

return {allowed, math.max(gd, td), remaining, by_shared}
"""
_RL_SHA = None


def _bucket_pair(mapping, cost, gname, grate, gburst, tname, trate, tburst, window):
	"""Charge `cost` against the (global, per-token) bucket pair — allowed only if BOTH can pay, and
	debited only when both do. The ONE brain both the rate (calls) and volume (rows) dimensions run
	through. Returns None (exempt: no mapping, or the limiter failed open) or a THREE-tuple
	`(retry_after | None, per_token_remaining | None, by_shared)` — `retry_after` is None when allowed,
	`by_shared` says the GLOBAL bucket is what refused rather than this partner's own.
	Fail-open: ANY Redis/Lua error is logged and the request is ALLOWED. The per-token key is the
	session user — each partner is one User (mapping name == partner_user)."""
	if not mapping:
		return None
	if grate <= 0 and trate <= 0:
		return None, None, False  # both dimensions unlimited — nothing to test
	global _RL_SHA
	import redis as _redis

	keys = [frappe.cache.make_key(f"partner_rl:{gname}"), frappe.cache.make_key(f"partner_rl:{tname}")]
	args = [window, cost, int(time.time()), grate, gburst, trate, tburst]
	try:
		if _RL_SHA is None:
			_RL_SHA = frappe.cache.script_load(_RL_LUA)
		try:
			res = frappe.cache.evalsha(_RL_SHA, 2, *keys, *args)
		except _redis.exceptions.NoScriptError:
			_RL_SHA = frappe.cache.script_load(_RL_LUA)
			res = frappe.cache.evalsha(_RL_SHA, 2, *keys, *args)
	except Exception:
		frappe.log_error(title="Partner API limiter failed (allowed)")
		return None
	allowed, retry_after, remaining = int(res[0]), int(res[1]), int(res[2])
	by_shared = bool(int(res[3])) if len(res) > 3 else False
	remaining = None if remaining < 0 else remaining
	return (None if allowed else retry_after), remaining, by_shared


def _rate_check(cost, mapping):
	"""RATE dimension — `cost` calls into the global + per-token call buckets (window_seconds)."""
	cfg = _cfg()
	window = cfg["window_seconds"] or DEFAULTS["window_seconds"]
	return _bucket_pair(
		mapping, cost,
		"global", cfg["global_rate"], cfg["global_burst"],
		f"tok:{frappe.session.user}", cfg["per_token_rate"], cfg["per_token_burst"], window,
	)


def _bulk_rate_check(mapping):
	"""BULK RATE dimension — one call into the bulk buckets, on the bulk window.

	Separate from the general call rate on purpose. A bulk write is not the same animal as a lead
	read: it holds N rows' worth of locks for the length of its transaction, so what has to be
	limited is how many of them can be IN FLIGHT, not how many arrive per minute. With a burst of 1,
	the second concurrent bulk call is refused before it opens a transaction.

	The global bucket is deliberately the SAME size as the per-token one, which the other two
	dimensions are not (their global ceiling is 2.5x and 5x the per-token). That makes bulk writes
	serial ACROSS PARTNERS, not merely per partner — and it has to be, because `ix_lead_dedup_unique`
	is one index on `tabCRM Lead` for every grain. Two partners on different grains inserting at once
	still contend on it and still deadlock, so a per-partner limit alone would not close the hole.

	The cost is real and is the intended trade: while one partner is backfilling, another partner's
	bulk call waits its turn (and is told to, with a Retry-After). Bulk is a backfill tool, not a hot
	path, so a shared queue is the right price for a deadlock that cannot happen. Single-record writes
	are untouched and stay fully concurrent."""
	cfg = _cfg()
	window = cfg["bulk_window_seconds"] or DEFAULTS["bulk_window_seconds"]
	return _bucket_pair(
		mapping, 1,
		"bulk:global", cfg["bulk_rate"], cfg["bulk_burst"],
		f"bulk:tok:{frappe.session.user}", cfg["bulk_rate"], cfg["bulk_burst"], window,
	)


def _volume_check(rows, direction, mapping, budget=""):
	"""VOLUME dimension — `rows` into the read|write daily buckets (global + per-token). Burst =
	the ceiling, so a partner may spend a whole day's budget in one bulk load. `direction` is
	'read' or 'write'; single + bulk endpoints both meter their row count here. `budget` selects the
	bucket set: "" = the sync per_token_/global_ ; "async_" = the async tier's OWN budget and buckets,
	so a backfill cannot drain the interactive quota."""
	cfg = _cfg()
	window = cfg["records_window_seconds"] or DEFAULTS["records_window_seconds"]
	g = cfg[f"{budget}global_{direction}_records"]
	t = cfg[f"{budget}per_token_{direction}_records"]
	return _bucket_pair(
		mapping, rows,
		f"vol:{budget}{direction}:global", g, g,
		f"vol:{budget}{direction}:tok:{frappe.session.user}", t, t, window,
	)


def async_volume_exhausted(rows, mapping):
	"""True if charging `rows` write-rows against the ASYNC volume budget is denied — for the bulk-job
	worker, which has no HTTP response to fail with. Enforcement-off or an exempt caller -> False."""
	if not automation.is_enabled(_RATE_ENFORCEMENT):
		return False
	check = _volume_check(rows, "write", mapping, budget="async_")
	return bool(check and check[0] is not None)


def _throttle_response(check, mapping, reason=None):
	"""Given a `_bucket_pair` result, set the RateLimit-* headers + return the refusal, else None.

	WHICH bucket denied decides the answer, because they are different conditions and the standards
	treat them differently. The caller's OWN bucket means they sent too many: that is a client fault
	and RFC 6585 gives it 429. The SHARED bucket means the service is at capacity — the caller did
	nothing wrong, there is nothing for them to slow down, and RFC 9110 gives a temporary server-side
	unavailability 503. A 429 there would tell a partner on their first call of the day that they had
	exceeded a limit they never touched, and a well-built client would respond by reducing its
	concurrency, which does not help.

	`retry_after` is real in both cases: the limiter computes the exact seconds until the bucket holds
	enough tokens to pay, and a refused call never spends any."""
	if check is None:
		return None
	retry_after, remaining, by_shared = check
	if retry_after is None:
		return None
	_ratelimit_headers(mapping, remaining=remaining, retry_after=retry_after)
	if by_shared:
		return _fail(
			"server_busy",
			_("Server overloaded. Please try again after {0}s.").format(retry_after),
			503, retry_after=retry_after,
		)
	return _fail(
		"rate_limited",
		_("{0}. Retry in {1}s.").format(reason or _("Rate limit exceeded"), retry_after),
		429, retry_after=retry_after,
	)


def _meter_volume(rows, direction):
	"""Charge `rows` against the volume buckets (only when the enforcement switch is ON). Returns a
	429 `_fail` response if the daily budget is exhausted, else None. Exempt callers pass. Bulk
	endpoints call this with their exact row count (writes via _run_bulk, reads inline)."""
	if not automation.is_enabled(_RATE_ENFORCEMENT):
		return None
	_u, mapping, _s = _resolve_caller()
	return _throttle_response(
		_volume_check(rows, direction, mapping), mapping,
		reason=_("Daily {0} record quota exceeded").format(direction),
	)


def _rate_reset(remaining, limit, window):
	"""Seconds until the caller is back to the full advertised budget. Measured against `limit`, not the
	burst capacity, so it agrees with the Limit/Remaining on the same response and never exceeds one
	window. Full budget -> 0; unknown (limiter fail-open) -> one window, the safe over-estimate."""
	if remaining is None:
		return window
	deficit = max(limit - max(remaining, 0), 0)
	return -(-deficit * window // limit) if deficit else 0


def _ratelimit_headers(mapping, remaining=None, retry_after=None):
	"""X-RateLimit-* (+ Retry-After) on frappe.local.response_headers. Never raises.

	The X- spelling and delta-second Reset are frappe core's own, from `conf.rate_limit`, and also what
	partner HTTP clients and gateways parse. Writing the same three names here DISPLACES core's values,
	which measure microseconds of request time against a whole-site budget — a number no partner can
	act on. response_headers is applied last (app.py process_response), which is what lets ours win.

	Deliberately NOT the bare `RateLimit-Limit/-Remaining/-Reset`: that trio is a superseded revision of
	draft-ietf-httpapi-ratelimit-headers, which now defines `RateLimit`/`RateLimit-Policy` structured
	fields instead — so the bare names match neither core, nor the draft, nor common practice.

	No headers at all when there is no mapping (sysmgr), enforcement is off, or the rate is 0: a budget
	nothing meters is a lie, and a Limit of 0 reads to a client as a budget of nothing."""
	if not mapping:
		return
	try:
		hdrs = frappe.local.response_headers
		if retry_after is not None:  # a refusal always says when to retry, metered or not
			hdrs["Retry-After"] = str(retry_after)
		if not automation.is_enabled(_RATE_ENFORCEMENT):
			return
		cfg = _cfg()
		limit = cfg["per_token_rate"]
		if limit <= 0:
			return
		window = cfg["window_seconds"] or DEFAULTS["window_seconds"]
		hdrs["X-RateLimit-Limit"] = str(limit)
		hdrs["X-RateLimit-Reset"] = str(_rate_reset(remaining, limit, window))
		if remaining is not None:
			# Clamped: the bucket holds `per_token_burst` (2x limit), and "239 remaining of 120" is unreadable.
			hdrs["X-RateLimit-Remaining"] = str(min(max(remaining, 0), limit))
	except Exception:
		frappe.log_error(title="Partner API ratelimit headers failed (ignored)")


# -- idempotency (opt-in): make partner WRITE retries safe -------------------
# A client MAY send an Idempotency-Key on a POST/PUT/DELETE. First sight -> we claim it (the doc-name
# PK insert IS the lock), run the endpoint, store the response. A retry with the SAME key + args ->
# replay the stored response (no duplicate). Same key + DIFFERENT args -> 422. Key still in flight ->
# 409. No key -> behaves exactly as before (fully opt-in). Only 2xx responses are cached.
_IDEM_DT = "CRM Partner API Idempotency"
_IDEM_HEADER = "Idempotency-Key"  # IETF draft-ietf-httpapi-idempotency-key-header: replay, 422 different body, 409 in flight
_IDEM_CLEANUP = "Partner::Idempotency::cleanup"
_IDEM_STALE_SECONDS = 60  # a 'pending' claim older than this = a crashed run -> reclaimable


def _request():
	"""The live werkzeug request, or None when there is no HTTP context.

	`frappe.request` is a Local PROXY: it is NEVER None, and touching an attribute on it raises
	RuntimeError("object is not bound") when no request is bound — a test, the bench console, a
	background job, the scheduler. A bare `getattr(frappe, "request", None)` therefore hands back a
	live-looking proxy that detonates on first use, which surfaced as an opaque 500 from every
	endpoint called outside HTTP. This is the ONE request accessor; every introspecting helper below
	goes through it so a non-HTTP caller degrades to its documented default instead of crashing."""
	req = getattr(frappe, "request", None)
	if req is None:
		return None
	try:
		req.method  # force the proxy to resolve: an unbound Local raises HERE, not on the getattr
	except RuntimeError:
		return None  # no bound request — the callers' defaults below apply (silence is the contract)
	return req


def _idem_key():
	"""The client's key: the Idempotency-Key header first, then a body arg fallback."""
	req = _request()
	hdr = req.headers.get(_IDEM_HEADER) if req is not None else None
	return (hdr or frappe.form_dict.get("idempotency_key") or "").strip()


def _idem_name(user, key):
	return hashlib.sha256(f"{user}:{key}".encode()).hexdigest()  # not SQL — a deterministic doc name


def _fingerprint(fn_name):
	"""Stable hash of the logical request (endpoint + request args, minus framework/idempotency noise),
	so a retry with the same body replays and a reuse with a different body is rejected."""
	data = {k: v for k, v in (frappe.form_dict or {}).items()
	        if k not in ("cmd", "csrf_token", "idempotency_key")}
	return hashlib.sha256((fn_name + "|" + frappe.as_json(data)).encode()).hexdigest()  # not SQL — a fingerprint


def _idempotency_begin(user, key, fn_name):
	"""Claim the key, or short-circuit. Returns ('run', name) | ('replay', None) | ('conflict', None).
	On 'replay' the stored response is set; on 'conflict' a 409/422 _fail is set — caller just returns."""
	name = _idem_name(user, key)
	fp = _fingerprint(fn_name)
	row = frappe.db.get_value(
		_IDEM_DT, name, ["state", "request_fingerprint", "response_body", "creation"], as_dict=True
	)
	if row:
		if row.state == "pending":
			if (now_datetime() - get_datetime(row.creation)).total_seconds() <= _IDEM_STALE_SECONDS:
				_fail("conflict", _(
					"An earlier call with this Idempotency-Key is still running. Wait for it to answer "
					"and read its response; retry with the same key only if no response arrives."
				), 409)
				return "conflict", None
			# stale claim (a run that crashed mid-flight) -> reclaim it
			frappe.db.set_value(_IDEM_DT, name, {"request_fingerprint": fp, "creation": now_datetime()})
			frappe.db.commit()
			return "run", name
		if row.request_fingerprint != fp:
			_fail("conflict", _(
				"This Idempotency-Key was already used for a call with a different body. Send a fresh "
				"key for a new request, or resend the original body to replay the stored response."
			), 422)
			return "conflict", None
		frappe.local.response.update(frappe.parse_json(row.response_body or "{}"))  # replay
		return "replay", None
	# first sight -> claim (a duplicate insert on the sha256 PK is the concurrency lock)
	try:
		doc = frappe.new_doc(_IDEM_DT)
		doc.name = name
		doc.flags.name_set = True
		doc.update({"idempotency_key": key, "partner": user, "request_fingerprint": fp, "state": "pending"})
		doc.insert(ignore_permissions=True)  # authz-ok: tier-c — the claim row's `partner` is session.user
		frappe.db.commit()
		return "run", name
	except frappe.DuplicateEntryError:
		frappe.db.rollback()
		_fail("conflict", _("A request with this Idempotency-Key is already in progress."), 409)
		return "conflict", None


def _idempotency_store(name):
	"""After the endpoint ran: cache the response for replay — but ONLY a success. A 4xx/5xx (a _fail
	returned without raising, e.g. a 429 from a bulk volume check) releases the claim so a retry re-runs."""
	if frappe.local.response.get("http_status_code", 200) >= 400:
		_idempotency_release(name)
		return
	frappe.db.set_value(
		_IDEM_DT, name,
		{"state": "done", "response_body": frappe.as_json(dict(frappe.local.response)),
		 "status_code": frappe.local.response.get("http_status_code", 200)},
		update_modified=False,
	)


def _idempotency_release(name):
	"""Drop the claim so a retry actually re-runs (we never cache a failed write)."""
	try:
		frappe.db.delete(_IDEM_DT, {"name": name})
	except Exception:
		frappe.log_error(title="Idempotency release failed")


def purge_idempotency_keys():
	"""Daily: drop idempotency records past the retention window (scheduler; gated, ships dormant)."""
	if not automation.is_enabled(_IDEM_CLEANUP):
		return
	cutoff = add_to_date(now_datetime(), hours=-_cfg()["idempotency_window_hours"])
	frappe.db.delete(_IDEM_DT, {"creation": ["<", cutoff]})
	frappe.db.commit()


def _api(fn=None, *, bulk=False, read=False):
	"""Wrap an endpoint: run the ONE preamble, run it, and emit the unified contract on any failure.

	The lane is DECLARED here and never inferred from the request:
	  `read=True` — this endpoint READS. It charges read volume and never claims an idempotency key
	                (a read is already idempotent). Declared, not sniffed from the HTTP verb: the four
	                `*_get_bulk` are reads over POST, so the verb lies — and outside an HTTP context
	                (a test, a job, the scheduler) there is no verb to sniff at all.
	  `bulk=True` — the endpoint charges its OWN row count (via _run_bulk / _bulk_read / _list_ok);
	                the wrapper's 1-row charge is skipped.
	`test_the_declared_lane_matches_the_http_verb` locks these declarations against the whitelist.

	Volume: 1 row for a single endpoint; a bulk endpoint charges its true count. Rate: 1 call.
	Sysmgr/no-mapping callers are exempt. The endpoint writes its body via _ok() and returns None."""
	if fn is None:
		return functools.partial(_api, bulk=bulk, read=read)

	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		idem = None
		try:
			# The preamble, in this order on every endpoint: authorize, charge, dedupe the retry, act.
			# Authorizing first is what makes the kill switch fail-closed on a replayed key; charging
			# before the claim is what stops a retry loop running free.
			user, mapping, is_sysmgr = _load_caller()
			frappe.local.partner_ctx = (user, mapping, is_sysmgr)

			remaining = None
			if automation.is_enabled(_RATE_ENFORCEMENT):
				rate = _rate_check(1, mapping)
				if _throttle_response(rate, mapping):
					return
				remaining = rate[1] if rate else None
				# A bulk WRITE pays the general rate AND the in-flight limit that stops dedup-index deadlocks; a read takes no write lock.
				if bulk and not read and _throttle_response(_bulk_rate_check(mapping), mapping,
				                               reason=_("Bulk rate limit exceeded")):
					return
				if not bulk and _meter_volume(1, "read" if read else "write"):
					return

			# Stamped BEFORE fn() so every outcome carries the budget; after it, errors answered bare.
			_ratelimit_headers(mapping, remaining=remaining)

			key = _idem_key()
			if key and not read:  # a read is already idempotent; it never claims a key
				action, idem = _idempotency_begin(user, key, fn.__name__)
				if action != "run":  # replay / conflict body already set
					return

			# The body is already in frappe.local.response; a returned value (`_fail`'s sentinel) would be wrapped as `message`.
			fn(*args, **kwargs)
			if idem:
				_idempotency_store(idem)
		except Exception as e:
			# Roll back BEFORE writing the error body: swallowing the exception ends the request
			# normally, so Frappe's sync_database() would otherwise commit what the failed endpoint
			# already wrote. _idempotency_begin commits its claim separately, so the release still lands.
			frappe.db.rollback()
			code, http, message, fields, detail = _classify(e, fn.__name__)
			# _classify wrote an Error Log row for an unexpected failure. The rollback above cleared every
			# other pending write, so this commit persists that row and nothing else - the same reason
			# observability.capture.log_request commits its own row here. Without it the traceback dies with
			# the transaction and a 500 reaches the partner with no trace of why on our side.
			if code == "server_error":
				frappe.db.commit()
			extra = {"fields": fields} if fields else {}
			# The check already reached a structured verdict; carrying it means the partner and the request log read the SAME answer instead of parsing one English sentence.
			if detail:
				extra["detail"] = detail
			# No retry_after on this path: a scanner outage, a deadlock and a lock timeout have no known recovery time, and the bulk rate-limit window is an unrelated quantity. Only the limiter and the bulk write-conflict compute a real one, and both call _fail directly.
			_fail(code, message, http, **extra)
			if idem:
				_idempotency_release(idem)
		finally:
			frappe.local.partner_ctx = None

	wrapper._partner_lane = {"bulk": bulk, "read": read}  # introspected by the drift lock in tests/api
	return wrapper


def _bulk_error(i, e, fn_name):
	"""One failed record -> its entry in a bulk `results` array. Shared by the write and read
	lanes so a per-record failure looks IDENTICAL whichever bulk endpoint produced it."""
	code, _http, message, fields, detail = _classify(e, fn_name)
	# the throw populated message_log -> clear it so build_response doesn't leak `_server_messages` into the (otherwise clean) bulk envelope.
	frappe.clear_messages()
	frappe.local.message_log = []
	err = error_object(code, message)
	if fields:
		err["fields"] = fields
	if detail:
		err["detail"] = detail
	return {"index": i, "status": "error", "error": err}


def bulk_max(entity=None):
	"""The per-call ceiling for an entity. Enforcement (_bulk_guard) and discovery (_schema_ok) both
	read THIS, so the number advertised is always the number enforced."""
	cfg = _cfg()
	return cfg["file_bulk_max_records"] if entity == "file" else cfg["bulk_max_records"]


def bulk_read_max():
	"""The per-call ceiling for a bulk read: one list page, since a read holds no write lock."""
	return _cfg()["list_max_page"]


# An entity's own plural — the only part of the bulk vocabulary that varies by resource.
_BULK_COLLECTION = {"lead": "leads", "activity": "activities", "note": "notes",
                    "call": "calls", "file": "files", "ticket": "tickets", "comment": "comments"}


def bulk_keys(entity):
	"""The body key each bulk lane reads, per entity — `bulk_max`'s rule applied to the vocabulary.

	The lanes DO differ, and deliberately: a lane that takes ids reads `names`, a lane that takes new
	records reads the entity's own plural, and a lane that takes edits reads `updates`. That was already
	true of all five resources, but it was hand-typed at eighteen call sites and published nowhere, so a
	caller had to discover it by being refused. The endpoints read THIS and `_schema_ok` publishes it,
	so the key advertised is always the key read.

	The names themselves are the live contract and do not change: renaming a lane's key would break
	every integration already sending it."""
	return {"get": "names", "create": _BULK_COLLECTION[entity], "update": "updates", "delete": "names"}


def read_bulk_list(entity, lane):
	"""A bulk body's array, read through the ONE declared key for that entity and lane."""
	return _read_required_list(frappe.form_dict, bulk_keys(entity)[lane])


def _bulk_guard(items, direction, entity=None):
	"""Shared preamble for both bulk lanes: assert a JSON array, enforce the per-call ceiling, and
	charge VOLUME = len(items) rows in `direction`. Returns the 429 `_fail` sentinel when the daily
	budget is exhausted (the caller bare-`return`s), else None. The 1-call RATE cost was already
	charged by @_api(bulk=True)."""
	if not isinstance(items, list):
		frappe.throw(_("The records key of this body is not a JSON array. Send it as a JSON array, one "
		               "object per record, even when there is only one."))
	ceiling = bulk_read_max() if direction == "read" else bulk_max(entity)
	if len(items) > ceiling:
		frappe.throw(record_cap_message(ceiling, len(items), _("call")))
	return _meter_volume(len(items), direction)


def _undo_side_effects(depth):
	"""Run the after_rollback callbacks a failed bulk record registered, and drop them.

	rollback(save_point=X) never drains that queue (database.py:1196-1215), but File.before_insert
	writes the bytes to disk and only then registers its deleter on it — so a savepoint rollback
	leaves the bytes orphaned. HAND-ROLLED, JUSTIFIED: CallbackManager offers only run() (drains all)
	and reset() (discards all); neither is correct when the queue also holds callbacks from rows that
	succeeded. Draining by depth undoes one record without touching another's."""
	queue = frappe.db.after_rollback._functions
	added = []
	while len(queue) > depth:
		added.append(queue.pop())
	for func in reversed(added):
		try:
			func()
		except Exception:
			frappe.log_error(title="Partner API: bulk rollback callback failed")


class BulkDeadlock(Exception):
	"""A per-record savepoint rollback that itself raised = the DATABASE rolled the whole transaction
	back (a deadlock), destroying every savepoint. The caller decides the remedy, because it differs by
	lane: the sync endpoint returns a retryable 503; the async worker retries the batch under its own
	transaction. Raised by _process_bulk so neither lane re-implements the other's response."""


def _process_bulk(items, fn):
	"""The pure WRITE core: run `fn(index, item)` per record in its own savepoint -> partial success,
	returning (results, summary). No volume guard, no HTTP response, so BOTH lanes share ONE brain
	(sync via _run_bulk, async via the bulk-job worker). Raises BulkDeadlock if the transaction
	deadlocked (every row this call wrote is already gone, so a partial-success envelope would name
	rows that no longer exist)."""
	results, ok = [], 0
	for i, item in enumerate(items):
		sp = f"tc_bulk_{i}"
		depth = len(frappe.db.after_rollback._functions)
		frappe.db.savepoint(sp)
		try:
			results.append(fn(i, item))
			ok += 1
		except Exception as e:
			try:
				frappe.db.rollback(save_point=sp)
			except Exception as rollback_err:
				raise BulkDeadlock from rollback_err  # whole txn gone; the caller unwinds and decides
			_undo_side_effects(depth)  # the savepoint rolled back the DB; this undoes what it wrote to disk
			results.append(_bulk_error(i, e, "bulk"))
	return results, {"total": len(items), "succeeded": ok, "failed": len(items) - ok}


# How many per-record failures the batch verdict carries. Observability writes the verdict to a Code column on the logging hot path, so this is a sample, not the list; `summary` holds the true total.
_BULK_FAILURE_SAMPLE = 20


def _stamp_bulk_failures(results, summary):
	"""Record a partially- or wholly-failed batch as a FAILURE, without touching the response.

	The partial-success envelope is the partner contract and does not change: a bulk call answers 200
	with a per-record `results` array whatever happened inside it. But that made the request log claim
	a clean success for a call where 100 of 100 records were refused — HTTP 200, is_error 0, blank
	error columns — so the one place an operator looks was the one place the failure was invisible.
	The verdict is stashed on the request-local; `request_error()` is what reads it back.

	Two things this must NOT do. It must not file the batch under whichever code happened to land first
	— 99 validation_errors behind one server_busy is a validation_error batch — so the code is the MODAL
	one (ties break on first occurrence, which is Counter's own ordering). And it must not carry every
	failure: observability writes this dict verbatim to a Code column on the logging hot path, so a
	5000-record all-fail batch would write a multi-megabyte row. `summary` already holds the true total;
	`failures` is a bounded sample."""
	if not summary["failed"]:
		return
	failures = [dict(r["error"], index=r["index"]) for r in results if r.get("status") == "error"]
	code = Counter(f["code"] for f in failures).most_common(1)[0][0]
	frappe.local.partner_bulk_error = {
		"code": checked_code(code),
		"message": _("{0} of {1} records failed. Read the `results` array for each record's own "
		             "`error`, then resend only the records that failed.").format(
			summary["failed"], summary["total"]),
		"detail": {
			"summary": summary,
			"failures": failures[:_BULK_FAILURE_SAMPLE],
			"failures_sampled": min(len(failures), _BULK_FAILURE_SAMPLE),
		},
	}


def _run_bulk(items, fn, entity=None):
	"""WRITE lane (sync). Guard, process, emit. A deadlock stays a retryable 503 (unchanged): the whole
	txn is gone, so nothing was saved and the caller retries the whole call — a mid-request retry would
	fight the idempotency claim held in this same transaction, so retry is the async worker's job."""
	if _bulk_guard(items, "write", entity):
		return
	try:
		results, summary = _process_bulk(items, fn)
	except BulkDeadlock:
		frappe.db.rollback()
		return _fail(
			"write_conflict",
			_("A concurrent write conflicted with this batch and it was rolled back. "
			  "Nothing was saved. Retry the whole call."),
			503, retry_after=_cfg()["bulk_window_seconds"],
		)
	_stamp_bulk_failures(results, summary)
	_ok(summary=summary, results=results)


def _bulk_read(names, load, entity=None, page=None, **extra):
	"""READ lane. Load each record by `name` via `load(name)` -> the SAME partial-success envelope the
	write lane emits ({total, succeeded, failed} + input-ordered results). Results are input-ordered:
	results[i] is the i-th requested name, found or not. Charges the true row count as READ volume —
	a bulk read drains the read budget exactly like N single gets. `page(names)` answers, as sets, every record it proves on the caller's line; the rest, refusals included, is the single `load`'s."""
	if _bulk_guard(names, "read", entity):
		return
	results, ok, answered = [], 0, {}
	if page:
		try:
			answered = page(names)
		except Exception:
			frappe.log_error(title="Partner API: bulk page failed, answered record by record")  # each record still gets the single lane's own answer
			frappe.clear_messages()  # as `_bulk_error` does: a throw inside the page must not leak `_server_messages` into the envelope
			frappe.local.message_log = []
	for i, name in enumerate(names):
		try:
			data = answered[cstr(name)] if cstr(name) in answered else load(name)
			results.append({"index": i, "status": "success", "action": ACTION_FETCHED, "data": data})
			ok += 1
		except Exception as e:
			results.append(_bulk_error(i, e, "bulk_read"))
	summary = {"total": len(names), "succeeded": ok, "failed": len(names) - ok}
	_stamp_bulk_failures(results, summary)
	_ok(summary=summary, results=results, **extra)


def _page_info(total, offset, limit, count):
	"""The one paging block every paged read returns."""
	return {"total": total, "count": count, "offset": offset, "limit": limit, "has_more": (offset + count) < total}


# The date filters every paged read accepts: request key -> (column, operator).
DATE_FILTERS = {
	"created_after": ("creation", ">="),
	"created_before": ("creation", "<="),
	"updated_after": ("modified", ">="),
	"updated_before": ("modified", "<="),
}
DATE_NOTE = "dates are YYYY-MM-DD HH:MM:SS site time, a bare date is 00:00."


def date_text(doc, field):
	"""A date column as the text every partner view sends, or None — shaped by the one formatter."""
	return date_value(doc.get(field))


def date_filters(data):
	"""(column, op, value) for each DATE_FILTERS key the caller sent, each held to Datetime."""
	return [(col, op, cast_declared(None, key, data[key], "Datetime"))
	        for key, (col, op) in DATE_FILTERS.items() if data.get(key)]


def with_dates(doctype, filters, data):
	"""A filter dict as frappe's own filter rows, plus the DATE_FILTERS the caller sent."""
	rows = [make_filter_tuple(doctype, key, value) for key, value in filters.items()]
	return rows + [[doctype, col, op, value] for col, op, value in date_filters(data)]


def _bulk_read_page(doctype, filters, data, load, order="creation", page=None):
	"""Filter mode of a `*_get_bulk`: one page in its list's order, read through the id-mode loader; `filters` None is an empty page."""
	limit, offset = _page(data)
	total = frappe.db.count(doctype, filters) if filters is not None else 0
	names = frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=limit, limit_start=offset,
	                       order_by=_order_by(order)) if filters is not None else []
	return _bulk_read([str(n) for n in names], load, page=page, paging=_page_info(total, offset, limit, len(names)))


def _list_ok(collection, rows, total, offset, limit):
	"""The one list envelope: {total, count, offset, limit, has_more, <collection>}. Also where a list
	charges its read volume — the true row count, not the requested page size. Metering here rather
	than at each call site is why a list endpoint cannot be written that forgets to meter."""
	if _meter_volume(len(rows), "read"):
		return
	_ok(action=ACTION_FETCHED, data={**_page_info(total, offset, limit, len(rows)), collection: rows})


# -- discovery ---------------------------------------------------------------

_ADDRESSING = "Address a record by the `name` a create returns; `external_id` is only your label; retry a create with an Idempotency-Key."


def _schema_ok(entity, dedup, fields=None, **extra):
	"""The ONE discovery envelope every `*_schema` endpoint emits. `dedup` states in the caller's own
	language how this entity's uniqueness is decided — always by OUR logic, never by an `external_id`."""
	cfg = _cfg()
	data = {
		"entity": entity,
		"identity": {"addressed_by": "name", "note": _ADDRESSING},
		"dedup": dedup,
		"bulk": {"max_per_call": bulk_max(entity),
		         "max_per_read": bulk_read_max(),
		         "payload_key": bulk_keys(entity),
		         "list_page_max": cfg["list_max_page"],
		         "list_page_default": cfg["list_default_page"]},
	}
	if fields is not None:
		data["fields"] = fields
	data.update(extra)
	_ok(action=ACTION_FETCHED, data=data)


# -- gateway-error normaliser ------------------------------------------------
# Frappe validates the API key and parses the body in its OWN request layer
# (app.py: validate_auth / make_form_dict), BEFORE our endpoint runs — so a bad
# key, a malformed body, or a not-whitelisted call never reaches _api and comes
# back in Frappe's raw {exc_type, exc, _server_messages} shape. This `after_request`
# hook (app.py runs it AFTER handle_exception, with the response object) rewrites
# ANY error on a partner-API path into our unified contract. Success responses,
# our own already-contract errors, and every non-partner path pass through untouched.
# The prefix is GENERALISED (no trailing dot) so it covers every entity module that
# shares it: partner, partner_activity, partner_file, partner_call, partner_ticket.
_PARTNER_PATH = "/api/method/tatva_connect.api.partner"

# The framework layer answers with an exception CLASS, not a status, for the two errors it raises before
# any status is set. Mapping it to a status here means the sentences below are written once, by status.
_GATEWAY_STATUS = {exc.__name__: exc.http_status_code for exc in (frappe.AuthenticationError, frappe.PermissionError)}

# Frappe's own ValidationError status, read off the class so it follows the framework rather than being typed here.
_FRAPPE_VALIDATION_STATUS = frappe.ValidationError.http_status_code

# THE framework-refusal vocabulary, by status — every gateway normaliser (partner, MCP) reads its code here; anything unlisted is server_error.
_GATEWAY_CODES = {
	_FRAPPE_VALIDATION_STATUS: "bad_request",
	HTTPStatus.BAD_REQUEST: "bad_request",
	frappe.AuthenticationError.http_status_code: "unauthorized",
	frappe.PermissionError.http_status_code: "forbidden",
	frappe.DoesNotExistError.http_status_code: "not_found",
	frappe.RateLimitExceededError.http_status_code: "rate_limited",
}


def gateway_error(status_code, exc_type):
	"""(code, http) for a request the framework refused before any endpoint ran; each surface words its own sentence."""
	status = _GATEWAY_STATUS.get(exc_type) or (HTTPStatus.BAD_REQUEST if "JSONDecode" in (exc_type or "") else status_code)
	code = _GATEWAY_CODES.get(status, "server_error")
	return code, int(HTTPStatus.BAD_REQUEST if code == "bad_request" else (status or HTTPStatus.INTERNAL_SERVER_ERROR))


def _normalise_partner_error(request, status_code, exc_type):
	"""(code, http, message) for a framework-layer error on a partner path. Every branch names its own
	subject and its own next step: this is the ONE answer for a call that never reached an endpoint, so a
	caller who cannot act on it has nowhere else to look.

	What this layer KNOWS is the status; what it does not know is which check produced it. A framework 403
	covers a key without permission, a method that is not whitelisted and a refused guest call alike, so a
	branch here may list what is worth checking but may never assert one cause — a confident wrong remedy
	sends a developer to a second wrong turn, which is worse than the vague `Not permitted.` it replaced.
	An endpoint that DOES know its cause answers through _fail and never reaches this function.

	The ValidationError branch: that status reaching this hook means the FRAMEWORK refused the request
	before any endpoint ran, so it is a statement about the request and never `server_error`. Measured —
	a malformed body AND a plain GET carrying `Content-Type: application/json` both landed here, and most
	HTTP clients set that header by default, so a partner hit it on a perfectly valid read. Which check
	said no is not recorded, so the sentence lists what is worth checking and asserts no single cause."""
	code, http = gateway_error(status_code, exc_type)
	if code == "bad_request" and status_code == _FRAPPE_VALIDATION_STATUS:
		return code, http, _(
			"This request was refused before it reached an endpoint, as malformed. Three things carry "
			"this outcome: check that the body is valid JSON, that `Content-Type: application/json` is "
			"set only when a JSON body is actually being sent (a GET carrying it with no body lands "
			"here), and that the method name matches an endpoint in the partner API reference."
		)
	if code == "bad_request":
		return code, http, _(
			"The request body could not be read as JSON. Send a JSON body and set `Content-Type: "
			"application/json`."
		)
	if code == "unauthorized":
		return code, http, _(
			"This call carried no usable API key. Send `Authorization: token <api_key>:<api_secret>` on "
			"every request, and ask the operator to reissue the key if it has been rotated."
		)
	if code == "forbidden":
		return code, http, _(
			"This call was refused before it reached an endpoint, and the layer that refused it does not "
			"record which check said no. Three things carry this outcome: check that the method name "
			"matches an endpoint in the partner API reference, that the API key carries the Partner API "
			"User role, and that an enabled CRM Lead API Mapping exists for the key on the grain being "
			"addressed."
		)
	if code == "not_found":
		return code, http, _(
			"Nothing answered this call, and it was refused before any endpoint ran, so what was missing "
			"is not recorded. Check the method name against the partner API reference — every endpoint is "
			"called as /api/method/<module>.<method> — and check any record id in the body against the "
			"list endpoint for that resource."
		)
	if code == "rate_limited":
		return code, http, _(
			"The call budget for this API key is spent. Retry after the number of seconds given in the "
			"Retry-After header of this response."
		)
	# Deliberately does NOT claim the fault is ours or that it was logged: this branch also answers a 405, a 413 and a 415, and nothing here writes an Error Log row.
	return code, http, _(
		"This call was refused before it reached an endpoint and the framework answered with status {0}, "
		"which does not record whether the cause was the request or this service. Check the HTTP method, "
		"the path and the Content-Type against the partner API reference; if all three match, retry the "
		"call and contact support with that status and the time of the call."
	).format(http)


def normalise_partner_response(response=None, request=None):
	"""after_request hook (registered in hooks.py). Make EVERY partner-API error —
	including the framework-layer ones (bad key / malformed body / not-whitelisted) —
	speak our contract. Never raises (Frappe logs after_request failures, non-fatal)."""
	try:
		if response is None:
			return
		# The earliest pre-handler errors (bad key, malformed body) fire before Frappe
		# binds the request kwarg -> fall back to frappe.request so they STILL get the
		# contract instead of leaking Frappe's raw {exc_type, _server_messages} shape.
		if request is None:
			request = getattr(frappe, "request", None)
		if request is None:
			return
		if not (getattr(request, "path", "") or "").startswith(_PARTNER_PATH):
			return
		if response.status_code < 400:
			return
		body = frappe.parse_json(response.get_data(as_text=True) or "{}")
		if not isinstance(body, dict):
			body = {}
		if isinstance(body, dict) and body.get("status") == "error":
			return  # already our contract (an _api/_fail response) — leave it
		code, http, message = _normalise_partner_error(
			request, response.status_code, (body or {}).get("exc_type")
		)
		error = error_object(code, message)
		response.status_code = http
		response.set_data(frappe.as_json({"status": "error", "error": error}))
		response.headers["Content-Type"] = "application/json"
		# Write the SAME envelope onto frappe.local.response, not just the werkzeug one. A framework-layer
		# failure never reaches _api, so nothing else put an `error` there, and observability.log_request
		# (the next after_request hook) reads it from there: without this, the request log of a bad-key 401
		# records that the call failed but never why.
		if getattr(frappe.local, "response", None) is not None:
			frappe.local.response["error"] = error
	except Exception:
		frappe.log_error(title="normalise_partner_response failed")
