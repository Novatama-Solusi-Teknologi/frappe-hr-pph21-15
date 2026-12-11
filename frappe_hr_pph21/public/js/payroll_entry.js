/* Koreksi Payroll Entry submitted: cancel + amend + salin Salary Slip dalam satu transaksi server.
   Hanya field Payroll Entry yang dapat diubah; nilai slip (termasuk komponen manual) disalin. */
(() => {
    const METHOD = "frappe_hr_pph21.payroll_correction.";
    const EVENT = "pph21_payroll_correction";
    const escape = value => frappe.utils.escape_html(String(value ?? "—"));
    const money = value => {
        const n = Number(value);
        return value === null || value === undefined || value === "" || !Number.isFinite(n)
            ? "—" : new Intl.NumberFormat("id-ID", {maximumFractionDigits: 2}).format(n);
    };
    const queries = {
        cost_center: company => ({filters: {company, is_group: 0}}),
        project: company => ({filters: {company}}),
        payroll_payable_account: company => ({filters: {company, is_group: 0, root_type: "Liability"}}),
        payment_account: company => ({filters: {company, is_group: 0, account_type: ["in", ["Bank", "Cash"]]}}),
        bank_account: company => ({filters: {company, is_company_account: 1}}),
    };
    const canCorrect = frm => frm.doc.docstatus === 1 && !frm.is_new()
        && Boolean(frm.perm && frm.perm[0] && frm.perm[0].cancel)
        && frappe.model.can_create("Payroll Entry");

    const css = `<style>
        .pph21-fix{font-size:13px;line-height:1.5}
        .pph21-fix .pph21-fix-note{padding:10px 12px;border-left:3px solid #14828a;background:var(--control-bg,#f4f7f9);border-radius:4px;margin-bottom:10px}
        .pph21-fix .pph21-fix-warn{border-left-color:#d9822b}
        .pph21-fix .pph21-fix-stop{border-left-color:#e24c4c}
        .pph21-fix ul{margin:6px 0 0 18px;padding:0}
        .pph21-fix .pph21-fix-scroll{overflow-x:auto}
        .pph21-fix table{width:100%;border-collapse:collapse;min-width:720px}
        .pph21-fix th,.pph21-fix td{padding:7px 9px;border-bottom:1px solid var(--border-color,#dce4e8);vertical-align:top}
        .pph21-fix th{background:var(--control-bg,#f4f7f9);font-weight:600;text-align:left}
        .pph21-fix .num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
        .pph21-fix .diff{color:#d9822b;font-weight:600}
    </style>`;

    function contextHtml(ctx) {
        const journals = (ctx.journals || []).map(j =>
            `<li>${escape(j.name)} — ${escape(j.voucher_type)} (${escape(money(j.total_debit))})</li>`).join("");
        let html = `${css}<div class="pph21-fix"><div class="pph21-fix-note">
            ${__("Payroll Entry ini akan di-<b>cancel</b>, lalu di-<b>amend</b> dengan nilai di bawah. Salary Slip baru disalin dari slip lama, termasuk komponen yang diinput manual; komponen struktur, Additional Salary, hari bayar, dan PPh21 dihitung ulang sesuai tanggal baru. Seluruh proses satu transaksi: bila ada error, tidak ada yang berubah.")}
            <ul><li>${__("Slip")}: <b>${ctx.slips}</b> (${ctx.submitted_slips} submitted, ${ctx.draft_slips} draft) ${__("dari")} ${ctx.employees} ${__("pegawai")}</li>
            <li>${__("Slip submitted lama tetap tersimpan sebagai Cancelled; slip baru menjadi Amended From-nya.")}</li></ul></div>`;
        if (journals) {
            html += `<div class="pph21-fix-note pph21-fix-warn">${__("Journal Entry berikut ikut dibatalkan. Bank Entry perlu dibuat ulang dari Payroll Entry baru setelah slip disubmit.")}<ul>${journals}</ul></div>`;
        }
        if (ctx.background) {
            html += `<div class="pph21-fix-note">${__("Jumlah slip besar: koreksi dijalankan di background. Anda akan menerima notifikasi setelah selesai.")}</div>`;
        }
        if (ctx.running) {
            html += `<div class="pph21-fix-note pph21-fix-stop">${__("Koreksi Payroll Entry ini sedang berjalan di background.")}</div>`;
        }
        if ((ctx.blocked || []).length) {
            const rows = ctx.blocked.slice(0, 20).map(b =>
                `<li>${escape(b.employee)} ${escape(b.employee_name || "")} (${escape(b.slip)}): ${escape(b.newer.join(", "))}</li>`).join("");
            html += `<div class="pph21-fix-note pph21-fix-stop">${__("Tidak dapat dikoreksi: slip PPh21 berikut sudah memiliki slip submitted pada masa yang lebih baru. Batalkan slip tersebut terlebih dahulu, dari yang terbaru.")}<ul>${rows}</ul></div>`;
        }
        return html + "</div>";
    }

    function summaryHtml(log) {
        if (!log || !Array.isArray(log.slips)) return "";
        const fields = Object.entries(log.changed_fields || {})
            .map(([k, v]) => `<li>${escape(k)}: ${escape(v[0] || "—")} → <b>${escape(v[1] || "—")}</b></li>`).join("");
        const adjusted = log.opening_adjustments || [];
        const opening = adjusted.length ? `<li>${__("Saldo awal profil PPh21 disesuaikan")}: ${adjusted.length} ${__("profil")} (${
            escape([...new Set(adjusted.map(a => `${a.old} → ${a.new}`))].join(", "))})</li>` : "";
        const rows = log.slips.map(row => {
            const o = row.old || {}, n = row.new || {};
            const period = v => v && v.tax_month ? `${v.tax_month}/${v.tax_year}` : "—";
            const changes = (row.component_changes || []).map(c =>
                `${escape(c.component)}: ${escape(money(c.old))} → ${escape(money(c.new))}`).join("<br>");
            const cell = (a, b) => `<td class="num${Number(a) !== Number(b) ? " diff" : ""}">${escape(money(b))}</td>`;
            return `<tr><td>${escape(row.employee)}<br><span class="text-muted">${escape(row.employee_name || "")}</span></td>
                <td>${escape(o.name || "—")}<br>${escape(n.name)}</td>
                <td>${escape(period(o))} → ${escape(period(n))}</td>
                <td class="num">${escape(money(o.net_pay))}</td>${cell(o.net_pay, n.net_pay)}
                <td class="num">${escape(money(o.tax_withholding))}</td>${cell(o.tax_withholding, n.tax_withholding)}
                <td>${changes || __("Sama")}</td></tr>`;
        }).join("");
        return `${css}<div class="pph21-fix"><div class="pph21-fix-note">
            ${__("Koreksi dari")} <b>${escape(log.old_payroll_entry)}</b> ${__("oleh")} ${escape(log.user)} (${escape(log.corrected_at)}).
            ${log.submit_slips ? __("Slip baru langsung disubmit.") : __("Slip baru dibuat sebagai draft.")}<ul>${fields}${opening}</ul></div>
            <div class="pph21-fix-scroll"><table><thead><tr><th>${__("Pegawai")}</th><th>${__("Slip lama / baru")}</th>
            <th>${__("Masa Pajak")}</th><th class="num">${__("Net Pay lama")}</th><th class="num">${__("Net Pay baru")}</th>
            <th class="num">${__("PPh21 lama")}</th><th class="num">${__("PPh21 baru")}</th><th>${__("Komponen non-pajak berbeda")}</th></tr></thead>
            <tbody>${rows}</tbody></table></div></div>`;
    }

    function readLog(raw) {
        try { return raw ? JSON.parse(raw) : null; } catch (_) { return null; }
    }

    function run(frm, dialog, ctx, values) {
        const payload = {};
        ctx.fields.forEach(f => { payload[f.fieldname] = values[f.fieldname] || null; });
        frappe.confirm(__("Cancel {0} dan buat Payroll Entry koreksi? Journal Entry terkait ikut dibatalkan.", [frm.doc.name]), () => {
            frappe.call({
                method: METHOD + "correct_payroll_entry",
                args: {payroll_entry: frm.doc.name, values: payload, reason: values.reason,
                       submit_slips: values.submit_slips ? 1 : 0, adjust_opening: values.adjust_opening ? 1 : 0},
                freeze: true, freeze_message: __("Mengoreksi Payroll Entry..."),
            }).then(r => {
                const result = r && r.message;
                if (!result) return;
                dialog.hide();
                if (result.queued) {
                    frappe.msgprint({title: __("Koreksi dijadwalkan"), indicator: "blue",
                        message: __("{0} slip diproses di background. Notifikasi dikirim setelah selesai.", [result.slips])});
                    frm.reload_doc();
                    return;
                }
                frappe.show_alert({message: __("Payroll Entry dikoreksi menjadi {0}", [result.payroll_entry]), indicator: "green"});
                frappe.set_route("Form", "Payroll Entry", result.payroll_entry);
            });
        });
    }

    function openDialog(frm) {
        frappe.call({method: METHOD + "get_correction_context", args: {payroll_entry: frm.doc.name}, freeze: true}).then(r => {
            const ctx = r && r.message;
            if (!ctx) return;
            const fields = [{fieldtype: "HTML", fieldname: "context"},
                            {fieldtype: "Section Break", label: __("Nilai Payroll Entry Baru")}];
            ctx.fields.forEach((f, i) => {
                const query = queries[f.fieldname];
                fields.push({fieldname: f.fieldname, label: __(f.label), fieldtype: f.fieldtype, options: f.options,
                             reqd: f.reqd, default: f.value, get_query: query ? () => query(ctx.company) : undefined});
                if (i === 2) fields.push({fieldtype: "Column Break"});
            });
            fields.push({fieldtype: "Section Break"},
                {fieldname: "reason", fieldtype: "Small Text", reqd: 1, label: __("Alasan Koreksi"),
                 description: __("Dicatat pada Payroll Entry lama dan baru untuk audit.")},
                {fieldname: "submit_slips", fieldtype: "Check", default: 0,
                 label: __("Submit Salary Slip baru dan buat Jurnal Accrual"),
                 description: __("Kosongkan untuk memeriksa slip draft (Kertas Kerja PPh21) lebih dulu, lalu gunakan tombol Submit Salary Slip standar.")},
                {fieldname: "adjust_opening", fieldtype: "Check", default: 0,
                 label: __("Sesuaikan Saldo Awal profil PPh21 ke bulan sebelum masa baru"),
                 description: __("Hanya untuk profil yang 'Saldo awal sampai bulan'-nya mencakup masa Posting Date baru. Nilai bulan dimundurkan (mis. 11 → 10); nominal saldo awal TIDAK diubah, jadi pastikan nominal hanya berisi s.d. bulan tersebut.")});
            const blocked = Boolean(ctx.running || (ctx.blocked || []).length);
            const dialog = new frappe.ui.Dialog({
                title: __("Koreksi Payroll Entry {0}", [frm.doc.name]), size: "extra-large", fields,
                primary_action_label: __("Koreksi"),
                primary_action: values => run(frm, dialog, ctx, values),
            });
            dialog.fields_dict.context.$wrapper.html(contextHtml(ctx));
            if (blocked) dialog.get_primary_btn().prop("disabled", true);
            dialog.show();
        });
    }

    function listen() {
        if (frappe.__pph21_correction_listener || !frappe.realtime) return;
        frappe.__pph21_correction_listener = true;
        frappe.realtime.on(EVENT, data => {
            if (!data) return;
            if (frappe.hide_msgprint) frappe.hide_msgprint(true);  // tutup pesan "dijadwalkan"
            if (data.status === "success") {
                frappe.msgprint({title: __("Koreksi Payroll Entry selesai"), indicator: "green",
                    message: __("{0} dikoreksi menjadi {1} ({2} slip).", [escape(data.old_payroll_entry),
                        `<a href="/app/payroll-entry/${encodeURIComponent(data.payroll_entry)}">${escape(data.payroll_entry)}</a>`, data.slips])});
                if (cur_frm && cur_frm.doctype === "Payroll Entry" && cur_frm.doc.name === data.old_payroll_entry) {
                    frappe.set_route("Form", "Payroll Entry", data.payroll_entry);
                }
            } else {
                frappe.msgprint({title: __("Koreksi Payroll Entry gagal"), indicator: "red",
                    message: __("{0}: seluruh perubahan dibatalkan, data lama tidak berubah.<br>{1}",
                        [escape(data.old_payroll_entry), escape(data.message)])});
            }
        });
    }

    frappe.ui.form.on("Payroll Entry", {
        onload() { listen(); },
        refresh(frm) {
            const field = frm.fields_dict && frm.fields_dict.pph21_correction_summary;
            if (field && field.$wrapper) field.$wrapper.html(summaryHtml(readLog(frm.doc.pph21_correction_log)));
            if (canCorrect(frm)) {
                frm.add_custom_button(__("Koreksi Payroll Entry"), () => openDialog(frm));
            }
        },
    });

    if (typeof module !== "undefined") module.exports = {contextHtml, summaryHtml, canCorrect, readLog};
})();
