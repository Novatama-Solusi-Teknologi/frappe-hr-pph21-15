"""v15 integration. Let HRMS finish prorating amounts before PPh 21.

Submitted Salary Slips and immutable snapshots are the tax ledger. There is
one canonical regular slip per employee/company/payment month, plus any number
of off-cycle slips (Payroll Entry with PPh21 Off-Cycle, e.g. Gaji ke-13). Slips
of one tax month are taxed on the month's combined gross, in submit order
(pph21_tax_sequence). An Employee Tax Profile and Employee row locks serialize
submit/cancel; a unique key guards races between regular slips.
"""

from datetime import date
from hashlib import sha256
import json
import re

import frappe
from frappe.utils import cint, flt, getdate
from hrms.payroll.doctype.additional_salary.additional_salary import get_additional_salaries
from hrms.payroll.doctype.salary_slip.salary_slip import SalarySlip, get_salary_component_data

from frappe_hr_pph21 import __version__
from frappe_hr_pph21.settings import selected_settings
from frappe_hr_pph21.setup import ALLOWANCE, COMPONENTS, REFUND, WITHHOLDING, validate_component, component_role, is_tax_component, settings_components, noncash_accounts, component_account
from frappe_hr_pph21.tax.engine import dec, final_period, monthly_period
from frappe_hr_pph21.tax.rules import RULE_VERSION, check_tax_date, rules_hash


def off_cycle_additional_salaries(names):
    """Additional Salary names marked to be paid only by an off-cycle Payroll Entry."""
    if not names:
        return set()
    return set(frappe.get_all("Additional Salary", filters={"name": ["in", list(names)], "pph21_off_cycle": 1},
                              pluck="name"))


def additional_salaries_in_other_slips(names, slip_name=None):
    """Additional Salary already carried by another non-cancelled Salary Slip."""
    if not names:
        return set()
    return set(frappe.get_all("Salary Detail", filters={
        "parenttype": "Salary Slip", "additional_salary": ["in", list(names)],
        "parent": ["!=", slip_name or ""], "docstatus": ["<", 2],
    }, pluck="additional_salary"))


class PPh21SalarySlip(SalarySlip):
    def _pph21_is_off_cycle(self):
        """Off-cycle is a property of the Payroll Entry, never typed on the slip."""
        flag = 0
        if self.get("payroll_entry"):
            flag = cint(frappe.db.get_value("Payroll Entry", self.payroll_entry, "pph21_off_cycle"))
        self.pph21_off_cycle = flag
        return bool(flag)

    def validate(self):
        self._pph21_is_off_cycle()
        parent = getattr(super(), "validate", None)
        if parent:
            return parent()

    def check_existing(self):
        # Native check counts every slip with the same dates. A regular slip and
        # an off-cycle slip of the same period are allowed to coexist.
        if self.salary_slip_based_on_timesheet:
            return super().check_existing()
        filters = {"start_date": self.start_date, "end_date": self.end_date, "docstatus": ["!=", 2],
                   "employee": self.employee, "name": ["!=", self.name or ""],
                   "pph21_off_cycle": 1 if self._pph21_is_off_cycle() else 0}
        if self.get("payroll_entry"):
            filters["payroll_entry"] = self.payroll_entry
        if frappe.db.exists("Salary Slip", filters):
            frappe.throw(f"Salary Slip of employee {self.employee} already created for this period")

    def calculate_component_amounts(self, component_type):
        if not cint(self.get("pph21_off_cycle")):
            return super().calculate_component_amounts(component_type)
        if not getattr(self, "_salary_structure_doc", None):
            self.set_salary_structure_doc()
        # Off-cycle: only off-cycle Additional Salary. No structure rows, benefits,
        # loans or native tax; PPh 21 is added afterwards by this app.
        self.set(component_type, [row for row in self.get(component_type) if row.get("additional_salary")])
        self.add_additional_salary_components(component_type)
        for row in self.get(component_type):
            if cint(row.get("depends_on_payment_days")):
                frappe.throw(f"{row.salary_component}: komponen payroll off-cycle tidak boleh Depends on Payment Days.")

    def add_additional_salary_components(self, component_type):
        rows = get_additional_salaries(self.employee, self.start_date, self.end_date, component_type)
        flagged = off_cycle_additional_salaries([row.name for row in rows])
        if not cint(self.get("pph21_off_cycle")) and not flagged:
            return super().add_additional_salary_components(component_type)  # Native path unchanged.
        if cint(self.get("pph21_off_cycle")):
            rows = [row for row in rows if row.name in flagged]
            # Several off-cycle runs may share a period; never pay one twice.
            taken = additional_salaries_in_other_slips([row.name for row in rows], self.name)
            rows = [row for row in rows if row.name not in taken]
            keep = {row.name for row in rows}
            self.set(component_type, [row for row in self.get(component_type)
                                      if not row.get("additional_salary") or row.additional_salary in keep])
        else:
            # Regular slip: off-cycle Additional Salary belongs to the off-cycle run.
            rows = [row for row in rows if row.name not in flagged]
            self.set(component_type, [row for row in self.get(component_type)
                                      if row.get("additional_salary") not in flagged])
        # Same loop as HRMS v15 SalarySlip.add_additional_salary_components.
        for additional_salary in rows:
            component_data = get_salary_component_data(additional_salary.component)
            remove_if_zero_valued = frappe.get_cached_value(
                "Salary Component", additional_salary.component, "remove_if_zero_valued")
            if flt(additional_salary.amount) == 0 and remove_if_zero_valued:
                continue
            self.update_component_row(component_data, additional_salary.amount, component_type,
                                      additional_salary, is_recurring=additional_salary.is_recurring)

    def calculate_net_pay(self, skip_tax_breakup_computation=False):
        off_cycle = self._pph21_is_off_cycle()
        active = self.employee and frappe.db.get_value("Employee", self.employee, "pph21_enabled")
        if not active:
            if off_cycle:
                frappe.throw("Payroll off-cycle hanya untuk pegawai dengan PPh21 Enabled.")
            if self.get("pph21_tax_profile"):
                frappe.throw("Slip ini memakai Frappe HR PPh21; aktifkan kembali PPh21 Enabled pada pegawai.")
            if self.employee and self.company and self.posting_date and frappe.db.exists("Salary Slip", {
                "employee": self.employee, "company": self.company, "docstatus": 1,
                "pph21_tax_year": getdate(self.posting_date).year, "pph21_tax_profile": ["is", "set"],
            }):
                frappe.throw("Pegawai sudah memakai Frappe HR PPh21 tahun ini. Jangan menonaktifkan di tengah tahun tanpa migrasi/koreksi riwayat.")
            return super().calculate_net_pay(skip_tax_breakup_computation=skip_tax_breakup_computation)
        self._pph21_calculating = True
        try:
            settings, profile, start, end, employee = self._pph21_context()
            self._pph21_tax_names = set(settings_components(settings).values())
            self._pph21_noncash_names = {
                row.salary_component for row in settings.component_mapping
                if row.treatment == "Taxable Noncash" or row.get("noncash_offset_component")
            }
            self._pph21_offset_names = {r.noncash_offset_component for r in settings.component_mapping
                                         if r.get("noncash_offset_component")}
            # Remove old app output even when an unposted draft switches pairs.
            previous_offsets, previous_tax = set(), set()
            if self.get("pph21_tax_snapshot"):
                try:
                    previous = json.loads(self.pph21_tax_snapshot)
                    previous_tax = set(previous.get("generated_components", {}).values())
                    previous_offsets = {r.get("offset_component") for r in previous.get("noncash_accounting", [])}
                except (ValueError, TypeError, AttributeError):
                    pass
            # Fresh master reads per calculation; submit reloads under row locks.
            self._pph21_noncash_components = {}
            self._pph21_noncash_postings = {}
            self._pph21_settings = settings
            # Previous draft output never becomes a new taxable input.
            for table in ("earnings", "deductions"):
                self.set(table, [row for row in self.get(table) if not component_role(row.salary_component)
                    and row.salary_component not in self._pph21_offset_names | previous_offsets | self._pph21_tax_names | previous_tax])
            self._pph21_check_structure()
            super().calculate_net_pay(skip_tax_breakup_computation=True)
            if off_cycle and not any(row.get("additional_salary") for table in ("earnings", "deductions")
                                     for row in self.get(table)):
                frappe.throw(f"Tidak ada Additional Salary off-cycle yang belum dibayar untuk {self.employee} "
                             f"pada periode {self.start_date} s.d. {self.end_date}.")
            self._pph21_apply(settings, profile, start, end, employee)
        finally:
            self._pph21_calculating = False
            self._pph21_noncash_names = set()
            self._pph21_noncash_components = {}
            self._pph21_noncash_postings = {}
            self._pph21_settings = None
            self._pph21_tax_names = set()
            self._pph21_offset_names = set()

    def get_component_totals(self, component_type, depends_on_payment_days=0):
        if getattr(self, "_pph21_calculating", False):
            for row in self.get(component_type):
                name = row.salary_component
                if name in self._pph21_offset_names:
                    frappe.throw(f"{name}: hapus pasangan noncash lama dari Salary Structure/Additional Salary; gunakan akun pada komponen sumber.")
                if component_role(name) or name in self._pph21_tax_names:
                    continue  # Generated rows are validated separately.
                if name not in self._pph21_noncash_components:
                    self._pph21_noncash_components[name] = frappe.get_doc(
                        "Salary Component", name, for_update=bool(getattr(self, "_pph21_locked", False)))
                component = self._pph21_noncash_components[name]
                if component.get("only_tax_impact") or (component.get("is_flexible_benefit") and
                        component.get("create_separate_payment_entry_against_benefit_claim")):
                    frappe.throw(f"{name}: nonaktifkan Only Tax Impact / pembayaran benefit terpisah agar seluruh payroll masuk jurnal dan pembayaran standar.")
                if name in self._pph21_noncash_names or (component.type == "Earning" and component.do_not_include_in_total):
                    self._pph21_noncash_names.add(name)
                    if component_type != "earnings" or component.type != "Earning" or component.statistical_component:
                        frappe.throw(f"Salary Component {name}: noncash harus Earning dan Statistical Component tidak dicentang.")
                    if not component.do_not_include_in_total:
                        frappe.throw(f"Salary Component {name}: noncash harus Do Not Include in Total pada master.")
                    if name not in self._pph21_noncash_postings:
                        self._pph21_noncash_postings[name] = self._pph21_noncash_posting(component)
                    row.do_not_include_in_total = 1
                elif row.do_not_include_in_total or (component_type == "earnings" and component.do_not_include_in_total):
                    frappe.throw(f"{name}: noncash harus Earning dengan Akun Utang Noncash pada Accounts; jangan tambahkan komponen potongan pasangan.")
                # Accounting eligibility is independent of taxability and cash totals.
                # Includes existing masters/structures carrying the old exclusion flag.
                row.do_not_include_in_accounts = 0
        return super().get_component_totals(component_type, depends_on_payment_days=depends_on_payment_days)

    def _pph21_noncash_posting(self, component):
        mapping = next((row for row in self._pph21_settings.component_mapping
                        if row.salary_component == component.name), None)
        if not mapping or mapping.treatment not in ("Taxable Noncash", "Non Taxable", "Ignore"):
            frappe.throw(f"{component.name}: petakan Earning noncash sebagai Taxable Noncash/Non Taxable/Ignore.")
        return noncash_accounts(component, self.company,
                               for_update=bool(getattr(self, "_pph21_locked", False)))

    def _pph21_noncash_ledger(self):
        totals = {}
        for row in self.earnings:
            if row.salary_component in self._pph21_noncash_postings:
                totals[row.salary_component] = totals.get(row.salary_component, dec(0)) + dec(row.amount)
        # No counterpart Salary Detail. Payroll Entry consumes these immutable routes.
        return [{**self._pph21_noncash_postings[source], "amount": str(amount)}
                for source, amount in totals.items()]

    def add_tax_components(self):
        if getattr(self, "_pph21_calculating", False):
            # HRMS may otherwise auto-discover unrelated tax components from
            # the global Salary Component master even if structure has none.
            self._component_based_variable_tax = {}
            return
        return super().add_tax_components()

    def compute_income_tax_breakup(self):
        if getattr(self, "_pph21_calculating", False) or self.get("pph21_tax_profile"):
            return  # Custom panel/report replaces projected annual tax fields.
        return super().compute_income_tax_breakup()

    def _pph21_context(self):
        if not self.company or not self.start_date or not self.end_date or not self.posting_date:
            frappe.throw("Lengkapi Company, Start Date, End Date, dan Posting Date (tanggal pembayaran) sebelum menghitung PPh 21.")
        start, end = getdate(self.start_date), getdate(self.end_date)
        paid = getdate(self.posting_date)
        try:
            check_tax_date(paid)
        except ValueError as exc:
            frappe.throw(str(exc))
        if end < start or (end - start).days >= 31:
            frappe.throw("Periode payroll Monthly harus berurutan dan maksimum 31 hari; boleh lintas bulan.")
        if paid < start:
            frappe.throw("Posting Date (tanggal pembayaran) tidak boleh sebelum Start Date payroll.")
        if self.payroll_frequency != "Monthly" or self.salary_slip_based_on_timesheet:
            frappe.throw("Rilis ini hanya mendukung payroll Monthly tanpa Timesheet.")
        if self.currency != "IDR" or frappe.db.get_value("Company", self.company, "default_currency") != "IDR":
            frappe.throw("Salary Slip dan Company harus menggunakan IDR.")
        if dec(self.exchange_rate) != 1:
            frappe.throw("Exchange rate payroll IDR harus 1.")
        employee = frappe.get_doc("Employee", self.employee,
                                  for_update=bool(getattr(self, "_pph21_locked", False)))
        if employee.company != self.company:
            frappe.throw("Perusahaan pegawai berbeda dari Salary Slip.")
        join = getdate(employee.date_of_joining)
        leave = getdate(employee.relieving_date) if employee.relieving_date else None
        if join > end or (leave and leave < start):
            frappe.throw("Periode slip di luar masa kerja pegawai.")
        if paid < join:
            frappe.throw("Tanggal pembayaran tidak boleh sebelum tanggal mulai bekerja.")
        if leave and (paid.year, paid.month) > (leave.year, leave.month):
            frappe.throw("Pembayaran setelah bulan resign belum didukung; tinjau masa pajak terakhir sebelum memproses payroll.")
        if leave and (paid.year, paid.month) == (leave.year, leave.month) and end < leave:
            frappe.throw("Slip masa terakhir harus mencakup sampai tanggal resign. Sesuaikan End Date dan gabungkan seluruh penghasilan terakhir.")
        profile_name = frappe.db.get_value("PPh21 Employee Tax Profile", {
            "employee": self.employee, "company": self.company, "tax_year": paid.year,
        }, "name")
        if not profile_name:
            frappe.throw(f"Buat PPh21 Employee Tax Profile untuk {self.employee}, tahun {paid.year}.")
        profile = frappe.get_doc("PPh21 Employee Tax Profile", profile_name,
                                 for_update=bool(getattr(self, "_pph21_locked", False)))
        settings = selected_settings(profile.pph21_settings, self.company, check_permission=False,
                                     for_update=bool(getattr(self, '_pph21_locked', False)))
        if not profile.permanent_employee or not profile.resident_full_year or profile.facility != "Normal":
            frappe.throw("Profil pajak di luar cakupan rilis: pegawai tetap, WP DN sepanjang tahun, fasilitas Normal.")
        if paid.month <= cint(profile.opening_through_month):
            frappe.throw("Masa ini sudah dicakup saldo awal; tidak boleh dihitung dua kali.")
        return settings, profile, start, end, employee

    def _pph21_check_structure(self):
        if not self.salary_structure:
            frappe.throw("Salary Structure diperlukan untuk payroll PPh21.")
        structure = frappe.get_doc("Salary Structure", self.salary_structure)
        generated_abbrs = [value[1] for value in COMPONENTS.values()]
        generated_abbrs += [frappe.get_doc("Salary Component", name).salary_component_abbr
                           for name in self._pph21_tax_names]
        generated_abbrs = [abbr for abbr in generated_abbrs if abbr]
        mapped = {r.salary_component: r.treatment for r in self._pph21_settings.component_mapping}
        for table in ("earnings", "deductions"):
            for row in list(structure.get(table)) + list(self.get(table)):
                if component_role(row.salary_component) or is_tax_component(row.salary_component) or row.salary_component in self._pph21_offset_names | self._pph21_tax_names:
                    frappe.throw("Komponen hasil pajak diisi melalui Settings; hapus komponen pajak atau pasangan noncash lama dari Salary Structure.")
                if mapped.get(row.salary_component) not in (None, "Ignore") and cint(row.get("statistical_component")):
                    frappe.throw(f"{row.salary_component}: nonaktifkan Statistical Component pada baris Salary Structure/Slip agar nominal noncash masuk bruto pajak.")
                if row.variable_based_on_taxable_salary:
                    frappe.throw("Nonaktifkan komponen pajak standar untuk struktur pegawai PPh21.")
                expression = (row.get("formula") or "") + " " + (row.get("condition") or "")
                if any(re.search(r"\b" + re.escape(abbr) + r"\b", expression) for abbr in generated_abbrs) or "pph21_tax_" in expression:
                    frappe.throw("Formula gaji tidak boleh bergantung pada hasil PPh 21 PPh21 (circular dependency).")

    def _pph21_history(self, profile, paid, employee):
        # Stored tax periods remain authoritative for legacy submitted slips.
        # Also fetch any overlapping work period, including across tax years.
        year_start, year_end = date(paid.year, 1, 1), date(paid.year, 12, 31)
        fields = ["name", "start_date", "end_date", "posting_date", "pph21_tax_year", "pph21_tax_month",
                  "pph21_tax_profile", "pph21_tax_gross", "pph21_tax_allowance", "pph21_tax_deductions",
                  "pph21_tax_withholding", "pph21_tax_refund", "pph21_tax_final", "pph21_tax_snapshot",
                  "pph21_tax_base", "pph21_tax_method", "pph21_tax_sequence", "pph21_off_cycle"]
        # Identical selection during preview and locked submit. Parameterized SQL
        # expresses the grouped overlap condition without broadening company scope.
        rows = frappe.db.sql(
            "SELECT " + ", ".join(fields) + " FROM `tabSalary Slip` "
            "WHERE employee=%s AND company=%s AND docstatus=1 AND name!=%s "
            "AND (pph21_tax_year=%s OR posting_date BETWEEN %s AND %s "
            "OR (start_date<=%s AND end_date>=%s)) ORDER BY posting_date, name"
            + (" FOR UPDATE" if getattr(self, "_pph21_locked", False) else ""),
            (self.employee, self.company, self.name or "", paid.year, year_start, year_end,
             self.end_date, self.start_date), as_dict=True,
        )
        cutoff = cint(profile.opening_through_month)
        off_cycle = cint(self.get("pph21_off_cycle"))
        seen, regular_months, prior_names = set(), set(), []
        # Earlier submitted slips of this same tax month (regular + off-cycle).
        same = dict(base=dec(0), allowance=dec(0), tax=dec(0), slips=[], sequence=0)
        gross, deductions, tax = dec(profile.opening_gross), dec(profile.opening_deductions), dec(profile.opening_tax)
        join = getdate(employee.date_of_joining)
        first_payment_month = max(year_start, join).month
        if not cutoff and getdate(self.start_date) <= join <= getdate(self.end_date):
            # A new joiner after the cutoff can receive their first salary next month.
            first_payment_month = paid.month
        for row in rows:
            tracked = bool(row.pph21_tax_profile)
            year = cint(row.pph21_tax_year) if tracked else getdate(row.posting_date).year
            month = cint(row.pph21_tax_month) if tracked else getdate(row.posting_date).month
            # Two regular slips never overlap; an off-cycle slip may share the work period.
            either_off_cycle = bool(off_cycle or cint(row.get("pph21_off_cycle")))
            if not either_off_cycle and getdate(row.start_date) <= getdate(self.end_date) and getdate(row.end_date) >= getdate(self.start_date):
                frappe.throw(f"Periode kerja tumpang tindih dengan slip submitted {row.name}. Batalkan/amend slip asal terlebih dahulu.")
            if year != paid.year:
                continue
            if month <= cutoff:
                if row.pph21_tax_profile:
                    frappe.throw("Saldo awal tumpang tindih dengan slip PPh21 submitted.")
                continue
            if month > paid.month or (month == paid.month and not either_off_cycle):
                frappe.throw(f"Slip {row.name} sudah submitted pada masa yang sama/lebih baru. Batalkan berurutan dari masa terbaru.")
            if row.pph21_tax_profile != profile.name:
                frappe.throw(f"Riwayat masa {month} tidak valid/duplikat. Lengkapi saldo awal atau koreksi slip {row.name}.")
            if not cint(row.get("pph21_off_cycle")):
                if month in regular_months:
                    frappe.throw(f"Riwayat masa {month} tidak valid/duplikat. Lengkapi saldo awal atau koreksi slip {row.name}.")
                regular_months.add(month)
            if row.pph21_tax_final and month != paid.month:
                frappe.throw("Sudah ada masa pajak terakhir. Rehire dalam tahun yang sama belum didukung.")
            if month == paid.month:
                if row.get("pph21_tax_method") and row.pph21_tax_method != profile.method:
                    frappe.throw(f"Metode pajak slip {row.name} berbeda dengan profil; satu masa harus memakai metode yang sama.")
                same["base"] += dec(row.get("pph21_tax_base"))
                same["allowance"] += dec(row.pph21_tax_allowance)
                same["tax"] += dec(row.pph21_tax_withholding) - dec(row.pph21_tax_refund)
                same["slips"].append(row.name)
                same["sequence"] = max(same["sequence"], cint(row.get("pph21_tax_sequence")) or 1)
            if not row.pph21_tax_snapshot:
                frappe.throw(f"Kertas kerja slip {row.name} tidak tersedia.")
            old_snapshot = json.loads(row.pph21_tax_snapshot)
            if old_snapshot.get("employment") != {
                "joining_date": str(getdate(employee.date_of_joining)),
                # Future relieving dates may legitimately be entered after earlier payrolls.
            }:
                frappe.throw("Tanggal mulai bekerja berubah setelah payroll. Koreksi riwayat sebelum menghitung ulang.")
            first_payment_month = min(first_payment_month, month)
            if old_snapshot.get("first_payment_month"):
                first_payment_month = max(first_payment_month, cint(old_snapshot["first_payment_month"]))
            if month != paid.month:
                seen.add(month)
            prior_names.append(row.name)
            # Cumulative totals include earlier slips of this month (annual reconciliation).
            gross += dec(row.pph21_tax_gross)
            deductions += dec(row.pph21_tax_deductions)
            tax += dec(row.pph21_tax_withholding) - dec(row.pph21_tax_refund)
        expected = set(range(max(first_payment_month, cutoff + 1), paid.month))
        if seen != expected:
            missing = sorted(expected - seen)
            frappe.throw(f"Riwayat payroll belum lengkap untuk bulan {missing}. Isi saldo awal migrasi atau submit slip yang belum ada.")
        return gross, deductions, tax, prior_names, first_payment_month, same

    def _pph21_apply(self, settings, profile, start, end, employee):
        mapping = {row.salary_component: row.treatment for row in settings.component_mapping}
        base, current_deductions = dec(0), dec(0)
        details = []
        for table in ("earnings", "deductions"):
            for row in self.get(table):
                if component_role(row.salary_component) or is_tax_component(row.salary_component) or row.salary_component in self._pph21_tax_names:
                    frappe.throw("Additional Salary tidak boleh memakai komponen otomatis PPh21.")
                treatment = mapping.get(row.salary_component)
                if not treatment:
                    frappe.throw(f"Petakan komponen {row.salary_component} pada PPh21 Settings.")
                if row.variable_based_on_taxable_salary:
                    frappe.throw("Komponen pajak standar tidak boleh digabung dengan PPh21 Potongan Pajak.")
                amount = dec(row.amount)
                if amount < 0:
                    frappe.throw("Komponen negatif memerlukan koreksi payroll asal; tidak didukung dalam kalkulasi PPh21.")
                if treatment in ("Taxable Cash", "Taxable Noncash"):
                    if table != "earnings":
                        frappe.throw("Komponen bruto pajak harus berupa Earning.")
                    if treatment == "Taxable Cash" and row.do_not_include_in_total:
                        frappe.throw(f"{row.salary_component}: Taxable Cash harus masuk total earnings.")
                    if treatment == "Taxable Noncash" and not (
                        row.do_not_include_in_total and not row.get("do_not_include_in_accounts")
                    ):
                        frappe.throw(f"{row.salary_component}: Noncash harus tidak masuk total tunai tetapi tetap masuk jurnal payroll.")
                    base += amount
                elif treatment == "Annual Deduction":
                    if table != "deductions" or row.do_not_include_in_total:
                        frappe.throw("Annual Deduction harus potongan riil pegawai yang masuk total deduction.")
                    current_deductions += amount
                details.append(dict(component=row.salary_component, table=table,
                                    treatment=treatment, amount=str(amount),
                                    additional_salary=row.get("additional_salary"),
                                    do_not_include_in_total=cint(row.get("do_not_include_in_total")),
                                    do_not_include_in_accounts=cint(row.get("do_not_include_in_accounts")),
                                    noncash_flags_source="Payroll journal" if row.salary_component in self._pph21_noncash_names else None))
        paid = getdate(self.posting_date)
        prior_gross, prior_deductions, prior_tax, prior_names, first_payment_month, same = self._pph21_history(profile, paid, employee)
        off_cycle = cint(self.get("pph21_off_cycle"))
        leave = getdate(employee.relieving_date) if employee.relieving_date else None
        is_final = paid.month == 12 or bool(leave and (leave.year, leave.month) == (paid.year, paid.month))
        first = max(date(paid.year, 1, 1), getdate(employee.date_of_joining))
        months = paid.month - first.month + 1
        try:
            if is_final:
                result = final_period(base, prior_gross, prior_deductions + current_deductions,
                                      prior_tax, profile.ptkp_status, months, profile.method, settings.rounding)
            else:
                # Earlier regular/off-cycle slips of this month: TER on the month's total.
                result = monthly_period(base, profile.ptkp_status, profile.method, settings.rounding,
                                        same["base"], same["allowance"], same["tax"])
        except ValueError as exc:
            frappe.throw(str(exc))
        generated = settings_components(settings)
        tax_accounts = {}
        for base, amount in ((ALLOWANCE, result.allowance), (WITHHOLDING, result.withholding),
                             (REFUND, result.refund)):
            name = generated[base]
            component = validate_component(name, role=base, for_update=bool(getattr(self, '_pph21_locked', False)))
            tax_accounts[base] = component_account(component, self.company,
                "Expense" if base == ALLOWANCE else "Liability",
                for_update=bool(getattr(self, '_pph21_locked', False)))
            table = "deductions" if base == WITHHOLDING else "earnings"
            if amount:
                self.append(table, dict(salary_component=name, abbr=component.salary_component_abbr,
                                        amount=float(amount), default_amount=float(amount),
                                        additional_amount=0, depends_on_payment_days=0,
                                        is_tax_applicable=component.is_tax_applicable,
                                        do_not_include_in_total=0, do_not_include_in_accounts=0,
                                        variable_based_on_taxable_salary=0, is_flexible_benefit=0))
        noncash_accounting = self._pph21_noncash_ledger()
        self.set_precision_for_component_amounts()
        # Already-prorated rows: do not prorate the final amounts a second time.
        self.gross_pay = self.get_component_totals("earnings")
        self.base_gross_pay = flt(self.gross_pay, self.precision("base_gross_pay"))
        self.set_net_pay()
        # Stock fields describe projected annual tax. Clear stale values when
        # amending an old slip; the PPh21 panel is the authoritative calculation.
        for field in ("ctc", "non_taxable_earnings", "total_earnings", "income_from_other_sources",
                      "standard_tax_exemption_amount", "tax_exemption_declaration",
                      "deductions_before_tax_calculation", "annual_taxable_amount",
                      "income_tax_deducted_till_date", "current_month_income_tax",
                      "future_income_tax_deductions", "total_income_tax"):
            self.set(field, 0)
        values = dict(profile=profile.name, settings=settings.name, payment_date=paid, year=paid.year, month=paid.month, final=int(is_final),
                      category=profile.ter_category, method=profile.method, rule=RULE_VERSION,
                      base=result.base_gross, gross=result.taxable_gross, deductions=current_deductions,
                      allowance=result.allowance, withholding=result.withholding, refund=result.refund,
                      rate=result.rate * 100, annual=result.annual_tax, sequence=same["sequence"] + 1)
        for key, value in values.items():
            self.set("pph21_tax_" + key, float(value) if hasattr(value, "as_tuple") else value)
        snapshot = dict(app_version=__version__, rule_version=RULE_VERSION, rule_hash=rules_hash(),
                        rounding=settings.rounding, settings=settings.name, settings_name=settings.settings_name,
                        generated_components=generated, employee=self.employee, company=self.company,
                        year=paid.year, month=paid.month, final=is_final, method=profile.method,
                        tax_period_basis="posting_date", payment_date=str(paid),
                        payroll_start_date=str(start), payroll_end_date=str(end),
                        first_payment_month=first_payment_month,
                        ptkp_status=profile.ptkp_status, category=profile.ter_category,
                        employment={"joining_date": str(getdate(employee.date_of_joining))},
                        relieving_date=str(leave) if leave else None, employment_months=months,
                        opening={field: profile.get(field) for field in (
                            "opening_through_month", "opening_gross", "opening_allowance",
                            "opening_deductions", "opening_tax", "opening_reference")},
                        off_cycle=bool(off_cycle), payroll_entry=self.get("payroll_entry"),
                        tax_sequence=same["sequence"] + 1, same_period_slips=same["slips"],
                        same_period_base=str(same["base"]), same_period_allowance=str(same["allowance"]),
                        same_period_tax=str(same["tax"]),
                        prior_slips=prior_names, prior_gross=str(prior_gross), prior_tax=str(prior_tax),
                        prior_deductions=str(prior_deductions), components=details,
                        accounts={"allowance": tax_accounts[ALLOWANCE], "tax": tax_accounts[WITHHOLDING],
                                  "refund": tax_accounts[REFUND]},
                        noncash_accounting_mode="direct_accounts", noncash_accounting=noncash_accounting, result=result.as_dict())
        self.pph21_tax_snapshot = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, default=str, indent=2)

    def before_submit(self):
        parent = getattr(super(), "before_submit", None)
        if parent:
            parent()
        if self.get("pph21_tax_profile"):
            self._pph21_lock_profile()
            # Recompute under a database row lock: draft snapshots are not trusted.
            self.calculate_net_pay()
            self.compute_year_to_date()
            self.compute_month_to_date()
            self.compute_component_wise_year_to_date()
            key = f"{self.company}|{self.employee}|{self.pph21_tax_year}|{self.pph21_tax_month}"
            if cint(self.get("pph21_off_cycle")):
                # One regular slip per month; off-cycle slips are additional payments.
                key += f"|off-cycle|{self.name}"
            self.pph21_tax_key = sha256(key.encode()).hexdigest()

    def before_cancel(self):
        parent = getattr(super(), "before_cancel", None)
        if parent:
            parent()
        if not self.get("pph21_tax_profile"):
            return
        self._pph21_lock_profile()
        newer = frappe.db.sql(
            "SELECT name FROM `tabSalary Slip` WHERE employee=%s AND company=%s "
            "AND docstatus=1 AND name!=%s AND pph21_tax_year=%s AND (pph21_tax_month>%s "
            "OR (pph21_tax_month=%s AND IFNULL(pph21_tax_sequence, 1)>%s)) FOR UPDATE",
            (self.employee, self.company, self.name, self.pph21_tax_year, self.pph21_tax_month,
             self.pph21_tax_month, cint(self.get("pph21_tax_sequence")) or 1),
        )
        if newer:
            frappe.throw("Batalkan slip PPh21 dari masa terbaru dahulu, termasuk slip off-cycle/reguler yang disubmit "
                         "setelah slip ini pada masa yang sama; slip berikutnya bergantung pada riwayat ini.")
        self.pph21_tax_key = None  # Release unique active-month key atomically with cancellation.

    def _pph21_lock_profile(self):
        # Serialize across profile years too, so changing a payment year cannot
        # submit overlapping work periods under different annual profile locks.
        frappe.db.sql("SELECT name FROM `tabEmployee` WHERE name=%s FOR UPDATE", (self.employee,))
        frappe.db.sql("SELECT name FROM `tabPPh21 Employee Tax Profile` WHERE name=%s FOR UPDATE",
                      (self.pph21_tax_profile,))
        self._pph21_locked = True
