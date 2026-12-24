// The rule's own fields say "records" and "person"; this form says what the picked Document Type calls them, and leaves any other type neutral.
const TATVA_RULE_WORDS = {
	"CRM Lead": { record: "lead", person: "rep" },
	"HD Ticket": { record: "ticket", person: "agent" },
};

// Always worded from the doctype's own text, so changing the Document Type back and forth never compounds.
const tatva_rule_wording = (doctype, words, paint) => {
	frappe.get_meta(doctype).fields.forEach((df) => {
		["label", "description"].forEach((property) => {
			const text = df[property];
			if (!text || !/\b(records?|person)\b/.test(text)) return;
			paint(df.fieldname, property, words ? text.replace(/\brecord(s?)\b/g, `${words.record}$1`).replace(/\bperson\b/g, words.person) : text);
		});
	});
};

const tatva_name_rule_records = (frm) => {
	const words = TATVA_RULE_WORDS[frm.doc.document_type];
	tatva_rule_wording(frm.doctype, words, (fieldname, property, text) => frm.set_df_property(fieldname, property, text));
	frm.meta.fields.filter((df) => df.fieldtype === "Table").forEach((table) => {
		const grid = frm.fields_dict[table.fieldname] && frm.fields_dict[table.fieldname].grid;
		if (grid) tatva_rule_wording(table.options, words, (fieldname, property, text) => grid.update_docfield_property(fieldname, property, text));
	});
};

frappe.ui.form.on("Assignment Rule", {
	refresh: tatva_name_rule_records,
	document_type: tatva_name_rule_records,
	rule: tatva_name_rule_records,
});
