"""Shared low-level utilities for tatva_connect."""
import ipaddress
import os
import re
import socket
import time
from typing import NoReturn
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import cstr, format_duration

# A field NAME that carries a secret, whatever the value looks like. This is the general rule: a new
# secret is covered by being named like one, so no per-secret code is ever added here.
_SECRET_NAME = r"[A-Za-z0-9_.\-]*(?:secret|token|password|passwd|api[_-]?key|apikey)[A-Za-z0-9_.\-]*"
# `name=value`, `name: value`, `"name": "value"` and `'name': 'value'` all read the same way.
_KEYED_SECRET = re.compile(rf"({_SECRET_NAME})([\"']?\s*[=:]\s*)([\"']?)([^\s&\"'\\,;)}}\]]*)", re.IGNORECASE)
# A Facebook token travels bare in a header and in Meta's own error text, so shape catches what name cannot.
_SHAPED_SECRET = re.compile(r"EAA[A-Za-z0-9_\-]{10,}")
_VISIBLE = 4
_STARS = "*" * 8


# The ONE shape a partner reads a timestamp in: site time, no offset, no microseconds (api-docs conventions).
PARTNER_DATETIME = "%Y-%m-%d %H:%M:%S"


class CheckReport:
	"""The `{ok, checks}` verdict every Desk Validate button returns and `tatva_show_check_report` draws."""

	def __init__(self):
		self.checks = []

	def check(self, label, passed, detail=""):
		"""Record one line of the verdict; returns `passed` so a failed prerequisite can stop the report."""
		self.checks.append({"label": label, "passed": bool(passed), "detail": detail})
		return passed

	def as_dict(self):
		return {"ok": bool(self.checks) and all(c["passed"] for c in self.checks), "checks": self.checks}


def date_value(value):
	"""A stored datetime as the text a partner reads, or None — the one formatter every surface shares.

	Microseconds are cut because the published contract is `YYYY-MM-DD HH:MM:SS` and a caller parsing that
	shape chokes on the tail; a seam that formatted its own was how one payload carried two shapes."""
	if not value:
		return None
	moment = frappe.utils.get_datetime(value)
	return moment.strftime(PARTNER_DATETIME) if moment else None


def is_desk_user() -> bool:
	"""Is the caller signed in as staff: never a guest or a portal customer."""
	user = frappe.session.user
	return user != "Guest" and frappe.get_cached_value("User", user, "user_type") == "System User"


def app_script(filename) -> str:
	"""The address of a browser file every app loads from `public/js`, versioned by its mtime so a release is fetched afresh."""
	return f"/assets/tatva_connect/js/{filename}?v={int(os.path.getmtime(frappe.get_app_path('tatva_connect', 'public', 'js', filename)))}"


def column_width(doctype, fieldname):
	"""The characters a text column holds, read as frappe's own `_validate_length` reads it."""
	df = frappe.get_meta(doctype).get_field(fieldname)
	return frappe.utils.cint(df.get("length")) or frappe.utils.cint(frappe.db.type_map[df.fieldtype][1])


def mask_value(secret: str) -> str:
	"""One secret, masked: a few leading and trailing characters stay readable so an operator can still
	compare and identify the value, and the middle is replaced by a fixed run of asterisks so the length
	is not disclosed either. A value too short to show ends of is masked whole."""
	secret = str(secret or "")
	if len(secret) < 4 * _VISIBLE:
		return _STARS if secret else secret
	return f"{secret[:_VISIBLE]}{_STARS}{secret[-_VISIBLE:]}"


def mask_secrets(text: str, extra=()) -> str:
	"""THE masker: every secret this app can put into a log or a message goes out through here.

	Two rules, both by SHAPE rather than by value, so nothing is decrypted out of the database to write
	a log line. A named field (`client_secret=`, `access_token:`, `"webhook_hmac_secret": "..."`) has its
	value masked whatever that value is, which is what covers a webhook token, an HMAC secret or an API
	key without another line of code. A bare Facebook `EAA...` token is masked on its own shape, because
	it rides an Authorization header and Meta echoes it back inside its own error text under no key at all.

	`extra` masks values the caller already holds, for the in-flight token that is not yet stored anywhere.

	What it cannot catch: a secret written into prose with no name beside it and no recognisable shape.
	It deliberately over-masks instead of under-masking, so a field merely NAMED like a secret loses its
	value even when that value is harmless. A log is cheaper to blind than a credential is to rotate.

	Masking is applied on the way OUT only. It never touches a value that is used."""
	text = str(text or "")
	if not text:
		return text
	for value in extra:
		if value and len(str(value)) >= 6:
			text = text.replace(str(value), mask_value(value))
	text = _KEYED_SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{mask_value(m.group(4))}", text)
	return _SHAPED_SECRET.sub(lambda m: mask_value(m.group(0)), text)


def trim_credentials(doc, *fields: str) -> None:
	"""Strip whitespace a paste carried into a credential field, before it is encrypted and sent.

	A token copied from a terminal or a mail client routinely arrives with a leading or trailing space,
	a Password field renders it as dots so nobody can see it, and the provider rejects a credential the
	operator can see nothing wrong with. A field left untouched holds Frappe's asterisk placeholder,
	which is never a pasted value and is left alone.
	"""
	for field in fields:
		value = doc.get(field)
		if not isinstance(value, str):
			continue
		trimmed = value.strip()
		if not trimmed or trimmed == value or set(trimmed) == {"*"}:
			continue
		doc.set(field, trimmed)


def assert_safe_public_url(url: str, allowed_hosts: "str | list | None" = None,
                            field: "str | None" = None) -> None:
	"""Block an outbound fetch whose host resolves to an internal / non-public address (SSRF).

	Fail-closed: raises frappe.ValidationError on anything unsafe (bad scheme/host, off-domain,
	unresolvable, or resolving to a non-global IP). The single `is_global` test covers every
	special-use range in one rule — private/loopback/link-local/reserved/multicast/unspecified
	AND CGNAT (100.64.0.0/10) and any future reserved range — e.g. 169.254.169.254 cloud metadata,
	a 10.x host, or a 100.64.x carrier-NAT address. Does NOT defend against DNS-rebinding TOCTOU
	between this resolve and the later fetch — accepted, out of scope.

	`allowed_hosts` is an optional host or list of hosts (e.g. an operator-configured per-account
	allowlist): when non-empty the URL host must equal or be a sub-domain of one of them; an
	empty/blank allowlist applies no host restriction (the private-IP block still runs).

	`field` names the request argument the URL arrived in, so an API caller reads it from `error.fields`
	instead of parsing the sentence. A Desk or internal caller names none and the refusal carries none.
	"""
	parsed = urlparse(url or "")
	host = parsed.hostname
	if parsed.scheme not in ("http", "https") or not host:
		_block(url, field,
		       _("its scheme is neither http nor https, or it names no host"),
		       _("Send an absolute URL that begins with https:// and carries a host name."))

	hosts = [allowed_hosts] if isinstance(allowed_hosts, str) else list(allowed_hosts or [])
	if hosts and not any(host == h or host.endswith("." + h) for h in hosts):
		_block(url, field,
		       _("its host `{0}` is not one of the hosts the operator allowed: {1}").format(
			       host, ", ".join(hosts)),
		       _("Send a URL on one of those hosts, or ask the operator to add this host to the allowlist."))

	try:
		infos = socket.getaddrinfo(host, None)
	except OSError:
		_block(url, field,
		       _("its host `{0}` does not resolve").format(host),
		       _("Check the host name, then send a URL on a host that resolves from the public internet."))

	for info in infos:
		ip = info[4][0]
		if not ipaddress.ip_address(ip).is_global:
			_block(url, field,
			       _("its host resolves to {0}, which is not a public internet address").format(ip),
			       _("Send a URL whose host resolves to a public address; an address on the internal "
			         "network is never fetched."))


def _block(url: str, field: "str | None", cause: str, next_step: str) -> NoReturn:
	"""The ONE unsafe-URL refusal: what was found, then the one thing to do about it.

	Routed through `_base.throw_field` — the app's single seam for naming the offending input — rather
	than attaching `fields` here, so this does not become a second copy of that mechanism. The import is
	function-level because utils is the lower layer; `taxonomy/program_mode.py` reaches for it the same way."""
	from tatva_connect.api._base import throw_field

	frappe.log_error(title="Blocked unsafe outbound URL", message=f"{cause}: {url}")
	throw_field(_("This call names an unsafe URL — {0}. {1}").format(cause, next_step),
	            [field] if field else [])


def spend_rate_limit(scope: str, ident: str, limit: int, window: int, message: str,
                     exc=None) -> None:
	"""THE fixed-window redis counter for a NAMED subject — a user, a phone line, a phone number.

	Frappe's own `@rate_limit` keys on the request IP or a form field and nothing else, so it cannot
	express any of those (an office NATs to one address, and a telephony account is not in form_dict).
	It stays the right tool on a guest door, where an IP is the only identity there is; this is the
	right tool everywhere a subject has a name.

	Scope names follow `<area>-rl:<subject>` — `intake-rl:ip`, `telephony-rl:account`, `mcp-rl:user`.

	`exc` overrides the refusal class for a caller whose surface reads only certain statuses: intake
	throws a 417 because frappe's uploader shows the server message on 403/417 alone, and a 429 there
	reaches the visitor as "the file might be corrupted". Everyone else gets the 429 the name implies.

	A `{wait}` in `message` becomes the time left in this window, so a refused person knows when to come back."""
	key = frappe.cache.make_key(f"{scope}:{ident}")
	# One MULTI/EXEC: the first hit opens the window, and a count can never outlive it (a get-then-setex let an expiry between the two leave a key with no TTL).
	pipe = frappe.cache.pipeline()
	pipe.incrby(key, 1)
	pipe.expire(key, window, nx=True)
	if pipe.execute()[0] > limit:
		wait = format_duration(max(frappe.cache.ttl(key), 1))
		frappe.throw(message.replace("{wait}", wait), exc=exc or frappe.RateLimitExceededError)


# Compare-and-act on a lease in one atomic step: only the holder of the token may extend or hand it back.
_HOLD_IF_HELD = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) end return 0"
_RELEASE_IF_HELD = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


def book_drain(key: str, seconds: int) -> str | None:
	"""Take the ONE-drain lease for `key`: its token for the caller that wins, None for every other.

	`frappe.cache` IS a redis client, so SET NX EX takes it in one atomic move where a read-then-write would
	race. The webhook spine and the workflow drain both lease through here, so "exactly one drain works this
	pile" is one mechanism rather than two. It is a LEASE, not a lock: `seconds` is how long the pile stays
	held once a drain stops speaking for it, so a worker that dies frees the pile in that time rather than
	holding it for as long as a job may run. A drain that works for longer says so with `hold_drain`."""
	token = frappe.generate_hash(length=16)
	return token if frappe.cache.set(frappe.cache.make_key(key), token, nx=True, ex=seconds) else None


def hold_drain(key: str, seconds: int, token: str | None = None) -> None:
	"""Keep this drain's lease alive while it works; with `token`, only while this caller still holds it, so a pass whose lease lapsed never extends the next pass's."""
	if token is None:
		frappe.cache.expire_key(key, seconds)
		return
	frappe.cache.eval(_HOLD_IF_HELD, 1, frappe.cache.make_key(key), token, seconds)


def release_drain(key: str, token: str | None = None) -> None:
	"""Hand the lease back; with `token`, only if this caller still holds it. Without one it is the spine's hand-off, where the job that releases is not the request that booked."""
	if token is None:
		frappe.cache.delete_value(key)
		return
	frappe.cache.eval(_RELEASE_IF_HELD, 1, frappe.cache.make_key(key), token)


# Share of frappe's own QueueOverloaded ceiling every producer stays below, so a refused job is never its doing.
LANE_BUSY_SHARE = 0.4

# The backlog no producer adds to, whatever that ceiling is: minutes behind is minutes behind at 500 or at 5000.
LANE_BACKLOG_CAP = 200


def read_committed() -> None:
	"""Every later transaction on this job's connection reads what others have committed: no 1020 on a re-read, no insert gap-lock deadlock."""
	if not getattr(frappe.local, "job", None):
		return  # only a background job owns its connection; a request or a test would carry the setting past this call
	frappe.db.sql("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")  # sqli-ok: a constant statement; frappe has no isolation API for MariaDB


def lane_depth(queue: str) -> int:
	"""How many jobs are waiting on a lane — RQ's own count, asked, never modelled."""
	from frappe.utils.background_jobs import get_queue

	return get_queue(queue).count


def lane_busy_at() -> int:
	"""Depth at which producers stop feeding a lane: a share of frappe's own refusal point, capped at a real backlog."""
	from frappe.utils.background_jobs import MAX_QUEUED_JOBS

	ceiling = frappe.utils.cint(frappe.conf.max_queued_jobs) or MAX_QUEUED_JOBS
	return min(int(ceiling * LANE_BUSY_SHARE), LANE_BACKLOG_CAP)


def lane_has_room(queue: str) -> bool:
	"""THE back-pressure check: every producer asks it before adding work to a lane."""
	return lane_depth(queue) < lane_busy_at()


ROOM_WAIT_SECONDS = 2  # how long a producer sleeps before asking its lanes again
ROOM_WAIT_LIMIT = 30  # how long a producer holds for room before carrying on: the lane's other workers may be busy or gone
DELETE_LANE = "default"  # where frappe's delete_doc queues its per-record `delete_dynamic_links` cleanup


def _own_lanes() -> set[str]:
	"""The lanes the worker running this job drains; empty outside a job. Waiting on one cannot end: that worker is busy waiting."""
	from frappe.utils.background_jobs import get_redis_conn
	from rq import get_current_job
	from rq.worker import Worker

	job = get_current_job()
	if not (job and job.worker_name):
		return set()
	worker = Worker.find_by_key(Worker.redis_worker_namespace_prefix + job.worker_name, connection=get_redis_conn())
	return set(worker.queue_names()) if worker else set()


def wait_for_room(*queues: str, stop=None, limit=ROOM_WAIT_LIMIT) -> None:
	"""Hold while any of `queues` is at its busy mark, for at most `limit` seconds (None: until there is room or `stop()`).

	A lane this job's own worker drains is never waited on: the worker is running this wait, so that lane cannot shrink."""
	from frappe.utils.background_jobs import get_queue

	own = _own_lanes()
	lanes = [queue for queue in queues if get_queue(queue).name not in own]
	until = None if limit is None else time.monotonic() + limit
	while not all(lane_has_room(queue) for queue in lanes):
		if (stop and stop()) or (until is not None and time.monotonic() >= until):
			return
		time.sleep(ROOM_WAIT_SECONDS)


def rollback() -> None:
	"""Roll back AND drop frappe's pending webhook queue: a bare rollback leaves it pointing at a flush that is no longer registered."""
	frappe.db.rollback()
	frappe.local._webhook_queue = None


def due_now(doctype, clock, filters=None, before=None, **kwargs):
	"""Rows whose `clock` has come — THE one way this app asks that, because an UNSET clock must never be due.

	Frappe rewrites a range filter as `IFNULL(col, '0001-01-01') <= now`, so a NULL clock reads as overdue
	since the year 1: a finished cohort cleared its clock and re-ran its whole population every pass."""
	return frappe.get_all(doctype, filters=_clock_clause(clock, "<=", before) + list(filters or []), **kwargs)


def next_clock_at(doctype, clock, filters=None, after=None):
	"""The earliest `clock` still ahead, or None — the other half of `due_now`, asked the same way."""
	return frappe.db.get_value(doctype, _clock_clause(clock, ">", after) + list(filters or []), clock,
	                           order_by=f"{clock} asc")


def _clock_clause(clock, operator, when):
	"""A clock question, with the unset rows excluded rather than left to `IFNULL` to place."""
	return [[clock, "is", "set"], [clock, operator, when or frappe.utils.now_datetime()]]


# The database rolled the WHOLE transaction back to break a tie: nothing this request wrote survives, savepoints included.
TRANSACTION_LOST = (frappe.QueryDeadlockError, frappe.QueryTimeoutError)


def retry_on_deadlock(fn, errors=TRANSACTION_LOST, tries=3):
	"""Run fn(); on a transient deadlock roll back in full and retry with backoff; the last one propagates, any other error at once."""
	for attempt in range(tries):
		try:
			return fn()
		except errors:
			rollback()
			if attempt == tries - 1:
				raise
			time.sleep(0.15 * (attempt + 1))


def delete_in_pace(doctype: str, names, delete_one) -> list:
	"""THE way to delete a data-sized set: paced to the cleanup lane, one commit per record, and the names still present returned, never swallowed."""
	failed = []
	for name in names:
		wait_for_room(DELETE_LANE)
		try:
			delete_one(cstr(name))  # cstr: an int name reaches frappe's child-table DELETE unquoted and scans the table
			frappe.db.commit()
		except Exception:
			rollback()  # the caller reports what is left, so a failure here is data, not an exception
			failed.append(name)
	return [name for name in failed if frappe.db.exists(doctype, name)]
