# Copyright (c) 2026, TatvaCare and contributors
# For license information, please see license.txt
"""CALL EVALUATION — a call's recording becomes text through the ticked speech Flow Model, then a rubric Flow Skill scores it on Flow's Assistant.

    request(calls, rubric)   the ONE door in: the Call Logs app today, a workflow node later
    drain()                  ONE paced drain on the bulk lane: one transcription at a time, at most IN_FLIGHT Flow runs
    on_evaluated(run)        Flow's own on_complete callback: only books the drain, which reads the run and stores the score

State lives on `CRM Call Media` (`evaluation_*`); one `CRM Bulk Job` per request carries the batch's progress, and
its end is one bell notice. Progress rides frappe's realtime `bulk_job_progress`, the event the bulk worker already sends.
"""
import re

import frappe
from frappe import _
from frappe.flow.assistant.assistant import ASSISTANT_AGENT_NAME
from frappe.utils import now_datetime

from tatva_connect.api import partner_bulk_job
from tatva_connect.api._base import ASYNC_BULK_QUEUE
from tatva_connect.api.partner_bulk_worker import finish_job
from tatva_connect.automation import settings as automation
from tatva_connect.notifications import dispatch
from tatva_connect.storage import call_media
from tatva_connect.utils import book_drain, hold_drain, read_committed, release_drain, rollback

SWITCH = "Bulk::Jobs::evaluation"
OPERATION = partner_bulk_job.CALL_EVALUATE
JOB_DT = "CRM Bulk Job"
MEDIA_DT, CALL_DT = call_media.MEDIA_DT, call_media.CALL_DT
SPEECH_FIELD = "custom_speech_model"
EVENT = "bulk_job_progress"
CALL_LOGS_APP = "call-logs"  # the Studio app the bell notice opens

QUEUED, TRANSCRIBING, EVALUATING, DONE, FAILED = "Queued", "Transcribing", "Evaluating", "Done", "Failed"
BUSY = (QUEUED, TRANSCRIBING, EVALUATING)

MAX_CALLS = 100  # one request's cap: a page of calls, never the whole table
IN_FLIGHT = 2  # Flow runs at once, so the flow server and the provider are never flooded
DRAIN_LOCK = "tatva:call_ai:drain"
LEASE_SECONDS = 600  # renewed per call; a dead worker frees the pile in this time
SLICE_SECONDS = 1800  # one drain's budget; what is left books the next drain
TRANSCRIBE_TIMEOUT = 300

# The reply shape the parser reads (the AI evals platform's call QA shape); the rubric skill brings the dimensions and gates.
REPLY_CONTRACT = (
	"Score the call transcript below against the rubric. Award points only for what the transcript clearly shows. "
	"Reply with ONLY a JSON object, no prose and no code fence: "
	'{"summary": "<two lines on the call>", "score": <sum of dimension scores normalised to 0-100, a whole number>, '
	'"dimensions": [{"name": "<dimension as the rubric names it>", "score": <number>, "max": <number>, "evidence": "<one line, quoting the transcript>"}], '
	'"gates": [{"name": "<compliance gate as the rubric names it>", "passed": <true or false>, "evidence": "<one line>"}]}. '
	"Gates never change the score. Use no tools."
)


@frappe.whitelist(methods=["POST"])
def request(calls, rubric):
	"""Queue calls for scoring against a rubric skill, as one bulk job. Returns {job, queued, skipped}."""
	automation.require(SWITCH, _("Call evaluation"))
	calls = list(dict.fromkeys(frappe.parse_json(calls) if isinstance(calls, str) else calls or []))
	if not calls or len(calls) > MAX_CALLS:
		frappe.throw(_("Pick between 1 and {0} calls.").format(MAX_CALLS))
	check_rubric(rubric)
	frappe.has_permission("Flow Agent", "read", ASSISTANT_AGENT_NAME, throw=True)
	# One query decides visibility for the whole batch, through the call's own permission rules.
	if len(frappe.get_list(CALL_DT, filters={"name": ["in", calls]}, pluck="name", limit=len(calls))) != len(calls):
		frappe.throw(_("You cannot evaluate some of these calls."), frappe.PermissionError)

	held = frappe.get_all(MEDIA_DT, filters={"name": ["in", calls]}, fields=["name", "recording_state", "text", "evaluation_state"])
	ready = [r.name for r in held if (r.text or r.recording_state == call_media.STORED) and r.evaluation_state not in BUSY]
	if not ready:
		frappe.throw(_("None of these calls has audio or a transcript to evaluate, or all are already being evaluated."))

	now = now_datetime()
	job = frappe.get_doc({
		"doctype": JOB_DT, "partner": frappe.session.user, "operation": OPERATION, "input_format": "inline",
		"status": "InProgress", "total": len(ready), "submitted_at": now, "started_at": now,
	}).insert(ignore_permissions=True)  # authz-ok: tier-b — gated by the switch and a read on every call above; the job is this user's receipt
	media = frappe.qb.DocType(MEDIA_DT)
	(frappe.qb.update(media)
		.set(media.evaluation_state, QUEUED).set(media.evaluation_rubric, rubric)
		.set(media.evaluation_requested_by, frappe.session.user).set(media.evaluation_job, job.name)
		.set(media.evaluation_run, None).set(media.evaluation_error, None).set(media.evaluation_result, None)
		.set(media.modified, now)
		.where(media.name.isin(ready))).run()
	kick()
	return {"job": job.name, "queued": ready, "skipped": len(calls) - len(ready)}


@frappe.whitelist()
def rubrics():
	"""The rubrics a user may pick: enabled, global, user-invocable Flow Skills an operator wrote (no app ships them)."""
	return frappe.get_list("Flow Skill", filters={"enabled": 1, "user_invocable": 1, "is_global": 1, "app": ["is", "not set"]},
	                       fields=["name", "title", "description"], order_by="title")


@frappe.whitelist()
def evaluations_for(calls):
	"""Each visible call's evaluation state and score, for a list's chips: two queries for a page."""
	calls = (frappe.parse_json(calls) if isinstance(calls, str) else calls or [])[:MAX_CALLS]
	visible = frappe.get_list(CALL_DT, filters={"name": ["in", calls]}, pluck="name", limit=len(calls)) if calls else []
	rows = frappe.get_all(MEDIA_DT, filters={"name": ["in", visible], "evaluation_state": ["is", "set"]},
	                      fields=["name", "evaluation_state", "evaluation_result"]) if visible else []
	out = {}
	for row in rows:
		result = frappe.parse_json(row.evaluation_result) or {}
		out[row.name] = {"state": row.evaluation_state, "score": result.get("score"), "max": result.get("max")}
	return out


def check_rubric(rubric):
	"""A rubric is an enabled, global, user-invocable Flow Skill the user can read."""
	frappe.has_permission("Flow Skill", "read", rubric, throw=True)
	if not frappe.db.get_value("Flow Skill", {"name": rubric, "enabled": 1, "user_invocable": 1, "is_global": 1}):
		frappe.throw(_("{0} is not a rubric: it must be enabled, global and user invocable.").format(rubric))


# The drain: the stored rows are the queue, and ONE drain works them and is the only writer of their job (the webhook spine's shape).
def kick():
	"""Book the one drain on the bulk lane once this transaction commits, so it reads what this caller wrote."""
	frappe.db.after_commit.add(_book)


def _book():
	token = book_drain(DRAIN_LOCK, LEASE_SECONDS)
	if not token:
		return  # the running drain settles this on its next pass, and books another when it ends with work left
	try:
		frappe.enqueue(drain, queue=ASYNC_BULK_QUEUE, token=token)
	except Exception:
		release_drain(DRAIN_LOCK, token)  # a lease is only worth holding for a drain that exists
		raise


def drain(token=None):
	"""Settle ended runs, then transcribe and send calls oldest first while Flow has room; what is left books the next drain."""
	read_committed()
	started = now_datetime()
	try:
		while True:
			settle()
			frappe.db.commit()
			if (now_datetime() - started).total_seconds() >= SLICE_SECONDS or _in_flight() >= IN_FLIGHT:
				break
			call = _next()
			if not call:
				break
			hold_drain(DRAIN_LOCK, LEASE_SECONDS, token)
			_work(call)
			frappe.db.commit()
	finally:
		release_drain(DRAIN_LOCK, token)
	if (_next() and _in_flight() < IN_FLIGHT) or _ended():
		kick()  # a spent slice, or a run that ended while this pass was closing


def _next():
	"""The oldest call waiting; a Transcribing row at a drain's start was orphaned by a dead worker, so it goes again."""
	return frappe.db.get_value(MEDIA_DT, {"evaluation_state": ["in", [QUEUED, TRANSCRIBING]]}, "name", order_by="modified asc")


def _in_flight():
	return frappe.db.count(MEDIA_DT, {"evaluation_state": EVALUATING})


def _evaluating():
	"""Calls with a Flow run out, each with its run's status and reply: at most IN_FLIGHT rows."""
	rows = frappe.get_all(MEDIA_DT, filters={"evaluation_state": EVALUATING}, fields=["name", "evaluation_run", "evaluation_job"])
	names = [r.evaluation_run for r in rows if r.evaluation_run]
	runs = {r.name: r for r in frappe.get_all("Flow Run", filters={"name": ["in", names]}, fields=["name", "status", "output", "error"])} if names else {}
	return [(row, runs.get(row.evaluation_run)) for row in rows]


def _ended():
	return any(not run or run.status != "Running" for _row, run in _evaluating())


def _work(call):
	"""One call: transcribe when it has no text yet, then start its Flow run as whoever asked."""
	row = frappe.db.get_value(MEDIA_DT, call, ["text", "evaluation_rubric", "evaluation_requested_by", "evaluation_job"], as_dict=True)
	frappe.set_user(row.evaluation_requested_by)  # Flow runs, and is billed, as the person who asked
	try:
		text = row.text
		if not text:
			_move(call, row.evaluation_job, TRANSCRIBING)
			frappe.db.commit()
			text = transcribe(call)
		run = frappe.get_doc("Flow Agent", ASSISTANT_AGENT_NAME).run(
			prompt(row.evaluation_rubric, text), reference_doctype=CALL_DT, reference_name=call,
			on_complete="tatva_connect.storage.call_ai.on_evaluated",
		)
		_move(call, row.evaluation_job, EVALUATING, evaluation_run=run.name)
	except Exception as exc:
		rollback()
		# Surfaced on the call's own row, which the app shows; a provider outage would otherwise write one log per call.
		_move(call, row.evaluation_job, FAILED, evaluation_error=(str(exc) or type(exc).__name__)[:1000])
		_tally(row.evaluation_job)
	finally:
		frappe.set_user("Administrator")


def prompt(rubric, text):
	"""The rubric skill by Flow's own `/skill:` command, the reply contract, then the transcript."""
	from frappe.flow.doctype.flow_skill.flow_skill import skill_command

	return f"/skill:{skill_command(rubric)} {REPLY_CONTRACT}\n\nTranscript:\n{text}"


def transcribe(call):
	"""The stored recording to text through the speech model, stored by call_media's one door; returns the text."""
	import litellm

	held = frappe.db.get_value(MEDIA_DT, call, ["recording_state", "recording_file"], as_dict=True)
	if not held or held.recording_state != call_media.STORED or not held.recording_file:
		frappe.throw(_("This call has no stored recording to transcribe."))
	audio = frappe.get_doc("File", held.recording_file)
	config = speech_model()
	reply = litellm.transcription(file=(audio.file_name, audio.get_bytes()), timeout=TRANSCRIBE_TIMEOUT, **config)
	text = (reply.text or "").strip()
	if not text:
		frappe.throw(_("The speech model heard no words in this recording."))
	segments = [{"start": s.get("start"), "end": s.get("end"), "text": s.get("text")} for s in (reply.get("segments") or [])]
	call_media.store_transcript(call, {"source": config["model"], "text": text, "segments": segments})
	return text


def speech_model():
	"""The litellm config of the last saved enabled Flow Model ticked Speech model, credentials resolved as Flow resolves them."""
	from frappe.flow.lib.model import litellm_route, resolve_provider_credentials

	name = frappe.db.get_value("Flow Model", {"enabled": 1, SPEECH_FIELD: 1}, "name", order_by="modified desc")
	if not name:
		frappe.throw(_("No speech model: tick Speech model on an enabled Flow Model."))
	doc = frappe.get_doc("Flow Model", name)
	creds = resolve_provider_credentials(doc.model_id, doc.provider)
	model, base = litellm_route(doc.model_id, doc.base_url or creds.get("base_url"))
	config = {**doc.model_params(), "model": model,
	          "api_key": doc.get_password("api_key", raise_exception=False) or creds.get("api_key") or ""}
	if base:
		config["api_base"] = base
	return config


# Flow's callback only wakes the drain; the drain reads the run's outcome from the Flow Run itself.
def on_evaluated(run):
	"""Flow's on_complete: book the drain that settles this run."""
	if run.reference_doctype == CALL_DT:
		kick()


def parse(output):
	"""The score object in the model's reply, or None; a code fence or stray prose around it is tolerated."""
	found = re.search(r"\{.*\}", output or "", re.DOTALL)
	try:
		result = frappe.parse_json(found.group(0)) if found else None
	except ValueError:
		return None  # the caller fails the call with the reason
	if not isinstance(result, dict) or not isinstance(result.get("dimensions"), list) or result.get("score") is None:
		return None
	return {**result, "max": 100, "gates": result.get("gates") if isinstance(result.get("gates"), list) else []}


def settle():
	"""Store the score of each ended run, or why there is none (failed, paused for an approval, or lost), then recount their jobs."""
	jobs = set()
	for row, run in _evaluating():
		if run and run.status == "Running":
			continue
		result = parse(run.output) if run and run.status == "Completed" else None
		if result:
			_move(row.name, row.evaluation_job, DONE, evaluation_result=frappe.as_json(result), evaluation_error=None)
		else:
			reason = (_("The reply was not the JSON score the rubric asks for.") if run and run.status == "Completed"
			          else (run and run.error) or _("Flow ended the run as {0}.").format(run.status if run else _("missing")))
			_move(row.name, row.evaluation_job, FAILED, evaluation_error=str(reason)[:1000])
		jobs.add(row.evaluation_job)
	for job in jobs:
		_tally(job)


def _move(call, job, state, **values):
	"""Write the call's state and tell the requester's open screens."""
	frappe.db.set_value(MEDIA_DT, call, {"evaluation_state": state, **values})
	_announce(job, call=call, state=state)


def _announce(job, **data):
	partner, processed, total = frappe.db.get_value(JOB_DT, job, ["partner", "processed", "total"]) or (None, 0, 0)
	if partner:
		frappe.publish_realtime(EVENT, {"job": job, "processed": processed, "total": total, **data}, user=partner, after_commit=True)


def _tally(job):
	"""The drain's own write: recount the job from its calls (index seeks), and close it with one bell notice once every call settled."""
	if not job:
		return
	done = frappe.db.count(MEDIA_DT, {"evaluation_job": job, "evaluation_state": DONE})
	failed = frappe.db.count(MEDIA_DT, {"evaluation_job": job, "evaluation_state": FAILED})
	frappe.db.set_value(JOB_DT, job, {"processed": done + failed, "succeeded": done, "failed": failed})
	partner, total, status = frappe.db.get_value(JOB_DT, job, ["partner", "total", "status"])
	if done + failed < total or status != "InProgress":
		return
	finish_job(job, "JobComplete", commit=False)
	_announce(job, finished=True)
	text = _("{0} of {1} calls evaluated").format(done, total) + (_(", {0} failed").format(failed) if failed else "")
	route = frappe.db.get_value("Studio App", CALL_LOGS_APP, "route")
	dispatch.notify(dispatch.EVALUATION_DONE, [partner], actor="Administrator", text=text,
	                source=(JOB_DT, job), target=(JOB_DT, job), link=f"/{route}" if route else None)
