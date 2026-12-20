// CRM Lead Provider form: the shared Webhook menu + URL banner (tatva_webhook_actions), and the grid's Lead Field picker scoped to the contract through the same endpoint the Facebook form uses.

frappe.ui.form.on('CRM Lead Provider', {
  refresh(frm) {
    tatva_lead_provider_scope_fields(frm);
    tatva_webhook_actions(frm, 'webhook_token', LEAD_PROVIDER_WEBHOOK_BANNER);
  },

  api_mapping(frm) {
    tatva_lead_provider_scope_fields(frm);
  },

  // re-fetch the banner the moment the token changes (generate / manual edit)
  webhook_token(frm) {
    tatva_render_webhook_urls(frm, LEAD_PROVIDER_WEBHOOK_BANNER);
  },
});

// The Lead Field link offers only the contract's fields; the server re-checks every row on save.
function tatva_lead_provider_scope_fields(frm) {
  if (!frm.doc.api_mapping) return;
  frappe.call({
    method: 'tatva_connect.lead_sync.api.list_mappable_fields',
    args: { api_mapping: frm.doc.api_mapping },
    callback(r) {
      const keys = ((r && r.message) || []).map((f) => f.value);
      frm.set_query('field', 'mappings', () => ({ filters: { name: ['in', keys] } }));
    },
  });
}

const LEAD_PROVIDER_WEBHOOK_BANNER = {
  single_label: 'Register this webhook on the lead provider',
  multi_label: 'Register these webhooks on the lead provider',
  register_hint:
    "Paste it into the provider's webhook settings. Without it no lead reaches the CRM.",
};
