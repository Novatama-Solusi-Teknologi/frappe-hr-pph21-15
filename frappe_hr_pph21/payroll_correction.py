"""Koreksi Payroll Entry yang sudah submitted tanpa input ulang Salary Slip.

Contoh kasus: Posting Date Payroll Entry salah sehingga masa pajak PPh21 salah. Cara
standar (cancel lalu amend) membuat HRMS membatalkan *dan menghapus* seluruh slip,
sehingga komponen yang diisi manual pada slip harus diketik ulang.

Alur koreksi berjalan dalam SATU transaksi database. Gagal di langkah mana pun berarti
tidak ada yang berubah: Payroll Entry, slip, dan jurnal lama tetap seperti semula.

1. Seluruh Salary Slip Payroll Entry lama dibaca ke memori, termasuk baris komponen manual.
2. Payroll Entry lama dibatalkan dengan logika HRMS (jurnal accrual dan Bank Entry yang
   mereferensikannya ikut dibatalkan). Slip submitted hanya di-cancel, tidak dihapus,
   agar tetap menjadi jejak audit dan Amended From slip baru.
3. Payroll Entry di-amend dengan field yang dikoreksi lalu disubmit. Pembuatan slip
   standar HRMS dilewati; slip dibuat oleh modul ini dalam transaksi yang sama.
4. Setiap slip baru adalah salinan slip lama dengan tanggal/Payroll Entry baru. Validasi
   HRMS dan PPh21 menghitung ulang komponen struktur, Additional Salary, hari bayar, dan
   PPh21 sesuai tanggal baru. Baris manual (komponen di luar struktur atau komponen
   struktur tanpa formula yang diisi manual) tersalin apa adanya.
5. Opsional: slip baru disubmit dan jurnal accrual dibuat. Bank Entry dibuat ulang manual.

Hanya field pada Payroll Entry yang dapat diubah. Ringkasan sebelum/sesudah per pegawai
disimpan pada Payroll Entry baru (Log Koreksi) untuk audit.
"""

import json

import frappe
from frappe.utils import cint, flt, getdate, now_datetime, strip_html
from frappe.utils.html_utils import escape_html

from frappe_hr_pph21 import __version__
from frappe_hr_pph21.setup import component_role, is_tax_component

EDITABLE_FIELDS = ("posting_date", "start_date", "end_date", "payroll_payable_account",
                   "cost_center", "project", "payment_account", "bank_account")
DATE_FIELDS = ("posting_date", "start_date", "end_date")
# Sama dengan batas HRMS: di atas ini pembuatan/submit slip dijalankan di background.
ASYNC_THRESHOLD = 30
REALTIME_EVENT = "pph21_payroll_correction"
JOB_METHOD = "frappe_hr_pph21.payroll_correction.run_correction"


def job_id(payroll_entry):
    return f"pph21-payroll-correction::{payroll_entry}"


def correction_running(payroll_entry):
    try:
        from frappe.utils.background_jobs import is_job_enqueued
    except ImportError:
        return False
    try:
        return bool(is_job_enqueued(job_id(payroll_entry)))
    except Exception:
        return False  # Redis tidak tersedia; deduplicate enqueue tetap menjaga duplikasi.


def editable_fields(meta=None):
    meta = meta or frappe.get_meta("Payroll Entry")
    return [name for name in EDITABLE_FIELDS if meta.has_field(name)]


def _normal(fieldname, value):
    if fieldname in DATE_FIELDS:
        return getdate(value) if value else None
    value = str(value).strip() if value not in (None, "") else ""
    return value or None


def changed_values(entry, values, fields):
    """Nilai baru yang berbeda dari Payroll Entry lama. Field lain ditolak."""
    if isinstance(values, str):
        values = json.loads(values or "{}")
    if not isinstance(values, dict):
        frappe.throw("Format nilai koreksi tidak valid.")
    unknown = sorted(set(values) - set(fields))
    if unknown:
        frappe.throw("Field berikut tidak dapat diubah melalui Koreksi Payroll Entry: " + ", ".join(unknown))
    changed = {}
    for name in fields:
        if name not in values:
            continue
        value = _normal(name, values[name])
        if name in DATE_FIELDS and not value:
            frappe.throw(f"{name}: tanggal wajib diisi.")
        if value != _normal(name, entry.get(name)):
            changed[name] = value
    if not changed:
        frappe.throw("Tidak ada perubahan pada field Payroll Entry. Koreksi dibatalkan.")
    start = changed.get("start_date") or getdate(entry.start_date)
    end = changed.get("end_date") or getdate(entry.end_date)
    if end < start:
        frappe.throw("End Date tidak boleh sebelum Start Date.")
    return changed


def load_entry(name, for_update=False):
    entry = frappe.get_doc("Payroll Entry", name, for_update=for_update)
    if entry.docstatus != 1:
        frappe.throw("Hanya Payroll Entry yang sudah submitted yang dapat dikoreksi.")
    if entry.get("status") == "Queued":
        frappe.throw("Payroll Entry sedang diproses di background (status Queued). Tunggu sampai selesai.")
    if cint(entry.get("salary_slip_based_on_timesheet")):
        frappe.throw("Koreksi Payroll Entry belum mendukung Salary Slip Based on Timesheet.")
    return entry


def check_permissions(entry, submit_slips):
    checks = [("Payroll Entry", "cancel", entry), ("Payroll Entry", "create", None),
              ("Payroll Entry", "submit", None), ("Salary Slip", "cancel", None),
              ("Salary Slip", "create", None)]
    if submit_slips:
        checks.append(("Salary Slip", "submit", None))
    missing = [f"{doctype} ({ptype})" for doctype, ptype, doc in checks
               if not frappe.has_permission(doctype, ptype, doc=doc)]
    if missing:
        frappe.throw("Koreksi memerlukan izin: " + ", ".join(missing), frappe.PermissionError)


def linked_slips(payroll_entry):
    # Urutan pembuatan dipertahankan agar urutan slip dalam masa PPh21 tetap sama.
    return frappe.get_all("Salary Slip", filters={"payroll_entry": payroll_entry, "docstatus": ["<", 2]},
                          fields=["name", "employee", "employee_name", "docstatus", "company",
                                  "pph21_tax_profile", "pph21_tax_year", "pph21_tax_month",
                                  "pph21_tax_sequence"],
                          order_by="creation asc, name asc")


def linked_journals(payroll_entry):
    names = frappe.get_all("Journal Entry Account", filters={
        "reference_type": "Payroll Entry", "reference_name": payroll_entry, "docstatus": 1,
    }, pluck="parent", distinct=True)
    if not names:
        return []
    return frappe.get_all("Journal Entry", filters={"name": ["in", list(names)]},
                          fields=["name", "voucher_type", "posting_date", "total_debit"], order_by="name asc")


def blocking_slips(payroll_entry, slips):
    """Slip PPh21 yang lebih baru di luar Payroll Entry ini menghalangi pembatalan."""
    blocked = []
    for slip in slips:
        if slip.docstatus != 1 or not slip.get("pph21_tax_profile"):
            continue
        newer = frappe.db.sql(
            "SELECT name FROM `tabSalary Slip` WHERE employee=%s AND company=%s AND docstatus=1 "
            "AND name!=%s AND IFNULL(payroll_entry, '')!=%s AND pph21_tax_year=%s AND (pph21_tax_month>%s "
            "OR (pph21_tax_month=%s AND IFNULL(pph21_tax_sequence, 1)>%s)) ORDER BY name",
            (slip.employee, slip.company, slip.name, payroll_entry, slip.pph21_tax_year,
             slip.pph21_tax_month, slip.pph21_tax_month, cint(slip.get("pph21_tax_sequence")) or 1),
            pluck=True)
        if newer:
            blocked.append(dict(employee=slip.employee, employee_name=slip.get("employee_name"),
                                slip=slip.name, newer=list(newer)))
    return blocked


def throw_if_blocked(blocked):
    if not blocked:
        return
    lines = [f"{row['employee']} ({row['slip']}): {', '.join(row['newer'])}" for row in blocked[:20]]
    more = f"<br>... dan {len(blocked) - 20} pegawai lain." if len(blocked) > 20 else ""
    frappe.throw("Slip PPh21 berikut sudah memiliki slip submitted pada masa yang lebih baru (atau urutan "
                 "berikutnya dalam masa yang sama). Batalkan slip tersebut terlebih dahulu, dari yang terbaru:"
                 "<br>" + "<br>".join(lines) + more, title="Koreksi tidak dapat dilakukan")


def generated_components(slip, cache=None):
    """Baris otomatis PPh21; dihitung ulang, tidak disalin dan tidak dibandingkan."""
    cache = {} if cache is None else cache
    names = set()
    raw = slip.get("pph21_tax_snapshot")
    if raw:
        try:
            data = json.loads(raw)
            names |= {v for v in (data.get("generated_components") or {}).values() if v}
            names |= {r.get("offset_component") for r in data.get("noncash_accounting") or []
                      if r.get("offset_component")}
        except (ValueError, TypeError, AttributeError):
            pass
    for table in ("earnings", "deductions"):
        for row in slip.get(table) or []:
            name = row.salary_component
            if name not in cache:
                cache[name] = bool(component_role(name) or is_tax_component(name))
            if cache[name]:
                names.add(name)
    return names


def corrected_slip(old, entry, cache=None, was_submitted=None):
    """Salinan slip lama untuk Payroll Entry baru; HRMS/PPh21 menghitung ulang saat insert."""
    generated = generated_components(old, cache)
    if was_submitted is None:
        was_submitted = old.docstatus == 1
    slip = frappe.copy_doc(old, ignore_no_copy=False)
    slip.docstatus = 0
    slip.amended_from = old.name if was_submitted else None  # Draft lama dihapus HRMS.
    slip.payroll_entry = entry.name
    for field in ("company", "posting_date", "start_date", "end_date", "payroll_frequency",
                  "currency", "exchange_rate"):
        slip.set(field, entry.get(field))
    slip.journal_entry = None
    slip.status = None
    for table in ("earnings", "deductions"):
        # Additional Salary diambil ulang sesuai periode baru. Baris manual dan struktur
        # dipertahankan: komponen tanpa formula yang diisi manual tidak ditimpa HRMS.
        slip.set(table, [row for row in slip.get(table)
                         if not row.get("additional_salary") and row.salary_component not in generated])
    return slip


def fresh_slip(entry, employee):
    """Pegawai tanpa slip lama dibuat dengan argumen yang sama seperti HRMS create_salary_slips."""
    return frappe.get_doc(dict(
        doctype="Salary Slip", employee=employee, payroll_entry=entry.name,
        salary_slip_based_on_timesheet=entry.salary_slip_based_on_timesheet,
        payroll_frequency=entry.payroll_frequency, start_date=entry.start_date, end_date=entry.end_date,
        company=entry.company, posting_date=entry.posting_date,
        deduct_tax_for_unclaimed_employee_benefits=entry.get("deduct_tax_for_unclaimed_employee_benefits"),
        deduct_tax_for_unsubmitted_tax_exemption_proof=entry.get("deduct_tax_for_unsubmitted_tax_exemption_proof"),
        exchange_rate=entry.exchange_rate, currency=entry.currency,
    ))


def slip_summary(slip, generated):
    components = {}
    for table in ("earnings", "deductions"):
        for row in slip.get(table) or []:
            if row.salary_component in generated:
                continue
            key = f"{table}:{row.salary_component}"
            components[key] = flt(components.get(key, 0) + flt(row.amount), 2)
    return dict(name=slip.name, docstatus=cint(slip.docstatus), posting_date=str(slip.posting_date),
                start_date=str(slip.start_date), end_date=str(slip.end_date),
                gross_pay=flt(slip.gross_pay, 2), total_deduction=flt(slip.total_deduction, 2),
                net_pay=flt(slip.net_pay, 2), tax_year=cint(slip.get("pph21_tax_year")) or None,
                tax_month=cint(slip.get("pph21_tax_month")) or None,
                tax_allowance=flt(slip.get("pph21_tax_allowance"), 2),
                tax_withholding=flt(slip.get("pph21_tax_withholding"), 2),
                tax_refund=flt(slip.get("pph21_tax_refund"), 2), components=components)


def component_changes(before, after):
    old, new = (before or {}).get("components", {}), after.get("components", {})
    changes = []
    for key in sorted(set(old) | set(new)):
        if abs(flt(old.get(key)) - flt(new.get(key))) >= 0.005:
            table, component = key.split(":", 1)
            changes.append(dict(table=table, component=component, old=flt(old.get(key)), new=flt(new.get(key))))
    return changes


def build_log(old, new, changed, reason, submit_slips, pairs):
    rows = []
    for before, slip, after in pairs:
        brief = {k: v for k, v in after.items() if k != "components"}
        rows.append(dict(employee=slip.employee, employee_name=slip.get("employee_name"),
                         old=({k: v for k, v in before.items() if k != "components"} if before else None),
                         new=brief, component_changes=component_changes(before, after)))
    return dict(app_version=__version__, corrected_at=str(now_datetime()), user=frappe.session.user,
                old_payroll_entry=old.name, new_payroll_entry=new.name, reason=reason,
                submit_slips=bool(submit_slips),
                changed_fields={k: [str(old.get(k) or ""), str(v or "")] for k, v in changed.items()},
                slips=rows)


def apply_correction(payroll_entry, values, reason, submit_slips=0):
    """Cancel, amend, dan salin slip dalam transaksi pemanggil. Tidak melakukan commit."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        frappe.throw("Isi alasan koreksi (minimal 5 karakter).")
    submit_slips = cint(submit_slips)
    old = load_entry(payroll_entry, for_update=True)
    check_permissions(old, submit_slips)
    changed = changed_values(old, values, editable_fields())
    rows = linked_slips(old.name)
    throw_if_blocked(blocking_slips(old.name, rows))

    cache = {}
    originals = [frappe.get_doc("Salary Slip", row.name) for row in rows]
    before = {slip.name: slip_summary(slip, generated_components(slip, cache)) for slip in originals}
    submitted_before = {slip.name for slip in originals if slip.docstatus == 1}

    # HRMS: cancel slip dan jurnal. Override PPh21 menjaga slip submitted tetap ada (Cancelled).
    old.flags.pph21_correction = True
    old._cancel()  # Bukan cancel(): HRMS mengantrikan cancel >50 slip di luar transaksi ini.

    new = frappe.copy_doc(old, ignore_no_copy=False)
    new.docstatus = 0
    new.amended_from = old.name
    new.update(changed)
    new.pph21_correction_reason = reason
    new.pph21_correction_log = None
    new.flags.pph21_correction = True  # create_salary_slips dilewati; slip dibuat di bawah.
    new.insert()
    new.submit()

    created, covered = [], set()
    for original in originals:
        slip = corrected_slip(original, new, cache, was_submitted=original.name in submitted_before)
        slip.insert()
        created.append((before[original.name], slip))
        covered.add(original.employee)
    for employee in [row.employee for row in new.employees if row.employee not in covered]:
        slip = fresh_slip(new, employee)
        slip.insert()
        created.append((None, slip))
        covered.add(employee)

    if submit_slips and created:
        frappe.flags.via_payroll_entry = True  # Tidak mengirim ulang email slip.
        try:
            submitted = []
            for _before, slip in created:
                if flt(slip.net_pay) < 0:
                    frappe.throw(f"Net Pay slip {slip.name} ({slip.employee}) negatif; koreksi dibatalkan.")
                slip.submit()
                submitted.append(slip)
            new.make_accrual_jv_entry(submitted)
        finally:
            frappe.flags.via_payroll_entry = False

    pairs = [(b, slip, slip_summary(slip, generated_components(slip, cache))) for b, slip in created]
    log = build_log(old, new, changed, reason, submit_slips, pairs)
    new.db_set({"salary_slips_created": 1 if created else 0,
                "salary_slips_submitted": 1 if submit_slips and created else 0,
                "status": "Submitted", "error_message": "",
                "pph21_correction_log": json.dumps(log, ensure_ascii=False, indent=1, default=str)})
    differences = sum(1 for row in log["slips"] if row["component_changes"])
    fields = escape_html(", ".join(f"{k}: {v[0] or '-'} → {v[1] or '-'}" for k, v in log["changed_fields"].items()))
    old.add_comment("Info", f"Dikoreksi menjadi {new.name}. {fields}. Alasan: {escape_html(reason)}")
    new.add_comment("Info", f"Koreksi dari {old.name}: {len(created)} slip disalin"
                    + (" dan disubmit" if submit_slips else " sebagai draft") + f". {fields}.")
    return dict(old_payroll_entry=old.name, payroll_entry=new.name, slips=len(created),
                submitted=bool(submit_slips and created), component_differences=differences,
                changed_fields=log["changed_fields"])


@frappe.whitelist()
def get_correction_context(payroll_entry):
    entry = frappe.get_doc("Payroll Entry", payroll_entry)
    entry.check_permission("read")
    meta = frappe.get_meta("Payroll Entry")
    fields = []
    for name in editable_fields(meta):
        df = meta.get_field(name)
        fields.append(dict(fieldname=name, label=df.label, fieldtype=df.fieldtype, options=df.options,
                           reqd=1 if name in DATE_FIELDS else cint(df.reqd), value=entry.get(name)))
    slips = linked_slips(entry.name) if entry.docstatus == 1 else []
    return dict(payroll_entry=entry.name, company=entry.company, docstatus=entry.docstatus,
                status=entry.get("status"), off_cycle=cint(entry.get("pph21_off_cycle")),
                timesheet=cint(entry.get("salary_slip_based_on_timesheet")), fields=fields,
                employees=len(entry.get("employees") or []),
                slips=len(slips), submitted_slips=sum(1 for s in slips if s.docstatus == 1),
                draft_slips=sum(1 for s in slips if s.docstatus == 0),
                journals=linked_journals(entry.name) if entry.docstatus == 1 else [],
                blocked=blocking_slips(entry.name, slips), running=correction_running(entry.name),
                background=max(len(slips), len(entry.get("employees") or [])) > ASYNC_THRESHOLD)


@frappe.whitelist(methods=["POST"])
def correct_payroll_entry(payroll_entry, values, reason, submit_slips=0):
    if correction_running(payroll_entry):
        frappe.throw("Koreksi Payroll Entry ini sedang berjalan di background.")
    entry = load_entry(payroll_entry)
    check_permissions(entry, cint(submit_slips))
    changed = changed_values(entry, values, editable_fields())
    slips = linked_slips(entry.name)
    throw_if_blocked(blocking_slips(entry.name, slips))
    if len((reason or "").strip()) < 5:
        frappe.throw("Isi alasan koreksi (minimal 5 karakter).")
    workload = max(len(slips), len(entry.get("employees") or []))
    if workload > ASYNC_THRESHOLD:
        payload = {k: str(v) if v is not None else None for k, v in changed.items()}
        frappe.enqueue(JOB_METHOD, queue="long", timeout=3600, job_id=job_id(entry.name), deduplicate=True,
                       enqueue_after_commit=True, payroll_entry=entry.name, values=payload,
                       reason=reason, submit_slips=cint(submit_slips))
        entry.add_comment("Info", f"Koreksi Payroll Entry dijadwalkan di background oleh {frappe.session.user}.")
        return dict(queued=True, payroll_entry=entry.name, slips=workload)
    return apply_correction(payroll_entry, values, reason, submit_slips)


def _notify(user, subject, document_name):
    try:
        frappe.get_doc(dict(doctype="Notification Log", subject=subject, for_user=user, type="Alert",
                            document_type="Payroll Entry", document_name=document_name)).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(title="PPh21: notifikasi koreksi Payroll Entry gagal")


def run_correction(payroll_entry, values, reason, submit_slips=0):
    """Background job: commit hanya bila seluruh koreksi berhasil."""
    user = frappe.session.user
    try:
        result = apply_correction(payroll_entry, values, reason, submit_slips)
    except Exception as exc:
        frappe.db.rollback()
        message = strip_html(str(exc)) or exc.__class__.__name__
        frappe.log_error(title=f"Koreksi Payroll Entry {payroll_entry} gagal")
        try:
            frappe.get_doc("Payroll Entry", payroll_entry).add_comment(
                "Info", "Koreksi gagal dan dibatalkan seluruhnya; data lama tidak berubah. " + escape_html(message))
        except Exception:
            pass
        _notify(user, f"Koreksi Payroll Entry {payroll_entry} gagal: {message[:120]}", payroll_entry)
        frappe.db.commit()  # nosemgrep: hanya komentar/notifikasi setelah rollback.
        frappe.publish_realtime(REALTIME_EVENT, dict(status="failed", old_payroll_entry=payroll_entry,
                                                     message=message), user=user)
        return None
    _notify(user, f"Payroll Entry {payroll_entry} dikoreksi menjadi {result['payroll_entry']}", result["payroll_entry"])
    frappe.db.commit()  # nosemgrep: satu commit untuk seluruh koreksi.
    frappe.publish_realtime(REALTIME_EVENT, dict(result, status="success"), user=user)
    return result
