import { ref, computed, watch, nextTick, onUnmounted } from "vue"
import { call, toast } from "frappe-ui"

const LEAD = "CRM Lead"
const SEARCH = "tatva_connect.search.api.search"
// What an empty search means, by the index's own status; "ready" with no rows is a real no-match.
const SEARCH_HINT = { too_short: "Type a little more", building: "Search is still being prepared", disabled: "Search is switched off" }
const PROGRAM_FIELDS = ["name", "lead_name", "status", "lead_owner", "custom_vertical", "custom_group", "custom_current_program", "modified"]
const PAGE = 50
const TIMELINE_PAGE = 20
const LEAD_FIELDS = ["name", "lead_name", "mobile_no", "email", "status", "custom_stage", "lead_owner", "custom_patient_id",
	"custom_vertical", "custom_group", "custom_current_program", "creation", "image"]
// One row per source: how it links to the lead, what it lists, and how a row reads on the timeline.
const SOURCES = {
	calls: { label: "Calls", doctype: "CRM Call Log", order: "start_time desc", link: (lead) => ({ reference_doctype: LEAD, reference_docname: lead }),
		fields: ["name", "type", "status", "duration", "start_time", "creation", "caller", "receiver", "from", "to", "telephony_medium"] },
	activities: { label: "Tasks", doctype: "CRM Task", link: (lead) => ({ reference_doctype: LEAD, reference_docname: lead }),
		fields: ["name", "title", "status", "custom_task_type", "assigned_to", "due_date", "custom_outcome", "creation"] },
	tickets: { label: "Tickets", doctype: "HD Ticket", link: (lead) => ({ custom_lead: lead }),
		fields: ["name", "subject", "status", "status_category", "priority", "agent_group", "opening_date", "creation"] },
	whatsapp: { label: "WhatsApp", doctype: "WhatsApp Message", link: (lead) => ({ reference_doctype: LEAD, reference_name: lead }),
		fields: ["name", "type", "message", "content_type", "status", "creation"] },
	notes: { label: "Notes", doctype: "FCRM Note", link: (lead) => ({ reference_doctype: LEAD, reference_docname: lead }),
		fields: ["name", "title", "content", "owner", "creation"] },
	files: { label: "Files", doctype: "File", link: (lead) => ({ attached_to_doctype: LEAD, attached_to_name: lead }),
		fields: ["name", "file_name", "file_url", "file_size", "creation"] },
}
// One look per kind of record, the same in every Studio app here: icon and tone.
const ENTITY = { calls: ["lucide-phone", "blue"], activities: ["lucide-list-checks", "violet"], tickets: ["lucide-ticket", "orange"],
	whatsapp: ["lucide-message-circle", "green"], notes: ["lucide-sticky-note", "amber"], files: ["lucide-paperclip", "gray"] }
const OPEN_TASK = ["not in", ["Done", "Canceled"]]
// Helpdesk tasks hang off a ticket, so a person's are those on the tickets linked to their lead.
const HD_TASK = { doctype: "HD Ticket Task", fields: ["name", "ticket", "task_type", "status", "assigned_to", "due_date", "notes", "creation"] }

export default function setup() {
	const query = ref("")
	const results = ref([])
	const searching = ref(false)
	const searchHint = ref("")
	const person = ref(null)
	const stats = ref(null)
	const tab = ref("timeline")
	const lists = ref({})
	const pagers = {}
	const more = ref({})
	const loadingMore = ref(false)
	const tabLoading = ref(false)
	const selectedCall = ref(null)
	const callDetail = ref(null)
	const activeSection = ref("")
	let ticketIds = null
	const detailFooter = ref("")
	let names = {}

	const denied = ref({}) // sources a read was refused on: found when first read, never asked up front
	const tabs = computed(() => [{ label: "Timeline", value: "timeline", count: null }, { label: "Details", value: "details", count: null },
		{ label: "Programs", value: "programs", count: badge("programs") },
		...Object.entries(SOURCES).filter(([key]) => !denied.value[key]).map(([key, source]) => ({ label: source.label, value: key, count: badge(key) }))])
	// A tab counts what it has loaded, once it is opened: "50+" while older rows remain; nothing is counted up front.
	const badge = (key) => (lists.value[key] ? `${lists.value[key].length}${more.value[key] ? "+" : ""}` : null)
	const rows = computed(() => lists.value[tab.value] || [])

	let timer
	watch(query, (value) => {
		clearTimeout(timer)
		timer = setTimeout(() => search(value), 250)
	})
	watch(tab, (value) => {
		selectedCall.value = null
		loadTab(value)
	})

	// Name words, mobile or lead ID through the site's one search index, under the user's own read scope.
	async function search(value) {
		const text = value.trim()
		if (!text) {
			results.value = []
			searchHint.value = ""
			return
		}
		searching.value = true
		try {
			const reply = await call(SEARCH, { query: text, type: LEAD, limit: 20 })
			if (value !== query.value) return // a newer search is on its way
			searchHint.value = SEARCH_HINT[reply.status] || ""
			results.value = reply.results.map((hit) => ({ name: hit.lead, lead_name: hit.lead_name, mobile_no: hit.phone || "", custom_current_program: hit.program }))
		} catch (error) {
			results.value = []
			toast.error(error.messages?.[0] || error.message || "Search failed")
		} finally {
			searching.value = false
		}
	}

	async function openPerson(name) {
		query.value = ""
		results.value = []
		lists.value = {}
		more.value = {}
		denied.value = {}
		ticketIds = null
		stats.value = null
		selectedCall.value = null
		try {
			const [lead] = await call("frappe.client.get_list", { doctype: LEAD, filters: { name }, fields: LEAD_FIELDS, limit_page_length: 1 })
			if (!lead) {
				toast.error("This person could not be opened")
				return
			}
			await loadUsers()
			person.value = { ...lead, owner_name: names[lead.lead_owner] || lead.lead_owner, custom_stage: taskKind(lead.custom_stage) }
			history.replaceState(null, "", `?lead=${encodeURIComponent(name)}`)
			tab.value === "timeline" ? loadTab("timeline") : (tab.value = "timeline")
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "This person could not be opened")
		}
	}

	// The lead's ticket ids, read once and only when Helpdesk tasks are asked for; no read on tickets means none.
	async function ticketsOf(lead) {
		ticketIds ??= readable(getList("tickets", lead, ["name"], 500), [], () => deny("tickets")).then((rows) => rows.map((row) => row.name))
		return ticketIds
	}

	const owner = (user) => names[user] || user || "Unassigned"
	// Each fetcher reads one page of one source, newest first, shaped for its tab; `when` is the order both use.
	const fetchers = {
		crmTasks: (start, limit) => readable(getList("activities", person.value.name, SOURCES.activities.fields, limit, start), [], () => deny("activities"))
			.then((rows) => rows.map((row) => ({ ...row, name: `crm:${row.name}`, where: "CRM", kind: taskKind(row.custom_task_type) || "Task",
				title: row.title || taskKind(row.custom_task_type) || "Task", owner_name: owner(row.assigned_to), when: row.creation }))),
		hdTasks: (start, limit) => ticketsOf(person.value.name).then((tickets) => (tickets.length
			? readable(call("frappe.client.get_list", { doctype: HD_TASK.doctype, filters: { ticket: ["in", tickets] }, fields: HD_TASK.fields,
				order_by: "creation desc", limit_start: start, limit_page_length: limit }))
			: []))
			.then((rows) => rows.map((row) => ({ ...row, name: `hd:${row.name}`, where: "Helpdesk", kind: taskKind(row.task_type) || "Task",
				title: plain(row.notes) || taskKind(row.task_type) || "Task", owner_name: owner(row.assigned_to), when: row.creation,
				custom_outcome: `Ticket #${row.ticket}` }))),
	}
	// The same mobile in other programs: an exact match on the mobile index, in both stored forms; none until the number is whole.
	fetchers.programs = (start, limit) => {
		const forms = mobileForms(person.value.mobile_no)
		if (!forms.length) return Promise.resolve([])
		return call("frappe.client.get_list", { doctype: LEAD, filters: { mobile_no: ["in", forms], name: ["!=", person.value.name] },
			fields: PROGRAM_FIELDS, order_by: "modified desc", limit_start: start, limit_page_length: limit })
			.then((rows) => rows.map((row) => ({ ...row, owner_name: owner(row.lead_owner), when: row.modified })))
	}
	for (const key of Object.keys(SOURCES).filter((key) => key !== "activities")) {
		fetchers[key] = (start, limit) => readable(getList(key, person.value.name, SOURCES[key].fields, limit, start), [], () => deny(key))
			.then((rows) => rows.map((row) => ({ when: row.creation, ...shape(key, row) })))
	}
	// Which fetchers feed a tab: Tasks merges both apps, the timeline merges every source this person has rows in.
	function feedsOf(key) {
		const tasks = [["activities", fetchers.crmTasks], ["activities", fetchers.hdTasks]]
		if (key === "activities") return tasks.map(([, fetch]) => fetch)
		if (key !== "timeline") return [fetchers[key]] // Programs is a lookup, never on the timeline
		return [...Object.keys(SOURCES).filter((source) => source !== "activities").map((source) => [source, fetchers[source]]), ...tasks]
			.map(([source, fetch]) => (start, limit) => fetch(start, limit).then((rows) => rows.map((row) => ({ ...timelineItem(source, row), when: row.when }))))
	}

	const statsLoading = ref(false)
	// Stats are extra queries, so they run only when asked for.
	async function showStats() {
		statsLoading.value = true
		try {
			await loadStats(person.value.name)
		} finally {
			statsLoading.value = false
		}
	}

	async function loadStats(lead) {
		const link = SOURCES.calls.link(lead)
		// One-row aggregates only, never the rows: a call over 24 hours is a recording fault, so it stays out of talk time.
		const tickets = await ticketsOf(lead)
		const [[all], [connected], crmOpen, hdOpen, openTickets] = await Promise.all([
			readable(aggregate("CRM Call Log", link, [{ COUNT: "*", as: "n" }, { MAX: "start_time", as: "last" }]), [{}]),
			readable(aggregate("CRM Call Log", { ...link, status: "Completed", duration: ["between", [1, 86400]] },
				[{ COUNT: "*", as: "n" }, { SUM: "duration", as: "talk" }]), [{}]),
			readable(count("CRM Task", { ...SOURCES.activities.link(lead), status: OPEN_TASK }), 0),
			tickets.length ? readable(count(HD_TASK.doctype, { ticket: ["in", tickets], status: "Todo" }), 0) : 0,
			readable(count("HD Ticket", { ...SOURCES.tickets.link(lead), status_category: ["!=", "Resolved"] }), "–"),
		])
		stats.value = {
			calls: `${connected.n || 0} / ${all.n || 0}`,
			talk: formatDuration(connected.talk || 0),
			openTasks: crmOpen + hdOpen,
			openTickets,
			lastCall: all.last ? formatDate(all.last, true) : "Never",
		}
	}


	async function loadTab(key) {
		if (!person.value || lists.value[key]) return
		tabLoading.value = true
		try {
			const lead = person.value.name
			if (key === "details") {
				const detail = await call("tatva_connect.lead.detail.lead_detail", { lead })
				lists.value = { ...lists.value, details: detail.sections.map(card) }
				detailFooter.value = systemLine(detail.sections)
				activeSection.value = detail.sections[0]?.key || ""
			} else {
				pagers[key] = mergedPager(feedsOf(key), key === "timeline" ? TIMELINE_PAGE : PAGE)
				const page = await pagers[key]()
				if (person.value?.name !== lead) return
				lists.value = { ...lists.value, [key]: page.rows }
				more.value = { ...more.value, [key]: page.more }
			}
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not load this tab")
		} finally {
			tabLoading.value = false
		}
	}

	async function loadOlder() {
		const key = tab.value
		const lead = person.value?.name
		if (!pagers[key] || loadingMore.value) return
		loadingMore.value = true
		try {
			const page = await pagers[key]()
			if (person.value?.name !== lead) return
			lists.value = { ...lists.value, [key]: [...lists.value[key], ...page.rows] }
			more.value = { ...more.value, [key]: page.more }
		} catch (error) {
			toast.error(error.messages?.[0] || error.message || "Could not load older rows")
		} finally {
			loadingMore.value = false
		}
	}

	async function loadUsers() {
		if (Object.keys(names).length) return
		const [users] = await call("crm.api.session.get_users")
		names = Object.fromEntries(users.map((user) => [user.name, user.full_name]))
	}

	function shape(key, row) {
		if (key === "calls") {
			const user = row.type === "Outgoing" ? row.caller : row.receiver
			return { ...row, agent: names[user] || user || "No agent", when: row.start_time || row.creation }
		}
		if (key === "whatsapp") return { ...row, text: plain(row.message) || `[${row.content_type || "message"}]` }
		if (key === "notes") return { ...row, text: plain(row.content), author: names[row.owner] || row.owner }
		if (key === "files") return { ...row, size: formatSize(row.file_size) }
		return row
	}

	function timelineItem(source, row) {
		const at = source === "calls" ? row.start_time || row.creation : row.creation
		const title = {
			calls: () => `${row.type} call · ${row.status}${row.duration ? " · " + formatDuration(row.duration) : ""}`,
			activities: () => `${row.kind}: ${row.title}`,
			tickets: () => `Ticket #${row.name}: ${row.subject}`,
			whatsapp: () => `WhatsApp ${row.type === "Incoming" ? "received" : "sent"}`,
			notes: () => `Note: ${row.title || "Untitled"}`,
			files: () => `File attached: ${row.file_name}`,
		}[source]()
		const detail = { whatsapp: plain(row.message), notes: plain(row.content), activities: `${row.where} · ${row.status}`, tickets: row.status }[source] || ""
		return { key: `${source}:${row.name}`, source, icon: ENTITY[source][0], tone: ENTITY[source][1], title, detail, at, row }
	}

	function openTimeline(item) {
		tab.value = item.source
		if (item.source === "calls") nextTick(() => openCall(shape("calls", item.row)))
	}

	async function openCall(row) {
		selectedCall.value = row
		callDetail.value = null
		let log, media
		try {
			[log, media] = await Promise.all([
				call("crm.fcrm.doctype.crm_call_log.crm_call_log.get_call_log", { name: row.name }),
				call("tatva_connect.storage.call_media.media_for", { call: row.name }),
			])
		} catch (error) {
			if (selectedCall.value === row) selectedCall.value = null
			toast.error(error.messages?.[0] || error.message || "Could not load this call")
			return
		}
		if (selectedCall.value !== row) return
		const audio = media.recording?.url || log.recording_url_path || ""
		const transcript = media.transcript || {}
		callDetail.value = {
			audio,
			player: audio ? `<audio controls preload="metadata" style="width:100%" src="${audio}"></audio>` : "",
			summary: transcript.summary || "",
			transcript: transcriptHtml(transcript.segments || [], transcript.text || ""),
		}
	}

	listen(document, "click", (event) => {
		const line = event.target.closest?.("[data-seek]")
		const player = document.querySelector("audio")
		if (!line || !player) return
		player.currentTime = Number(line.dataset.seek)
		player.play()
	})

	// The Details rail: a click scrolls to its section; scrolling marks the section under the rail's top as current.
	const sectionEls = () => [...document.querySelectorAll('[data-component-id="detail-section"]')]
	function goToSection(key) {
		const index = rows.value.findIndex((section) => section.name === key)
		sectionEls()[index]?.scrollIntoView({ behavior: "smooth", block: "start" })
		activeSection.value = key
		pinned = Date.now()
	}
	let pinned = 0
	listen(document, "scroll", () => {
		const rail = document.querySelector('[data-component-id="detail-rail"]')
		if (tab.value !== "details" || !rail || Date.now() - pinned < 800) return
		const line = rail.getBoundingClientRect().top + 8
		const els = sectionEls()
		let current = 0
		els.forEach((el, index) => { if (el.getBoundingClientRect().top <= line) current = index })
		const scroller = scrollParent(els[0])
		const bottom = scroller && scroller.scrollTop > 0 && scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 4
		activeSection.value = rows.value[bottom && els.length ? els.length - 1 : current]?.name || ""
	}, true)

	// The profile's actions: Call and WhatsApp open the lead's own CRM tabs, CRM the lead, Helpdesk its latest ticket.
	const actions = computed(() => [
		{ name: "call", title: "Call", icon: "lucide-phone", url: `/crm/leads/${person.value?.name}#calls` },
		{ name: "whatsapp", title: "WhatsApp", icon: "lucide-message-circle", url: `/crm/leads/${person.value?.name}#whatsapp` },
		{ name: "crm", title: "Open in CRM", glyph: CRM_GLYPH, url: `/crm/leads/${person.value?.name}` },
		...(denied.value.tickets ? [] : [{ name: "helpdesk", title: "Latest ticket in Helpdesk", icon: "lucide-ticket", ticket: true }]),
		{ name: "stats", title: stats.value ? "Hide stats" : "Show stats", icon: "lucide-chart-column", stats: true },
	])

	const deny = (key) => { denied.value = { ...denied.value, [key]: true } }

	async function runAction(action) {
		if (action.stats) return stats.value ? (stats.value = null) : showStats()
		if (!action.ticket) return window.open(action.url, "_blank")
		const [latest] = await readable(getList("tickets", person.value.name, ["name"], 1), [], () => deny("tickets"))
		if (latest) return window.open(`/helpdesk/tickets/${latest.name}`, "_blank")
		toast.info(denied.value.tickets ? "You cannot open Helpdesk tickets" : "No tickets for this person")
	}

	function openInCrm() {
		window.open(`/crm/leads/${person.value.name}`, "_blank")
	}

	function callPerson() {
		window.open(`/crm/leads/${person.value.name}#calls`, "_blank")
	}

	function openRow(key, row) {
		if (key === "programs") window.open(`?lead=${encodeURIComponent(row.name)}`, "_blank")
		else if (key === "tickets") window.open(`/helpdesk/tickets/${row.name}`, "_blank")
		else if (key === "files") window.open(row.file_url, "_blank")
		else if (key === "activities" && row.where === "Helpdesk") window.open(`/helpdesk/tickets/${row.ticket}`, "_blank")
		else if (key === "activities") window.open(`/crm/leads/${person.value.name}#tasks`, "_blank")
	}

	const { theme, toggleTheme } = useTheme()
	const { apps: appMenu, open: appMenuOpen, openApp } = useAppMenu()
	const initial = new URLSearchParams(location.search).get("lead")
	if (initial) openPerson(initial)

	return {
		searchHint, theme, toggleTheme, appMenu, appMenuOpen, openApp, actions, runAction, showStats, statsLoading, activeSection, detailFooter, goToSection, query, results, searching, person, stats, tab, tabs, rows, tabLoading, selectedCall, callDetail,
		loadOlder, more, loadingMore, openPerson, openTimeline, openCall, openInCrm, callPerson, openRow, formatDate, formatDuration, grainOf, initials, statusTheme,
	}
}

// One look per lead section (CRM Lead Section keys); an unknown key falls back to a neutral folder.
const SECTION_LOOK = { lead: ["lucide-user", "violet"], acq: ["lucide-megaphone", "amber"], plan: ["lucide-calendar-check", "blue"],
	products: ["lucide-package", "teal"], lab: ["lucide-flask-conical", "green"], screening: ["lucide-clipboard-list", "purple"],
	care: ["lucide-stethoscope", "orange"], drug: ["lucide-pill", "pink"], ship: ["lucide-truck", "cyan"], metrics: ["lucide-activity", "gray"] }
const BLANK = ["", "{}", "[]", "null"]
// The profile header already shows these; the system ones go to the footer line.
const IN_HEADER = ["first_name", "last_name", "lead_name", "mobile_no", "lead_owner", "custom_vertical", "custom_group",
	"custom_current_program", "status", "name"]
const SYSTEM = ["owner", "creation", "modified", "_assign"]
const CRM_GLYPH = `<svg width="16" height="16" viewBox="60 70 180 180" fill="currentColor" aria-hidden="true"><path d="M64.2141 90.301V111.862H214.339V140.214L160.187 193.146V208.993L139.705 208.885V193.146L85.6605 140.214H64.2141V149.269L118.259 202.202V230.23L181.634 230.769V202.202L235.786 149.269V90.301H64.2141Z"/></svg>` // CRM's own glyph, from crm/public/images/logo.svg

// The stored forms of one mobile number: E.164 (+91 and ten digits) and the bare ten digits; none until the number is whole.
function mobileForms(text) {
	const digits = text.replace(/\D/g, "")
	if (digits.length === 10) return [`+91${digits}`, digits]
	if (digits.length === 12 && digits.startsWith("91")) return [`+${digits}`, digits.slice(2)]
	if (digits.length > 10 && text.trim().startsWith("+")) return [`+${digits}`]
	return []
}

function scrollParent(el) {
	for (let node = el?.parentElement; node; node = node.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(node).overflowY) && node.scrollHeight > node.clientHeight) return node
	}
	return document.scrollingElement
}

function card(section) {
	const seen = new Set()
	const fields = section.fields
		.filter((field) => !field.empty && !IN_HEADER.includes(field.fieldname) && !SYSTEM.includes(field.fieldname)
			&& !BLANK.includes(String(field.display ?? field.value ?? "").trim()))
		.map((field) => {
			const value = shown(field)
			const check = field.fieldtype === "Check"
			const yes = check ? !!field.value : /^yes$/i.test(value) ? true : /^no$/i.test(value) ? false : null
			return { key: field.field_key, label: field.label, value: yes === null ? value : yes ? "Yes" : "No",
				yes: yes === null ? "" : yes ? "green" : "gray",
				wide: ["Long Text", "Small Text", "Text"].includes(field.fieldtype) && value.length > 48 }
		})
		.filter((field) => !seen.has(field.label + field.value) && seen.add(field.label + field.value))
	const [icon, tone] = SECTION_LOOK[section.key] || ["lucide-folder", "gray"]
	return {
		name: section.key, label: section.label, fields, filled: fields.length, icon, tone,
		note: section.multi_row && section.row_count > 1 ? `Latest of ${section.row_count}` : "",
	}
}

function systemLine(sections) {
	const lead = sections.find((section) => section.key === "lead")
	const get = (name) => lead?.fields.find((field) => field.fieldname === name && !field.empty)
	const parts = []
	if (get("creation")) parts.push(`Created ${formatDate(get("creation").value)}${get("owner") ? " by " + shown(get("owner")) : ""}`)
	if (get("modified")) parts.push(`Updated ${formatDate(get("modified").value)}`)
	if (get("_assign")) parts.push(`Assigned to ${shown(get("_assign"))}`)
	return parts.join(" · ")
}

function shown(field) {
	const value = field.display ?? field.value
	if (field.fieldtype === "Check") return value ? "Yes" : "No"
	if (field.fieldtype === "Date") return formatDate(value, true)
	if (field.fieldtype === "Datetime") return formatDate(value)
	const text = String(value ?? "")
	return text.includes("::") ? text.split("::").pop() : plain(text)
}

function getList(key, lead, fields, limit, start = 0) {
	const source = SOURCES[key]
	return call("frappe.client.get_list", { doctype: source.doctype, filters: source.link(lead), fields, order_by: source.order || "creation desc",
		limit_start: start, limit_page_length: limit })
}

// A source this user may not read lists nothing instead of failing the tab around it; other errors still surface.
// A read this user may not make answers `empty`, and tells `onDenied`; any other failure still throws.
function readable(request, empty = [], onDenied) {
	return request.catch((error) => {
		if (error.exc_type === "PermissionError" || error.status === 403) {
			onDenied?.()
			return empty
		}
		throw error
	})
}

function aggregate(doctype, filters, fields) {
	return call("frappe.client.get_list", { doctype, filters, fields, limit_page_length: 1 })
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

function count(doctype, filters) {
	return call("frappe.client.get_count", { doctype, filters })
}

function taskKind(taskType) {
	return taskType ? taskType.split("::").pop() : ""
}

function grainOf(lead) {
	return [lead.custom_vertical, lead.custom_group, lead.custom_current_program].filter(Boolean).join(" · ") || "No grain"
}

function initials(name) {
	return String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join("")
}

function plain(html) {
	const body = new DOMParser().parseFromString(String(html || ""), "text/html").body
	return (body.textContent || "").replace(/\s+/g, " ").trim()
}

// One status-to-colour map, the same in every Studio app here.
const STATUS_THEME = {
	Completed: "green", Done: "green", Resolved: "green", Approved: "green", Closed: "gray",
	Open: "blue", Todo: "blue", New: "blue", "In Progress": "blue", Pending: "orange", Paused: "orange",
	"No Answer": "red", Busy: "orange", Backlog: "gray", Canceled: "gray", Initiated: "gray", Queued: "gray", Ringing: "gray",
	Failed: "red", Rejected: "red", High: "red", Urgent: "red", Medium: "gray", Low: "gray",
}

function statusTheme(value) {
	return STATUS_THEME[value] || "gray"
}

function formatDate(value, dayOnly) {
	if (!value) return ""
	const date = new Date(String(value).replace(" ", "T"))
	return dayOnly
		? date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })
		: date.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
}

function formatDuration(seconds) {
	const s = Math.round(seconds || 0)
	const h = Math.floor(s / 3600)
	const m = Math.floor((s % 3600) / 60)
	const rest = String(s % 60).padStart(2, "0")
	return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`
}

function formatSize(bytes) {
	if (!bytes) return ""
	return bytes > 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

const SPEAKERS = { agent: "var(--outline-blue-4)", user: "var(--outline-gray-3)" }

function transcriptHtml(segments, text) {
	if (!segments.length) return text ? `<p style="font-size:14px;line-height:22px;color:var(--ink-gray-8)">${escape(text)}</p>` : ""
	let speaker = null
	return segments.map((segment, index) => {
		const gap = index && segment.role !== speaker ? 10 : 0
		speaker = segment.role
		const seekable = segment.start != null
		return `<div ${seekable ? `data-seek="${segment.start}"` : ""} style="display:grid;grid-template-columns:40px minmax(0,1fr);`
			+ `column-gap:8px;margin:${gap}px -8px 0;padding:2px 8px;border-radius:6px;${seekable ? "cursor:pointer;" : ""}">`
			+ `<span style="font-size:12px;line-height:22px;color:var(--ink-gray-4);font-variant-numeric:tabular-nums">${seekable ? formatDuration(segment.start) : ""}</span>`
			+ `<span style="font-size:14px;line-height:22px;color:var(--ink-gray-8);padding-left:10px;`
			+ `border-left:2px solid ${SPEAKERS[segment.role] || "var(--outline-gray-2)"}">${escape(segment.text)}</span></div>`
	}).join("")
}

function escape(value) {
	return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c])
}

const THEME_KEY = "theme" // the key CRM and Helpdesk keep the theme under, so one choice holds across apps

// Apps outside Studio that the switcher offers; every app shows as a gray glyph, the CRM side-panel button look.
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
