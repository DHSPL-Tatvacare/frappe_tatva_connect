// Desk Client Script — Facebook Lead Form list: discover newly published forms, and badge each with its Meta status.

(() => {
	const settings = frappe.listview_settings["Facebook Lead Form"] || {};
	const upstream_onload = settings.onload;

	settings.add_fields = [...(settings.add_fields || []), "meta_status"];
	settings.get_indicator = (doc) => {
		if (!doc.meta_status) return [__("Not checked"), "gray", "meta_status,is,not set"];
		const color = { Active: "green", Draft: "orange" }[doc.meta_status] || "gray";
		return [__(doc.meta_status), color, `meta_status,=,${doc.meta_status}`];
	};

	settings.onload = function (listview) {
		// Extended, never replaced: assigning over the object drops whatever the doctype already ships.
		if (upstream_onload) {
			upstream_onload(listview);
		}
		if (!frappe.model.can_write("CRM Facebook App")) {
			return;
		}

		// Discovery runs on one app's token, so the app is picked first (prefilled when there is one).
		listview.page.add_inner_button(__("Refresh From Facebook"), () =>
			tatva_fb_app_dialog({
				title: __("Refresh From Facebook"),
				intro: tatva_fb_discovery_prompt(),
				primary_label: __("Refresh"),
				on_submit: (dialog, values) => {
					dialog.hide();
					tatva_fb_discover(values.facebook_app, () => listview.refresh());
				},
			})
		);
	};

	frappe.listview_settings["Facebook Lead Form"] = settings;
})();
