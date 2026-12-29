import { ref, computed, watch, nextTick, onUnmounted } from "vue"
import { call, toast } from "frappe-ui"

const PAGE_SIZE = 200
const PERSON_PAGE = 50
const NUMBER_DAYS = 7
const SEARCH = "tatva_connect.search.api.search"
const SEARCH_LEADS = 20 // leads one search reads calls for: the closest matches, as in Person
const SEARCH_HINT = { building: "Search is still being prepared", disabled: "Search is switched off" }
const SCORED_CAP = 5000 // scored calls one period can hold: two run at a time, so a day scores a few hundred
const FIELDS = ["name", "type", "status", "duration", "start_time", "end_time", "creation", "from", "to", "caller", "receiver",
	"reference_doctype", "reference_docname", "telephony_medium", "custom_disposition", "custom_hangup_reason"]
const PERIODS = [
	{ label: "Today", value: "0" },
	{ label: "Yesterday", value: "1" },
	{ label: "Last 7 days", value: "7" },
	{ label: "Last 30 days", value: "30" },
	{ label: "Last 90 days", value: "90" },
]
// Length buckets in seconds, upper bound exclusive; the period's creation index bounds the scan, so duration needs none.
const LENGTHS = [
	{ label: "Any length", value: "" },
	{ label: "Under 1 min", value: "0-60" },
	{ label: "1 – 2 min", value: "60-120" },
	{ label: "2 – 5 min", value: "120-300" },
	{ label: "5 – 15 min", value: "300-900" },
	{ label: "15 – 30 min", value: "900-1800" },
	{ label: "Over 30 min", value: "1800-" },
]
const EVALUATED = [
	{ label: "All evaluations", value: "" },
	{ label: "Evaluated", value: "yes" },
	{ label: "Not evaluated", value: "no" },
]
const DIRECTIONS = [
	{ label: "All directions", value: "" },
	{ label: "Outgoing", value: "Outgoing" },
	{ label: "Incoming", value: "Incoming" },
]
const STATUSES = [{ label: "All statuses", value: "" }, ...["Completed", "Initiated", "Busy", "Failed", "Queued", "Canceled", "Ringing", "No Answer", "In Progress"]
	.map((status) => ({ label: status, value: status }))]

export default function setup({ socket }) {
	const search = ref("")
	const agent = ref("")
	const direction = ref("")
	const status = ref("")
	const period = ref("0")
	const evaluated = ref("")
	const length = ref("")
	const loadingMore = ref(false)
	let pager = null
	let contacts = {}
	const rows = ref([])
	const hasMore = ref(false)
	const loading = ref(true)
	const selected = ref(null)
	const detail = ref(null)
	const users = ref([])
	let names = {}
	let segments = []
	let active = -1
	const find = ref("")
	const loaded = ref([])
	const fullText = ref("")
	const query = computed(() => find.value.trim().toLowerCase())
	const matches = computed(() => query.value ? loaded.value.filter((segment) => matchesQuery(segment, query.value)).length : 0)
	const transcriptView = computed(() => transcriptHtml(loaded.value, fullText.value, query.value))
	watch(transcriptView, async () => {
		await nextTick()
		paint(active, true)
	})

	const agentOptions = computed(() => [{ label: "All agents", value: "" },
		...users.value.map((user) => ({ label: user.full_name || user.name, value: user.name }))])
	// Left pane: the people behind the period's calls, newest first; a call with no lead groups by its number.
	const people = computed(() => {
		const byKey = new Map()
		for (const row of rows.value) {
			const key = row.has_lead ? row.reference_docname : `number:${row.number}`
			if (!byKey.has(key)) byKey.set(key, { key, contact: row.has_lead ? row.contact : row.number || "Unknown number",
				number: row.number, lead: row.has_lead ? row.reference_docname : "", count: 0, last: row.when, calls: [] })
			const person = byKey.get(key)
			person.count += 1
			person.calls.push(row)
			if (row.when > person.last) person.last = row.when
		}
		return [...byKey.values()].sort((a, b) => (a.last < b.last ? 1 : -1))
	})
	const person = ref(null)
	const personCalls = ref([])
	const personLoading = ref(false)
	let personPager = null
	let personLoadingMore = false
	const personHasMore = ref(false)
	const pane = computed(() => (selected.value ? "call" : person.value ? "calls" : "people"))

	// Centre pane: every call of a lead, through the indexed lead link; a number with no lead shows the period's calls.
	async function pickPerson(entry, more = false) {
		if (!more) {
			person.value = entry
			selected.value = null
		}
		if (!entry.lead) {
			personCalls.value = entry.calls
			personHasMore.value = false
			return
		}
		if (more && personLoadingMore) return
		if (!more) personPager = mergedPager([pageOf({ reference_doctype: "CRM Lead", reference_docname: entry.lead })], PERSON_PAGE)
		personLoading.value = !more
		personLoadingMore = more
		try {
			const page = await personPager()
			if (person.value?.key !== entry.key) return
			personHasMore.value = page.more
			const shaped = page.rows.map((row) => shape(row, { [entry.lead]: entry.contact }))
			personCalls.value = more ? [...personCalls.value, ...shaped] : shaped
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not load this person's calls")
		} finally {
			personLoading.value = false
			personLoadingMore = false
		}
	}

	function morePersonCalls() {
		pickPerson(person.value, true)
	}

	let timer
	watch(search, () => {
		clearTimeout(timer)
		timer = setTimeout(reload, 300)
	})
	watch([agent, direction, status, period, evaluated, length], reload)

	function reload() {
		load()
	}

	// A fresh load starts the pager over; "Load older" asks the same pager for the next page and appends it.
	let loads = 0 // the latest fresh load; an older one that answers late is dropped
	async function load(more = false) {
		if (more ? loadingMore.value || !pager : false) return
		const run = more ? loads : ++loads
		more ? (loadingMore.value = true) : (loading.value = true)
		try {
			if (!more) {
				const text = search.value.trim()
				const number = digitsOf(text)
				const found = text ? await call(SEARCH, { query: text, type: "CRM Lead", limit: SEARCH_LEADS }) : null
				if (run !== loads) return
				if (found && found.status === "too_short" && !number) return
				if (found && !["ready", "too_short"].includes(found.status)) toast.info(SEARCH_HINT[found.status])
				const leads = [...new Set((found?.results || []).map((hit) => hit.lead).filter(Boolean))]
				const filters = { creation: ["between", range(Number(period.value))] }
				if (direction.value) filters.type = direction.value
				if (status.value) filters.status = status.value
				if (length.value) {
					const [low, high] = length.value.split("-").map((part) => (part ? Number(part) : null))
					filters.duration = high === null ? [">=", low] : ["between", [low, high - 0.001]]
				}
				if (evaluated.value) filters.name = [evaluated.value === "yes" ? "in" : "not in", await scoredSince(filters.creation[1][0])]
				const or = agent.value ? [["caller", "=", agent.value], ["receiver", "=", agent.value]] : undefined
				// A search reads the found leads' calls on the (lead, date) index; a number also scans from/to, which no index
				// covers, for calls with no lead, so that scan stays inside the last 7 days.
				const recent = { ...filters, creation: ["between", range(Math.min(Number(period.value), NUMBER_DAYS))] }
				const feeds = !text ? [pageOf(filters, or)] : [
					...(leads.length ? [pageOf({ ...filters, reference_doctype: "CRM Lead", reference_docname: ["in", leads] }, or)] : []),
					...(number ? ["from", "to"].map((field) => pageOf({ ...recent, [field]: ["like", `%${number}%`] }, or)) : []),
				]
				pager = mergedPager(feeds, PAGE_SIZE)
				contacts = {}
			}
			const [page] = await Promise.all([pager(), loadUsers()])
			if (run !== loads) return
			const have = new Set(more ? rows.value.map((row) => row.name) : [])
			const fresh = page.rows.filter((row) => !have.has(row.name) && have.add(row.name)) // a call can match a number on both sides
			Object.assign(contacts, await leadNames(fresh))
			if (run !== loads) return
			const shaped = fresh.map((row) => shape(row, contacts))
			rows.value = more ? [...rows.value, ...shaped] : shaped
			hasMore.value = page.more
			if (more) return
			const still = person.value && people.value.find((entry) => entry.key === person.value.key)
			if (still) pickPerson(still)
			else if (window.innerWidth >= 768 && people.value.length) pickPerson(people.value[0])
			else person.value = null
		} catch (error) {
			if (run === loads) toast.error(error.messages?.[0] || error.message || "Could not load calls")
		} finally {
			if (run === loads) loading.value = false
			if (more) loadingMore.value = false
		}
	}

	// Calls scored since `since`, read only when the filter asks: an index seek on the state, bounded by the period (a call's media row is born after it).
	async function scoredSince(since) {
		const rows = await call("frappe.client.get_list", {
			doctype: "CRM Call Media", filters: { evaluation_state: "Done", creation: [">=", since] }, fields: ["name"], limit_page_length: SCORED_CAP,
		})
		return rows.length ? rows.map((row) => row.name) : [""]
	}

	// One page of calls, newest first, read with limit_start so a page never re-reads the rows before it.
	function pageOf(filters, or_filters) {
		return (start, limit) => call("frappe.client.get_list", {
			doctype: "CRM Call Log", filters, or_filters, fields: FIELDS, order_by: "creation desc", limit_start: start, limit_page_length: limit,
		}).then((rows) => rows.map((row) => ({ ...row, when: row.creation })))
	}

	async function loadUsers() {
		if (users.value.length) return
		const [list] = await call("crm.api.session.get_users")
		users.value = list
		names = Object.fromEntries(list.map((user) => [user.name, user.full_name]))
	}

	async function leadNames(calls) {
		const leads = [...new Set(calls.filter((row) => row.reference_doctype === "CRM Lead").map((row) => row.reference_docname))]
		if (!leads.length) return {}
		const people = await call("frappe.client.get_list", {
			doctype: "CRM Lead", filters: { name: ["in", leads] }, fields: ["name", "lead_name"], limit_page_length: 0,
		})
		return Object.fromEntries(people.map((person) => [person.name, person.lead_name]))
	}

	function shape(row, contacts) {
		const outgoing = row.type === "Outgoing"
		const user = outgoing ? row.caller : row.receiver
		const number = (outgoing ? row.to : row.from) || ""
		return {
			...row,
			number,
			has_lead: Boolean(contacts[row.reference_docname]),
			contact: contacts[row.reference_docname] || `No lead · ${number || "unknown number"}`,
			agent: names[user] || user || "No agent",
			when: row.start_time || row.creation,
		}
	}

	async function open(row) {
		selected.value = row
		detail.value = null
		detailEvaluation.value = null
		try {
			const [log, media] = await Promise.all([
				call("crm.fcrm.doctype.crm_call_log.crm_call_log.get_call_log", { name: row.name }),
				call("tatva_connect.storage.call_media.media_for", { call: row.name }),
			])
			if (selected.value !== row) return
			const transcript = media.transcript || {}
			const audio = media.recording?.url || log.recording_url_path || ""
			detail.value = {
				audio,
				player: audio ? `<audio controls preload="metadata" style="width:100%" src="${audio}"></audio>` : "",
				recordingNote: recordingNote(media.recording, log),
				download: media.recording?.download_url || audio,
				summary: transcript.summary || "",
				lines: (transcript.segments || []).length,
				length: clock(transcript.segments?.at(-1)?.end ?? transcript.segments?.at(-1)?.start),
				transcript: Boolean(transcript.segments?.length || transcript.text),
				note: log.note?.content || "",
			}
			detailEvaluation.value = media.evaluation
			segments = transcript.segments || []
			active = -1
			find.value = ""
			fullText.value = transcript.text || ""
			loaded.value = segments
			await nextTick()
			follow()
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not open this call")
		}
	}

	function seek(seconds) {
		const player = document.querySelector("audio")
		if (!player || Number.isNaN(seconds)) return
		player.currentTime = seconds
		player.play()
	}

	function follow() {
		const player = document.querySelector("audio")
		if (player) player.ontimeupdate = () => highlight(player)
	}

	function highlight(player) {
		let index = -1
		while (index + 1 < segments.length && segments[index + 1].start <= player.currentTime) index++
		if (index === active) return
		paint(active, false)
		paint(index, true)
		active = index
		const line = lineAt(index)
		if (line && !player.paused) line.scrollIntoView({ block: "center", behavior: "smooth" })
	}

	function paint(index, on) {
		const line = lineAt(index)
		if (!line) return
		line.style.backgroundColor = on ? "var(--surface-blue-1)" : ""
		line.firstElementChild.style.color = on ? "var(--ink-blue-6)" : ""
	}

	listen(document, "click", (event) => {
		const line = event.target.closest?.("[data-seek]")
		if (line) seek(Number(line.dataset.seek))
	})

	function clearFilters() {
		search.value = ""
		agent.value = ""
		direction.value = ""
		status.value = ""
		evaluated.value = ""
		length.value = ""
	}

	function formatDate(value) {
		return value ? new Date(value.replace(" ", "T")).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : ""
	}

	function formatDuration(seconds) {
		if (!seconds) return "0:00"
		const s = Math.round(seconds)
		const h = Math.floor(s / 3600)
		const m = Math.floor((s % 3600) / 60)
		const rest = String(s % 60).padStart(2, "0")
		return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`
	}

	// The open call's facts as tiles; a fact with no value stays out. Icons are named in the page JSON, where Studio bundles them.
	const callFacts = computed(() => {
		const row = selected.value
		if (!row) return []
		return [
			{ key: "agent", label: "Agent", value: row.agent },
			{ key: "direction", label: "Direction", value: row.type },
			{ key: "status", label: "Status", value: row.status, tone: statusTheme(row.status) },
			{ key: "duration", label: "Duration", value: formatDuration(row.duration) },
			{ key: "source", label: "Source", value: row.telephony_medium || "Not recorded" },
			{ key: "disposition", label: "Disposition", value: row.custom_disposition },
			{ key: "hangup", label: "Hang-up", value: row.custom_hangup_reason },
		].filter((fact) => fact.value)
	})

	// Evaluation: storage.call_ai queues and scores; each call's progress arrives on frappe's realtime `bulk_job_progress`.
	const rubric = ref("")
	const rubrics = ref([])
	const evaluations = ref({})
	const detailEvaluation = ref(null)
	const picking = ref(false)
	const chosen = ref([])
	const evaluation = computed(() => {
		if (!selected.value) return null
		const chip = evaluations.value[selected.value.name]
		const full = detailEvaluation.value
		if (!chip && !full) return null
		return { ...(full || {}), ...(chip ? { state: chip.state } : {}) }
	})
	const evaluationBusy = computed(() => BUSY.includes(evaluation.value?.state))
	const evaluationResult = computed(() => (evaluationBusy.value ? null : resultView(evaluation.value)))
	const evaluationStep = computed(() => STEPS[evaluation.value?.state] || "")
	const evaluationMeta = computed(() => {
		const item = rubrics.value.find((option) => option.value === evaluation.value?.rubric)
		return item ? item.label : evaluation.value?.rubric || ""
	})
	const paneTab = ref("transcript")
	const paneTabs = computed(() => [
		{ label: "Transcript", value: "transcript", count: null },
		{ label: "Evaluation", value: "evaluation", count: selected.value ? evaluationChip(selected.value)?.label ?? null : null },
	])
	const allChosen = computed(() => personCalls.value.length > 0 && chosen.value.length === personCalls.value.length)

	function pick(row) {
		if (!picking.value) return open(row)
		chosen.value = chosen.value.includes(row.name) ? chosen.value.filter((name) => name !== row.name) : [...chosen.value, row.name]
	}
	function toggleAll() {
		chosen.value = allChosen.value ? [] : personCalls.value.map((row) => row.name)
	}
	// Page events call these by name: a Studio script sees each ref itself, not its value.
	const startPicking = () => { picking.value = true; loadRubrics() }
	const showPane = (value) => { paneTab.value = value; if (value === "evaluation") loadRubrics() }
	const evaluateSelected = () => evaluate([selected.value.name])
	const evaluateChosen = () => evaluate(chosen.value)
	const openLeadInCrm = () => window.open(`/crm/leads/${person.value.lead}`, "_blank")
	const download = () => window.open(detail.value.download, "_blank")

	function stopPicking() {
		picking.value = false
		chosen.value = []
	}
	function evaluationChip(row) {
		const item = evaluations.value[row.name]
		if (!item) return null
		if (item.state === "Done" && item.max) return { label: String(item.score), theme: scoreTheme(item.score / item.max) }
		return { label: item.state, theme: item.state === "Failed" ? "red" : "gray" }
	}

	// Rubrics load once, when someone first reaches for one.
	let rubricsAsked = false
	async function loadRubrics() {
		if (rubricsAsked) return
		rubricsAsked = true
		try {
			const list = await call("tatva_connect.storage.call_ai.rubrics")
			rubrics.value = list.map((item) => ({ label: item.title || item.name, value: item.name }))
			rubric.value ||= rubrics.value[0]?.value || ""
		} catch (error) {
			rubricsAsked = false
			toast.error(error.messages?.[0] || error.message || "Could not load rubrics")
		}
	}

	// Chips for the calls on screen: one request for the calls not asked about yet.
	async function loadChips(names) {
		const fresh = names.filter((name) => !(name in evaluations.value))
		if (!fresh.length) return
		try {
			const found = await call("tatva_connect.storage.call_ai.evaluations_for", { calls: fresh })
			evaluations.value = { ...evaluations.value, ...Object.fromEntries(fresh.map((name) => [name, found[name] || null])) }
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not load evaluations")
		}
	}
	watch(personCalls, (list) => loadChips(list.map((row) => row.name)))

	async function evaluate(names) {
		if (!rubric.value) return toast.error("No rubric yet: ask an admin to add one as a Flow Skill.")
		try {
			const reply = await call("tatva_connect.storage.call_ai.request", { calls: names, rubric: rubric.value })
			for (const name of reply.queued) evaluations.value[name] = { state: "Queued" }
			if (selected.value && reply.queued.includes(selected.value.name)) detailEvaluation.value = { rubric: rubric.value, state: "Queued" }
			stopPicking()
			const skipped = reply.skipped ? ` · ${reply.skipped} without audio skipped` : ""
			toast.success((reply.queued.length === 1 ? "Call queued for evaluation" : `${reply.queued.length} calls queued for evaluation`) + skipped)
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not queue the evaluation")
		}
	}

	// A settled call fetches its score once; the open call refetches its full result.
	async function onProgress(data) {
		if (!data.call || !(data.call in evaluations.value)) return
		evaluations.value[data.call] = { ...(evaluations.value[data.call] || {}), state: data.state }
		if (!["Done", "Failed"].includes(data.state)) return
		try {
			const [found, media] = await Promise.all([
				call("tatva_connect.storage.call_ai.evaluations_for", { calls: [data.call] }),
				selected.value?.name === data.call ? call("tatva_connect.storage.call_media.media_for", { call: data.call }) : null,
			])
			evaluations.value[data.call] = found[data.call] || evaluations.value[data.call]
			if (media && selected.value?.name === data.call) {
				detailEvaluation.value = media.evaluation
				if (media.transcript && !fullText.value) {
					fullText.value = media.transcript.text || ""
					segments = media.transcript.segments || []
					loaded.value = segments
				}
			}
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not load the evaluation")
		}
	}
	if (socket) {
		socket.on(PROGRESS_EVENT, onProgress)
		onUnmounted(() => socket.off(PROGRESS_EVENT, onProgress))
	}

	load()

	const { theme, toggleTheme } = useTheme()
	const { apps: appMenu, open: appMenuOpen, openApp } = useAppMenu()

	return {
		theme, toggleTheme, appMenu, appMenuOpen, openApp, search, agent, direction, status, period, evaluated, evaluatedOptions: EVALUATED, length, lengthOptions: LENGTHS, rows, hasMore, loading, selected, detail,
		numberCapped: computed(() => Boolean(digitsOf(search.value)) && Number(period.value) > NUMBER_DAYS), people, person, personCalls, personLoading, personHasMore, pane, pickPerson, morePersonCalls,
		find, matches, transcriptView, agentOptions, periods: PERIODS, directions: DIRECTIONS, statuses: STATUSES,
		loadingMore, load, loadMore: () => load(true), open, seek, clearFilters,
		formatDate, formatDuration, statusTheme,
		callFacts, rubric, rubrics, evaluation, evaluationBusy, evaluationResult, evaluationStep, evaluationMeta, evaluationChip, evaluate,
		picking, chosen, allChosen, pick, toggleAll, stopPicking, paneTab, paneTabs, crmGlyph: CRM_GLYPH,
		startPicking, showPane, evaluateSelected, evaluateChosen, openLeadInCrm, download,
	}
}

const SPEAKERS = { agent: "var(--outline-blue-4)", user: "var(--outline-gray-3)" }

function lineAt(index) {
	return index < 0 ? null : document.querySelector(`[data-line="${index}"]`)
}

function matchesQuery(segment, query) {
	return String(segment.text || "").toLowerCase().includes(query)
}

function marked(text, query) {
	const safe = escape(text)
	if (!query) return safe
	const pattern = new RegExp(escape(query).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")
	return safe.replace(pattern, (hit) => `<mark style="background:var(--surface-amber-2);color:inherit;border-radius:3px;padding:0 1px">${hit}</mark>`)
}

function transcriptHtml(segments, text, query) {
	if (!segments.length) return text ? `<p style="font-size:14px;line-height:22px;color:var(--ink-gray-8)">${marked(text, query)}</p>` : ""
	const shown = segments.map((segment, index) => ({ segment, index })).filter(({ segment }) => !query || matchesQuery(segment, query))
	if (!shown.length) return `<p style="font-size:14px;color:var(--ink-gray-5);padding:8px 0">No line mentions “${escape(query)}”.</p>`
	let speaker = null
	return shown.map(({ segment, index }, position) => {
		const gap = position && (query || segment.role !== speaker) ? (query ? 6 : 10) : 0
		speaker = segment.role
		const seekable = segment.start != null
		return `<div data-line="${index}" ${seekable ? `data-seek="${segment.start}"` : ""} style="display:grid;grid-template-columns:40px minmax(0,1fr);`
			+ `column-gap:8px;margin:${gap}px -8px 0;padding:2px 8px;border-radius:6px;${seekable ? "cursor:pointer;" : ""}transition:background-color .2s">`
			+ `<span style="font-size:12px;line-height:22px;color:var(--ink-gray-4);font-variant-numeric:tabular-nums">${clock(segment.start)}</span>`
			+ `<span style="font-size:14px;line-height:22px;color:var(--ink-gray-8);padding-left:10px;`
			+ `border-left:2px solid ${SPEAKERS[segment.role] || "var(--outline-gray-2)"}">${marked(segment.text, query)}</span></div>`
	}).join("")
}

function escape(value) {
	return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c])
}

function recordingNote(recording, log) {
	if (recording?.state === "Awaiting") return "The recording is still being fetched from the provider."
	if (String(log.recording_url || "").startsWith("http")) return "This recording is held by the old provider and is not stored here."
	return "No recording on this call."
}

function digitsOf(value) {
	const digits = String(value || "").replace(/\D/g, "")
	return digits.length >= 4 && /^[\d\s+()-]+$/.test(String(value).trim()) ? digits.slice(-10) : ""
}

// One newest-first list from sources that each page newest-first: every source holds a page in hand (or is spent) before
// a page is taken, so no source can run dry mid-page and let an older row from another jump ahead of it.
function mergedPager(feeds, size) {
	const state = feeds.map((fetch) => ({ fetch, buffer: [], start: 0, done: false }))
	return async function next() {
		await Promise.all(state.map(async (feed) => {
			if (feed.done || feed.buffer.length >= size) return
			const rows = await feed.fetch(feed.start, size)
			feed.start += rows.length
			feed.buffer.push(...rows)
			feed.done = rows.length < size
		}))
		const rows = []
		while (rows.length < size) {
			const live = state.filter((feed) => feed.buffer.length)
			if (!live.length) break
			rows.push(live.reduce((a, b) => ((a.buffer[0].when || "") >= (b.buffer[0].when || "") ? a : b)).buffer.shift())
		}
		return { rows, more: state.some((feed) => feed.buffer.length || !feed.done) }
	}
}

function range(daysBack) {
	const day = (offset) => {
		const date = new Date(Date.now() - offset * 86400000)
		return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
	}
	return daysBack === 1 ? [day(1), day(1)] : [day(daysBack), day(0)]
}

function clock(seconds) {
	if (seconds == null) return ""
	const s = Math.floor(seconds)
	const h = Math.floor(s / 3600)
	const m = Math.floor((s % 3600) / 60)
	const rest = String(s % 60).padStart(2, "0")
	return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`
}

const THEME_KEY = "theme" // the key CRM and Helpdesk keep the theme under, so one choice holds across apps

// Apps outside Studio that the switcher offers; every app shows as a gray glyph, the CRM side-panel button look.
const CRM_GLYPH = `<svg width="16" height="16" viewBox="60 70 180 180" fill="currentColor" aria-hidden="true"><path d="M64.2141 90.301V111.862H214.339V140.214L160.187 193.146V208.993L139.705 208.885V193.146L85.6605 140.214H64.2141V149.269L118.259 202.202V230.23L181.634 230.769V202.202L235.786 149.269V90.301H64.2141Z"/></svg>` // CRM's own glyph, from crm/public/images/logo.svg
const OTHER_APPS = [
	{ name: "desk", title: "Desk", url: "/desk", icon: "lucide-house" },
	{ name: "crm", title: "CRM", url: "/crm", glyph: CRM_GLYPH },
	{ name: "helpdesk", title: "Helpdesk", url: "/helpdesk", icon: "lucide-ticket" },
]
// The Studio apps this repo ships; listed here because a CRM user has no read on Studio App.
const STUDIO_APPS = [{ name: "call-logs", title: "Call Logs", icon: "lucide-phone-call" }, { name: "person", title: "Person", icon: "lucide-user" }]

function useAppMenu() {
	const open = ref(false)
	const prefix = window.location.pathname.startsWith("/dev/") ? "/dev" : ""
	const here = window.location.pathname.replace(/^\/dev/, "")
	const apps = ref([...STUDIO_APPS.map((app) => ({ ...app, url: `${prefix}/${app.name}`, current: here.startsWith(`/${app.name}`) })), ...OTHER_APPS])
	listen(document, "pointerdown", (event) => {
		if (open.value && !event.target.closest?.('[data-component-id="app-menu"]')) open.value = false
	})
	function openApp(app) {
		open.value = false
		window.location.assign(app.url)
	}
	return { apps, open, openApp }
}

// One status-to-colour map, the same in every Studio app here.
const STATUS_THEME = {
	Completed: "green", Done: "green", Resolved: "green", Approved: "green", Closed: "gray",
	Open: "blue", Todo: "blue", New: "blue", "In Progress": "blue", Pending: "orange", Paused: "orange",
	"No Answer": "red", Busy: "orange", Backlog: "gray", Canceled: "gray", Initiated: "gray", Queued: "gray", Ringing: "gray",
	Failed: "red", Rejected: "red", High: "red", Urgent: "red", Medium: "gray", Low: "gray",
}

const BUSY = ["Queued", "Transcribing", "Evaluating"]
const STEPS = { Queued: "Queued · waiting for its turn", Transcribing: "Transcribing the recording…", Evaluating: "Scoring against the rubric…" }
const PROGRESS_EVENT = "bulk_job_progress" // the realtime event every bulk job sends

// The evals platform's bands: 80+ strong, 65+ good, 50+ needs work, below that poor.
function band(score) {
	return score >= 80 ? ["Strong", "green"] : score >= 65 ? ["Good", "blue"] : score >= 50 ? ["Needs work", "orange"] : ["Poor", "red"]
}

function scoreTheme(share) {
	return band(share * 100)[1]
}

const BAR = { green: "var(--ink-green-3)", blue: "var(--ink-blue-3)", orange: "var(--ink-amber-3)", red: "var(--ink-red-4)" }

// The open call's result as plain rows for the page's Badge and Repeater blocks; failed gates first.
function resultView(item) {
	if (!item || !["Done", "Failed"].includes(item.state)) return null
	if (item.state === "Failed") return { failed: true, error: item.error || "The evaluation failed." }
	const result = item.result
	if (!result) return null
	const [word, tone] = band(result.score)
	return {
		failed: false, score: result.score, word, tone, summary: result.summary || "",
		gates: [...(result.gates || [])].sort((a, b) => Number(a.passed) - Number(b.passed))
			.map((gate, index) => ({ key: index, label: `${gate.passed ? "✓" : "✕"} ${gate.name}`, theme: gate.passed ? "gray" : "red" })),
		dimensions: (result.dimensions || []).map((row, index) => {
			const share = row.max ? Math.min(1, row.score / row.max) : 0
			return { key: index, name: row.name, points: `${row.score} / ${row.max}`, evidence: row.evidence || "",
				width: `${Math.round(share * 100)}%`, color: BAR[scoreTheme(share)] }
		}),
	}
}

function statusTheme(value) {
	return STATUS_THEME[value] || "gray"
}

function useTheme() {
	const saved = localStorage.getItem(THEME_KEY)
	const theme = ref(saved || "light")
	const apply = () => document.documentElement.setAttribute("data-theme", theme.value)
	apply()
	listen(window, "storage", (event) => {
		if (event.key !== THEME_KEY || !event.newValue) return
		theme.value = event.newValue
		apply()
	})
	function toggleTheme() {
		theme.value = theme.value === "dark" ? "light" : "dark"
		localStorage.setItem(THEME_KEY, theme.value)
		apply()
	}
	return { theme, toggleTheme }
}

// A page-level listener that leaves with the page (Studio runs setup() inside a component, so onUnmounted fires).
function listen(target, event, handler, options) {
	target.addEventListener(event, handler, options)
	onUnmounted(() => target.removeEventListener(event, handler, options))
}
