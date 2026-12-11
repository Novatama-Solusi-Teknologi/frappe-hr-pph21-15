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


def check_permissions(entry, submit_slips, adjust_opening=0):
    checks = [("Payroll Entry", "cancel", entry), ("Payroll Entry", "create", None),
              ("Payroll Entry", "submit", None), ("Salary Slip", "cancel", None),
              ("Salary Slip", "create", None)]
    if submit_slips:
        checks.append(("Salary Slip", "submit", None))
    if adjust_opening:
        checks.append(("PPh21 Employee Tax Profile", "write", None))
    missing = [f"{doctype} ({ptype})" for doctype, ptype, doc in checks
               if not frappe.has_permission(doctype, ptype, doc=doc)]
    if missing:
        frappe.throw("Koreksi memerlukan izin: " + ", ".join(missing), frappe.PermissionError)


def linked_slips(payroll_entry):
    # Urutan pembuatan dipertahankan agar urutan slip dalam masa PPh21 tetap sama.
    return frappe.get_all("Salary Slip", filters={"payroll_entry": payroll_entry, "docstatus": ["<", 2]},
                          fields=["name", "employee", "employee_name", "docstatus", "company", "salary_structure",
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


def check_tax_profiles(entry, changed, adjust_opening=0):
    """Posting Date baru harus punya profil PPh21 dan tidak masuk masa saldo awal.

    Diperiksa sebelum cancel/enqueue agar kesalahan data muncul langsung di dialog,
    bukan setelah job background membuat ulang seluruh slip lalu rollback.
    Dengan adjust_opening, profil yang saldo awalnya mencakup masa baru dikembalikan
    untuk disesuaikan setelah slip lama di-cancel (lihat adjust_opening_balances).
    """
    if "posting_date" not in changed:
        return []
    paid = getdate(changed["posting_date"])
    employees = [row.employee for row in entry.get("employees") or [] if row.employee]
    if not employees:
        return []
    enabled = frappe.get_all("Employee", filters={"name": ["in", employees], "pph21_enabled": 1}, pluck="name")
    if not enabled:
        return []
    profiles = {p.employee: p for p in frappe.get_all("PPh21 Employee Tax Profile", filters={
        "employee": ["in", enabled], "company": entry.company, "tax_year": paid.year,
    }, fields=["name", "employee", "opening_through_month"])}
    missing = [e for e in enabled if e not in profiles]
    covered = [p for p in profiles.values() if paid.month <= cint(p.opening_through_month)]
    problems = []
    if covered and adjust_opening:
        # Profil terkunci oleh slip submitted; hanya slip Payroll Entry ini yang ikut di-cancel.
        others = frappe.get_all("Salary Slip", filters={
            "pph21_tax_profile": ["in", [p.name for p in covered]], "docstatus": 1,
            "payroll_entry": ["!=", entry.name],
        }, fields=["name", "pph21_tax_profile"])
        if others:
            problems.append("Saldo awal tidak dapat disesuaikan karena profil masih dipakai slip submitted di luar "
                            "Payroll Entry ini: " + ", ".join(f"{r.pph21_tax_profile} ({r.name})" for r in others[:20]))
    elif covered:
        rows = [f"{p.employee} ({p.name}, saldo awal s.d. bulan {cint(p.opening_through_month)})" for p in covered[:20]]
        more = f"<br>... dan {len(covered) - 20} pegawai lain." if len(covered) > 20 else ""
        problems.append(f"Posting Date {paid} masuk masa pajak {paid.month}/{paid.year}, tetapi saldo awal profil "
                        f"PPh21 {len(covered)} pegawai sudah mencakup masa tersebut (tidak boleh dihitung dua kali):"
                        "<br>" + "<br>".join(rows) + more
                        + f"<br>Bila nominal saldo awal hanya berisi Januari s.d. bulan {paid.month - 1}, centang opsi "
                        "<b>Sesuaikan Saldo Awal profil PPh21</b> pada dialog koreksi.")
    if missing:
        more = f" ... dan {len(missing) - 20} lainnya" if len(missing) > 20 else ""
        problems.append(f"Belum ada PPh21 Employee Tax Profile tahun {paid.year} untuk: "
                        + ", ".join(missing[:20]) + more)
    if problems:
        frappe.throw("<br><br>".join(problems) + "<br><br>Tidak ada data yang diubah.",
                     title="Koreksi tidak dapat dilakukan")
    return covered


def adjust_opening_balances(profiles, paid, entry_name, reason):
    """Mundurkan 'Saldo awal sampai bulan' ke bulan sebelum masa baru. Nominal tidak diubah.

    Dijalankan setelah slip lama di-cancel (profil tidak lagi terkunci) dan sebelum slip
    baru dibuat, dalam transaksi yang sama.
    """
    changes = []
    target = paid.month - 1
    for row in profiles:
        doc = frappe.get_doc("PPh21 Employee Tax Profile", row.name, for_update=True)
        old_value = cint(doc.opening_through_month)
        new_value = target
        joined = frappe.db.get_value("Employee", doc.employee, "date_of_joining")
        amounts = [flt(doc.get(f)) for f in ("opening_gross", "opening_allowance", "opening_deductions", "opening_tax")]
        if joined and getdate(joined).year == paid.year and getdate(joined).month > target and not any(amounts):
            new_value = 0  # Masuk kerja setelah bulan target: tidak ada saldo awal.
        doc.opening_through_month = new_value
        try:
            doc.save()
        except Exception as exc:
            frappe.throw(f"Profil {doc.name} ({doc.employee}): saldo awal tidak dapat diubah ke bulan {new_value}. "
                         f"{strip_html(str(exc))} Tidak ada data yang diubah.")
        doc.add_comment("Info", f"Saldo awal sampai bulan {old_value} → {new_value} oleh Koreksi Payroll Entry "
                        f"{entry_name}. Nominal saldo awal tidak diubah. Alasan: {escape_html(reason)}")
        changes.append(dict(profile=doc.name, employee=doc.employee, old=old_value, new=new_value))
    return changes


def check_structure_assignments(entry, changed, slips):
    """Setiap slip baru memerlukan Salary Structure Assignment yang berlaku pada awal periode.

    Sama dengan HRMS SalarySlip.set_salary_structure_assignment: assignment submitted untuk
    struktur slip (salinan memakai struktur slip lama) dengan From Date <= tanggal mulai
    aktual (tanggal masuk bila pegawai masuk di dalam periode). Semua pegawai bermasalah
    dilaporkan sekaligus sebelum apa pun di-cancel.
    """
    start = getdate(changed.get("start_date") or entry.start_date)
    end = getdate(changed.get("end_date") or entry.end_date)
    structure = {row.employee: row.get("salary_structure") for row in slips}
    employees = list(dict.fromkeys([row.employee for row in slips]
                                   + [row.employee for row in entry.get("employees") or [] if row.employee]))
    if not employees:
        return
    people = {e.name: e for e in frappe.get_all("Employee", filters={"name": ["in", employees]},
                                                fields=["name", "employee_name", "date_of_joining"])}
    assignments = frappe.get_all("Salary Structure Assignment", filters={
        "employee": ["in", employees], "docstatus": 1, "from_date": ["<=", end],
    }, fields=["employee", "salary_structure", "from_date"])
    problems = []
    for employee in employees:
        person = people.get(employee) or frappe._dict(employee_name=employee)
        joined = getdate(person.date_of_joining) if person.get("date_of_joining") else None
        actual = joined if joined and start < joined <= end else start
        wanted = structure.get(employee)
        valid = [a for a in assignments if a.employee == employee and getdate(a.from_date) <= actual
                 and (not wanted or a.salary_structure == wanted)]
        if not valid:
            current = sorted({f"{a.salary_structure} (dari {a.from_date})" for a in assignments if a.employee == employee})
            note = f"; assignment yang ada: {', '.join(current)}" if current else "; tidak ada assignment submitted"
            problems.append(f"{escape_html(person.employee_name or employee)} ({employee}): perlu "
                            f"{escape_html(wanted or 'Salary Structure')} berlaku sejak {actual} atau sebelumnya{escape_html(note)}")
    if problems:
        more = f"<br>... dan {len(problems) - 30} pegawai lain." if len(problems) > 30 else ""
        frappe.throw(f"Salary Structure Assignment tidak sesuai untuk {len(problems)} pegawai:<br>"
                     + "<br>".join(problems[:30]) + more
                     + "<br><br>Perbaiki Salary Structure Assignment (struktur sama dengan slip lama, From Date "
                       "pada/sebelum awal periode), lalu ulangi koreksi. Tidak ada data yang diubah.",
                     title="Koreksi tidak dapat dilakukan")


def _clear_messages():
    try:
        frappe.local.message_log = []
    except Exception:
        pass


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


def apply_correction(payroll_entry, values, reason, submit_slips=0, adjust_opening=0):
    """Cancel, amend, dan salin slip dalam transaksi pemanggil. Tidak melakukan commit."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        frappe.throw("Isi alasan koreksi (minimal 5 karakter).")
    submit_slips, adjust_opening = cint(submit_slips), cint(adjust_opening)
    old = load_entry(payroll_entry, for_update=True)
    check_permissions(old, submit_slips, adjust_opening)
    changed = changed_values(old, values, editable_fields())
    rows = linked_slips(old.name)
    throw_if_blocked(blocking_slips(old.name, rows))
    to_adjust = check_tax_profiles(old, changed, adjust_opening)
    check_structure_assignments(old, changed, rows)

    cache = {}
    originals = [frappe.get_doc("Salary Slip", row.name) for row in rows]
    before = {slip.name: slip_summary(slip, generated_components(slip, cache)) for slip in originals}
    submitted_before = {slip.name for slip in originals if slip.docstatus == 1}

    # HRMS: cancel slip dan jurnal. Override PPh21 menjaga slip submitted tetap ada (Cancelled).
    old.flags.pph21_correction = True
    old._cancel()  # Bukan cancel(): HRMS mengantrikan cancel >50 slip di luar transaksi ini.
    opening = adjust_opening_balances(to_adjust, getdate(changed["posting_date"]), old.name, reason) \
        if to_adjust else []

    new = frappe.copy_doc(old, ignore_no_copy=False)
    new.docstatus = 0
    new.amended_from = old.name
    new.update(changed)
    new.pph21_correction_reason = reason
    new.pph21_correction_log = None
    new.flags.pph21_correction = True  # create_salary_slips dilewati; slip dibuat di bawah.
    new.insert()
    new.submit()

    created, covered, failed = [], set(), []

    def insert(slip, before_summary, employee):
        # Lanjutkan ke pegawai berikutnya agar semua masalah dilaporkan sekaligus;
        # transaksi tetap di-rollback seluruhnya bila ada satu yang gagal.
        try:
            slip.insert()
            created.append((before_summary, slip))
        except Exception as exc:
            failed.append(f"{escape_html(slip.get('employee_name') or employee)} ({employee}): "
                          + (strip_html(str(exc)) or exc.__class__.__name__))
            _clear_messages()
        covered.add(employee)

    for original in originals:
        insert(corrected_slip(original, new, cache, was_submitted=original.name in submitted_before),
               before[original.name], original.employee)
    for employee in [row.employee for row in new.employees if row.employee not in covered]:
        insert(fresh_slip(new, employee), None, employee)
    if failed:
        more = f"<br>... dan {len(failed) - 30} pegawai lain." if len(failed) > 30 else ""
        frappe.throw(f"Salary Slip {len(failed)} pegawai gagal dibuat:<br>" + "<br>".join(failed[:30]) + more
                     + "<br><br>Seluruh koreksi dibatalkan; data lama tidak berubah.",
                     title="Koreksi tidak dapat dilakukan")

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
    log["opening_adjustments"] = opening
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
                changed_fields=log["changed_fields"], opening_adjustments=len(opening))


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
def correct_payroll_entry(payroll_entry, values, reason, submit_slips=0, adjust_opening=0):
    if correction_running(payroll_entry):
        frappe.throw("Koreksi Payroll Entry ini sedang berjalan di background.")
    entry = load_entry(payroll_entry)
    check_permissions(entry, cint(submit_slips), cint(adjust_opening))
    changed = changed_values(entry, values, editable_fields())
    slips = linked_slips(entry.name)
    throw_if_blocked(blocking_slips(entry.name, slips))
    check_tax_profiles(entry, changed, cint(adjust_opening))
    check_structure_assignments(entry, changed, slips)
    if len((reason or "").strip()) < 5:
        frappe.throw("Isi alasan koreksi (minimal 5 karakter).")
    workload = max(len(slips), len(entry.get("employees") or []))
    if workload > ASYNC_THRESHOLD:
        payload = {k: str(v) if v is not None else None for k, v in changed.items()}
        frappe.enqueue(JOB_METHOD, queue="long", timeout=3600, job_id=job_id(entry.name), deduplicate=True,
                       enqueue_after_commit=True, payroll_entry=entry.name, values=payload,
                       reason=reason, submit_slips=cint(submit_slips), adjust_opening=cint(adjust_opening))
        entry.add_comment("Info", f"Koreksi Payroll Entry dijadwalkan di background oleh {frappe.session.user}.")
        return dict(queued=True, payroll_entry=entry.name, slips=workload)
    return apply_correction(payroll_entry, values, reason, submit_slips, adjust_opening)


def _notify(user, subject, document_name):
    try:
        frappe.get_doc(dict(doctype="Notification Log", subject=subject, for_user=user, type="Alert",
                            document_type="Payroll Entry", document_name=document_name)).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(title="PPh21: notifikasi koreksi Payroll Entry gagal")


def run_correction(payroll_entry, values, reason, submit_slips=0, adjust_opening=0):
    """Background job: commit hanya bila seluruh koreksi berhasil."""
    user = frappe.session.user
    try:
        result = apply_correction(payroll_entry, values, reason, submit_slips, adjust_opening)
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
