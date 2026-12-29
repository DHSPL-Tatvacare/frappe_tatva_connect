# Copyright (c) 2026, TatvaCare and Contributors
# See license.txt
"""The async bulk-job tier's HTTP surface: submit -> status -> results -> cancel.

A submit is CHEAP (validate the envelope, store the batch as the job's own private file, enqueue) so it
never holds a web worker on the batch itself; the partner_bulk worker drains the job through the SAME
create brain the sync endpoints use. Dormant until Bulk::Jobs::engine and its partners tick are enabled. States follow
Salesforce Bulk API 2.0 (Open -> UploadComplete -> InProgress -> JobComplete | Failed | Aborted).
"""
import base64
import binascii
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime

from tatva_connect.api._base import (
	_ASYNC_BULK,
	_ASYNC_BULK_PARTNERS,
	ACTION_CREATED,
	ACTION_FETCHED,
	ACTION_UPDATED,
	ASYNC_BULK_QUEUE,
	_api,
	_cfg,
	_fail,
	_idem_key,
	_list_ok,
	_ok,
	_order_by,
	_page,
	_request,
	_resolve_caller,
	base64_message,
	date_text,
	file_size_message,
	parse_json_arg,
	record_cap_message,
	throw_field,
)
from tatva_connect.automation import settings as automation
from tatva_connect.utils import delete_in_pace, due_now

_OPERATIONS = ("lead_create", "activity_create")  # Phase 1-2; call/note/file_attach are later phases
_FORMATS = ("inline", "csv", "jsonl", "xlsx")  # csv/xlsx are tabular; activity nesting needs jsonl
_NON_TERMINAL = ("Open", "UploadComplete", "InProgress")
_TERMINAL = ("JobComplete", "Failed", "Aborted")
CALL_EVALUATE = "call_evaluate"  # storage.call_ai's jobs: their calls settle themselves, so they take no submit slot and no reaper watches them
_JOB_TIMES = ("submitted_at", "started_at", "finished_at")  # read through the one partner timestamp shape


def _job_id():
	return frappe.form_dict.get("job_id")


def _owned_job(job_id, user, mp):
	"""The one owner-scoped loader: a partner sees only its own jobs; missing and out-of-scope answer the
	SAME generic not-found. A trusted sysmgr (no mapping) sees any."""
	job = frappe.db.get_value(
		"CRM Bulk Job", job_id,
		["name", "partner", "status", "operation", "total", "processed", "succeeded", "failed",
		 "error_summary", "submitted_at", "started_at", "finished_at"],
		as_dict=True,
	)
	if not job or (mp and job.partner != user):
		return None
	return job


def _attach_payload(job_name, content, fmt):
	"""Store the submitted batch as the job's OWN private file (M1: owned by the job, dies with it), so
	inline and uploaded jobs share one read path. The privacy floor keeps it private regardless."""
	ext = fmt if fmt in ("csv", "xlsx") else "jsonl"
	doc = frappe.new_doc("File")
	doc.file_name = f"{job_name}.{ext}"
	doc.attached_to_doctype = "CRM Bulk Job"
	doc.attached_to_name = job_name
	doc.is_private = 1
	doc.content = content
	doc.insert(ignore_permissions=True)  # authz-ok: tier-b — gated by _resolve_caller; file owned by the job


def _uploaded_bytes(cfg):
	"""The uploaded file's bytes, bounded to the byte cap AS they are read (never buffering an oversized
	body whole): multipart (frappe.request.files) or content_base64 (parity with the sync file endpoint,
	and testable). None if neither is present."""
	max_bytes = cfg["async_file_max_mb"] * 1024 * 1024
	over = file_size_message(cfg["async_file_max_mb"])
	req = _request()
	files = getattr(req, "files", None) if req else None
	if files:
		# The multipart body IS the file, so no request key is at fault and there is no fieldname to name.
		for f in files.values():
			if f.content_length and f.content_length > max_bytes:
				frappe.throw(over)
			raw = f.stream.read(max_bytes + 1)
			if len(raw) > max_bytes:
				frappe.throw(over)
			return raw
	b64 = frappe.form_dict.get("content_base64")
	if b64:
		if len(b64) * 3 // 4 > max_bytes:  # base64 expands ~4/3; reject before decoding
			throw_field(over, ["content_base64"])
		try:
			return base64.b64decode(b64, validate=True)
		except (binascii.Error, ValueError):
			throw_field(base64_message(), ["content_base64"])
	return None


def guard_webhook_url(doc, method=None):
	"""SSRF-guard a bulk-job completion webhook: a partner's outbound URL may not resolve to an internal
	or metadata address. Scoped to CRM Bulk Job webhooks so no unrelated webhook is touched."""
	if doc.webhook_doctype == "CRM Bulk Job" and doc.request_url:
		from tatva_connect.utils import assert_safe_public_url
		assert_safe_public_url(doc.request_url)


def queue_pressure(user, per_caller):
	"""The bounded-queue refusal as (code, message, http), or None. Held here so EVERY submit path —
	the HTTP endpoint and the Desk import alike — pushes back on the same two caps.

	`per_caller` asks for the caller's OWN cap as well as the shared one: true for a partner and for a
	Desk operator, false only for a trusted sysmgr calling the API with no mapping."""
	cfg = _cfg()
	if per_caller and frappe.db.count("CRM Bulk Job", {"partner": user, "status": ["in", _NON_TERMINAL], "operation": ["!=", CALL_EVALUATE]}) \
			>= cfg["async_concurrent_jobs_per_partner"]:
		return ("rate_limited", _(
			"This API key already has {0} jobs in flight, which is the most it may hold at once. Poll "
			"partner_bulk_job.get until one reaches a terminal state, then submit this job again."
		).format(cfg["async_concurrent_jobs_per_partner"]), 429)
	if frappe.db.count("CRM Bulk Job", {"status": ["in", _NON_TERMINAL], "operation": ["!=", CALL_EVALUATE]}) >= cfg["async_global_queue_max"]:
		return ("server_busy", _(
			"The bulk-job queue is holding its maximum of {0} jobs and this one was not accepted. "
			"Nothing was submitted; retry after the number of seconds given in `error.retry_after`."
		).format(cfg["async_global_queue_max"]), 503)
	return None


def submit_job(user, operation, fmt, payload, *, total=0, idempotency_key=None, extra=None):
	"""Insert the job, own its payload, enqueue the worker — the ONE submit path, HTTP and Desk alike.

	`extra` carries columns only one lane knows about (the Desk import names itself on the job), so a
	second creator never has to exist to add a field."""
	job = frappe.new_doc("CRM Bulk Job")
	job.update({"partner": user, "operation": operation, "input_format": fmt, "status": "UploadComplete",
	            "idempotency_key": idempotency_key, "submitted_at": now_datetime(), "total": total,
	            "bulk_lane": automation.QUIET, **(extra or {})})
	job.insert(ignore_permissions=True)  # authz-ok: tier-b — gated by the caller's own authz (_resolve_caller on the API lane, has_permission on the Desk lane)
	_attach_payload(job.name, payload, fmt)
	frappe.enqueue("tatva_connect.api.partner_bulk_worker.process_job", queue=ASYNC_BULK_QUEUE,
	               bulk_job_id=job.name, timeout=_cfg()["async_job_timeout_seconds"],
	               enqueue_after_commit=True)
	return job.name


@frappe.whitelist(methods=["POST"])
@_api
def create(**_kwargs):
	"""Submit an async bulk-create job. Body: {operation, format?, records?}. Returns 202 {job_id, status}.
	Idempotent on the Idempotency-Key header (a resubmit replays the same job)."""
	if not automation.is_enabled(_ASYNC_BULK_PARTNERS):
		return _fail("forbidden", _(
			"The async bulk-job tier is not enabled on this site. Ask the operator to enable it, or send "
			"the records through the synchronous bulk endpoint for this resource."
		), 403)
	user, mp, _is = _resolve_caller()
	data = frappe.form_dict
	operation, fmt = data.get("operation"), (data.get("format") or "inline")
	if operation not in _OPERATIONS:
		return _fail("validation_error", _(
			"`operation` reads `{0}` and this tier runs only: {1}. Send one of those values."
		).format(operation, ", ".join(_OPERATIONS)), 400, fields=["operation"])
	if fmt not in _FORMATS:
		return _fail("validation_error", _(
			"`format` reads `{0}` and this tier accepts only: {1}. Send one of those values, or omit "
			"`format` to submit the records inline."
		).format(fmt, ", ".join(_FORMATS)), 400, fields=["format"])

	# Backpressure: a bounded queue refused cheaply; the caps themselves live in queue_pressure.
	cfg = _cfg()
	pressure = queue_pressure(user, mp)
	if pressure:
		code, message, http = pressure
		return _fail(code, message, http, retry_after=cfg["bulk_window_seconds"])

	# Inline is shape-checked here; a file's bytes are size-capped and stored as-is (the worker screens
	# and parses). CSV carries only flat lead-core; activity needs the nesting of JSONL.
	if fmt == "inline":
		records = parse_json_arg(data.get("records"), "records") if isinstance(data.get("records"), str) else data.get("records")
		if not isinstance(records, list) or not records:
			return _fail("validation_error", _(
				"An inline job carries its records in the body and `records` holds none. Send `records` "
				"as a JSON array with at least one object in it."
			), 400, fields=["records"])
		if len(records) > cfg["async_inline_max_records"]:
			return _fail("validation_error", record_cap_message(
				cfg["async_inline_max_records"], len(records), _("inline job")), 400, fields=["records"])
		payload, total = "\n".join(json.dumps(r) for r in records), len(records)
	else:
		if fmt == "csv" and operation != "lead_create":
			return _fail("validation_error", _(
				"CSV carries flat lead columns only, so it cannot express a {0} record. Resubmit this "
				"job with `format` set to jsonl."
			).format(operation), 400, fields=["format"])
		# Idempotency fingerprints form_dict only, so a multipart file is invisible; an idempotent file submit must use content_base64.
		if _idem_key() and not data.get("content_base64"):
			return _fail("validation_error", _(
				"A multipart upload cannot be replayed, because the Idempotency-Key fingerprint is taken "
				"from the request body only. Send the same bytes as `content_base64`, or drop the "
				"Idempotency-Key header."
			), 400, fields=["content_base64"])
		payload = _uploaded_bytes(cfg)
		if payload is None:
			return _fail("validation_error", _(
				"A {0} job carries its records as a file and none arrived. Send the file as a multipart "
				"upload, or send its bytes as `content_base64`."
			).format(fmt), 400, fields=["content_base64"])
		total = 0  # the worker counts records once it parses the file

	job_name = submit_job(user, operation, fmt, payload, total=total, idempotency_key=_idem_key(),
	                      extra={"bulk_lane": (mp and mp.get("bulk_lane")) or automation.QUIET})  # the contract decides; the partner cannot
	frappe.local.response["http_status_code"] = 202
	_ok(action=ACTION_CREATED, data={"job_id": job_name, "status": "UploadComplete"})


@frappe.whitelist(methods=["GET"])
@_api(read=True)
def get(**_kwargs):
	"""Status of one job, owner-scoped. Returns its state and counts."""
	user, mp, _is = _resolve_caller()
	job = _owned_job(_job_id(), user, mp)
	if not job:
		return _fail("not_found", _(
			"No job submitted by this API key has the id `{0}`. Check the value against the `job_id` "
			"returned by partner_bulk_job.create; a job is readable only by the key that submitted it."
		).format(_job_id()), 404, fields=["job_id"])
	_ok(action=ACTION_FETCHED, data={**job, **{f: date_text(job, f) for f in _JOB_TIMES}})


@frappe.whitelist(methods=["GET"])
@_api(read=True, bulk=True)
def results(**_kwargs):
	"""Per-record outcomes of one job, paginated. The same list envelope every read uses."""
	user, mp, _is = _resolve_caller()
	job = _owned_job(_job_id(), user, mp)
	if not job:
		return _fail("not_found", _(
			"No job submitted by this API key has the id `{0}`. Check the value against the `job_id` "
			"returned by partner_bulk_job.create; a job is readable only by the key that submitted it."
		).format(_job_id()), 404, fields=["job_id"])
	limit, offset = _page(frappe.form_dict)
	total = frappe.db.count("CRM Bulk Job Result", {"job": job.name})
	rows = frappe.get_all(
		"CRM Bulk Job Result", filters={"job": job.name},
		fields=["record_index", "action", "record_name", "error_code", "error_message",
		        "error_fields", "error_detail"],
		order_by=_order_by("record_index", "asc"), start=offset, page_length=limit,
	)
	_list_ok("results", [_result_view(r) for r in rows], total, offset, limit)


def _result_view(row):
	"""One stored result -> the partner shape. `error_fields` and `error_detail` are stored as JSON text
	and handed back as JSON, so an async per-record failure reads EXACTLY like its sync twin's `error`
	object rather than making a client parse a string one lane and a dict the other."""
	row["error_fields"] = frappe.parse_json(row["error_fields"]) if row.get("error_fields") else None
	row["error_detail"] = frappe.parse_json(row["error_detail"]) if row.get("error_detail") else None
	return row


@frappe.whitelist(methods=["POST"])
@_api
def cancel(**_kwargs):
	"""Clean cancel. A not-yet-started job is dropped to Aborted; a running job is flagged and the worker
	compensates (deletes only the records IT created) before ending Aborted."""
	user, mp, _is = _resolve_caller()
	job = _owned_job(_job_id(), user, mp)
	if not job:
		return _fail("not_found", _(
			"No job submitted by this API key has the id `{0}`. Check the value against the `job_id` "
			"returned by partner_bulk_job.create; a job is readable only by the key that submitted it."
		).format(_job_id()), 404, fields=["job_id"])
	if job.status in _TERMINAL:
		return _fail("conflict", _(
			"This job already reached `{0}` and a finished job cannot be cancelled. Read "
			"partner_bulk_job.results for what it wrote."
		).format(job.status), 409)
	from tatva_connect.api.partner_bulk_worker import request_cancel

	_ok(action=ACTION_UPDATED, data={"job_id": job.name, "status": request_cancel(job.name)})


def purge_expired_jobs():
	"""Scheduler (gated, dormant): drop a finished job's uploaded file once past the retention window.
	The job and its per-record results stay, so a journey it started still reads its notification choices."""
	if not automation.is_enabled(_ASYNC_BULK):  # the tier's own housekeeping, on exactly when the tier is
		return
	from tatva_connect.api.partner_bulk_worker import _drop_payload_file, _payload_file
	# Only jobs that still hold a file are looked at, so a job already cleared is never visited again.
	holders = frappe.get_all("File", filters={"attached_to_doctype": "CRM Bulk Job"}, pluck="attached_to_name")
	if not holders:
		return
	cutoff = add_to_date(now_datetime(), days=-_cfg()["async_results_retention_days"])
	expired = due_now("CRM Bulk Job", "finished_at", before=cutoff,
	                  filters=[["status", "in", _TERMINAL], ["name", "in", holders]], pluck="name")
	files = [name for name in map(_payload_file, expired) if name]
	left = delete_in_pace("File", files, _drop_payload_file)
	if left:
		frappe.log_error(title=f"Bulk job purge left {len(left)} files", message="\n".join(left))
