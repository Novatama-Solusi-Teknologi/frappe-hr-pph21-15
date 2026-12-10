"""Post direct noncash expense/liability in the native Payroll Entry journal.

The native journal lifecycle, dimensions, references, submit/cancel and bank entry
remain in HRMS. Old snapshots with actual counterpart rows use the native path.

A Payroll Entry marked PPh21 Off-Cycle (e.g. Gaji ke-13) pays only Additional
Salary marked off-cycle, in its own slips, journal and bank entry, next to the
regular payroll of the same period.

Koreksi Payroll Entry (frappe_hr_pph21.payroll_correction) sets flags.pph21_correction:
cancel keeps submitted slips as Cancelled (audit/Amended From) and the amended entry
skips native slip creation, which would commit mid-transaction.
"""
import json

import frappe
from frappe.utils import cint, flt
from hrms.payroll.doctype.payroll_entry.payroll_entry import PayrollEntry

from frappe_hr_pph21.setup import validate_noncash_account
from frappe_hr_pph21.tax.engine import dec


def direct_ledger(slip):
    raw = slip.get("pph21_tax_snapshot")
    if not raw:
        if slip.get("pph21_tax_profile"):
            frappe.throw(f"Salary Slip {slip.name}: snapshot jurnal noncash/PPh21 tidak tersedia; periksa slip sebelum posting.")
        return []
    try:
        snapshot = json.loads(raw)
        mode = snapshot.get("noncash_accounting_mode")
        if mode != "direct_accounts":
            version = str(snapshot.get("app_version") or "0.0").split(".")[:2]
            if mode or (all(v.isdigit() for v in version) and tuple(map(int, version)) >= (0, 10)):
                raise ValueError("missing or unsupported routing mode")
            return []  # Legacy slip retains its real counterpart Salary Detail.
        entries = snapshot.get("noncash_accounting", [])
        expected, actual = {}, {}
        for entry in entries:
            name, amount = entry["component"], dec(entry["amount"])
            if name in expected or not amount.is_finite() or amount < 0:
                raise ValueError("duplicate/invalid amount")
            if not entry.get("expense_account") or not entry.get("payable_account"):
                raise ValueError("missing account")
            expected[name] = amount
        for row in slip.earnings:
            if row.do_not_include_in_total:
                if row.do_not_include_in_accounts:
                    raise ValueError("noncash excluded from accounting")
                actual[row.salary_component] = actual.get(row.salary_component, dec(0)) + dec(row.amount)
        if actual != expected:
            raise ValueError("snapshot differs from salary details")
        return entries
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        frappe.throw(f"Salary Slip {slip.name}: snapshot jurnal noncash tidak cocok dengan baris slip. Periksa dan koreksi slip melalui alur cancel/amend; jurnal tidak dibuat.")


def off_cycle_employees(employees, start_date, end_date):
    """PPh21 employees with submitted off-cycle Additional Salary not yet in a slip."""
    if not employees:
        return set()
    rows = frappe.get_all("Additional Salary", filters={
        "employee": ["in", list(employees)], "docstatus": 1, "disabled": 0, "is_recurring": 0,
        "pph21_off_cycle": 1, "payroll_date": ["between", [start_date, end_date]],
    }, fields=["name", "employee"])
    taken = set(frappe.get_all("Salary Detail", filters={
        "parenttype": "Salary Slip", "additional_salary": ["in", [r.name for r in rows] or [""]],
        "docstatus": ["<", 2],
    }, pluck="additional_salary")) if rows else set()
    candidates = {r.employee for r in rows if r.name not in taken}
    if not candidates:
        return set()
    return set(frappe.get_all("Employee", filters={"name": ["in", list(candidates)], "pph21_enabled": 1},
                              pluck="name"))


def payroll_candidates(filters, off_cycle):
    """HRMS v15 employee selection, except that regular and off-cycle slips of the
    same period do not exclude each other."""
    from hrms.payroll.doctype.payroll_entry.payroll_entry import get_filtered_employees, get_salary_structure

    structures = get_salary_structure(
        filters.company, filters.currency, filters.salary_slip_based_on_timesheet, filters.payroll_frequency)
    if not structures:
        return []
    found = get_filtered_employees(structures, filters, as_dict=True, ignore_match_conditions=True)
    employees = {row.employee: row for row in found}
    if not employees:
        return []
    if off_cycle:
        eligible = off_cycle_employees(list(employees), filters.start_date, filters.end_date)
        return [row for name, row in employees.items() if name in eligible]
    payrolled = set(frappe.get_all("Salary Slip", filters={
        "employee": ["in", list(employees)], "docstatus": 1, "pph21_off_cycle": 0,
        "start_date": filters.start_date, "end_date": filters.end_date,
    }, pluck="employee"))
    return [row for name, row in employees.items() if name not in payrolled]


class PPh21PayrollEntry(PayrollEntry):
    def _pph21_off_cycle(self):
        return bool(cint(self.get("pph21_off_cycle")))

    @frappe.whitelist()
    def fill_employee_details(self):
        off_cycle = self._pph21_off_cycle()
        if off_cycle and self.salary_slip_based_on_timesheet:
            frappe.throw("Payroll off-cycle PPh21 tidak mendukung Salary Slip Based on Timesheet.")
        employees = payroll_candidates(self.make_filters(), off_cycle)
        self.set("employees", [])
        if not employees:
            reason = ("Tidak ada pegawai PPh21 Enabled dengan Additional Salary off-cycle yang belum dibayar"
                      if off_cycle else "Tidak ada pegawai yang belum memiliki slip reguler submitted")
            frappe.throw(f"{reason} untuk Company {self.company}, periode {self.start_date} s.d. {self.end_date}, "
                         "dan filter yang dipilih.", title="No employees found")
        self.set("employees", employees)
        self.number_of_employees = len(self.employees)
        self.update_employees_with_withheld_salaries()
        return self.get_employees_with_unmarked_attendance()

    def _pph21_correction(self):
        return bool((getattr(self, "flags", None) or {}).get("pph21_correction"))

    @frappe.whitelist(methods=["POST"])
    def create_salary_slips(self):
        if self._pph21_correction():
            return None  # Slip koreksi disalin oleh payroll_correction dalam transaksi yang sama.
        return super().create_salary_slips()

    def delete_linked_salary_slips(self):
        if not self._pph21_correction():
            return super().delete_linked_salary_slips()
        # Koreksi: slip submitted hanya di-cancel agar tetap menjadi jejak audit dan
        # Amended From slip baru. Draft dihapus seperti HRMS.
        for row in self.get_linked_salary_slips():
            if row.docstatus == 1:
                frappe.get_doc("Salary Slip", row.name).cancel()
            elif row.docstatus == 0:
                frappe.delete_doc("Salary Slip", row.name)

    def get_employees_with_unmarked_attendance(self):
        if self._pph21_off_cycle():
            return None  # Off-cycle pays Additional Salary only; attendance is irrelevant.
        return super().get_employees_with_unmarked_attendance()

    def validate_existing_salary_slips(self):
        if not self.employees:
            return
        employees = [row.employee for row in self.employees]
        if self._pph21_off_cycle():
            if self.salary_slip_based_on_timesheet:
                frappe.throw("Payroll off-cycle PPh21 tidak mendukung Salary Slip Based on Timesheet.")
            eligible = off_cycle_employees(employees, self.start_date, self.end_date)
            missing = [name for name in employees if name not in eligible]
            if missing:
                frappe.throw("Tidak ada Additional Salary off-cycle yang belum dibayar, atau pegawai belum "
                             f"PPh21 Enabled: {', '.join(missing)}. Hapus dari tabel Employees atau buat "
                             "Additional Salary off-cycle pada periode ini.")
            return
        existing = frappe.get_all("Salary Slip", filters={
            "employee": ["in", employees], "start_date": self.start_date, "end_date": self.end_date,
            "docstatus": ["!=", 2], "pph21_off_cycle": 0,
        }, fields=["employee", "name"])
        if existing:
            frappe.throw("Salary Slip already exists for {0} for the given dates. Reference: {1}".format(
                ", ".join(row.employee for row in existing), ", ".join(row.name for row in existing)),
                title="Duplicate Entry")

    def make_accrual_jv_entry(self, submitted_salary_slips):
        self.check_permission("write")
        slips, routes = [], []
        for record in self.get_sal_slip_list(ss_status=1, as_dict=True):
            slip = frappe.get_doc("Salary Slip", record.name, for_update=True)
            if slip.company != self.company or slip.docstatus != 1 or slip.payroll_entry != self.name:
                frappe.throw("Salary Slip jurnal harus submitted pada Company dan Payroll Entry yang sama.")
            for entry in direct_ledger(slip):
                validate_noncash_account(entry["expense_account"], self.company, "Expense", for_update=True)
                validate_noncash_account(entry["payable_account"], self.company, "Liability", for_update=True)
                routes.append(dict(entry, slip=slip.name, employee=slip.employee,
                                   salary_structure=slip.salary_structure))
            slips.append(slip)
        self._pph21_journal_slips = slips if routes else None
        self._pph21_journal_routes = routes
        try:
            return super().make_accrual_jv_entry(submitted_salary_slips)
        finally:
            self._pph21_journal_slips = None
            self._pph21_journal_routes = []

    def get_salary_components(self, component_type):
        slips = getattr(self, "_pph21_journal_slips", None)
        if slips is None:
            return super().get_salary_components(component_type)
        direct = {(r["slip"], r["component"]) for r in self._pph21_journal_routes}
        rows = []
        for slip in slips:
            for row in slip.get(component_type) or []:
                if (slip.name, row.salary_component) in direct:
                    continue
                # Same eligibility rule as HRMS v15, scoped by the native slip list.
                if row.do_not_include_in_total and row.do_not_include_in_accounts:
                    continue
                rows.append(frappe._dict(salary_component=row.salary_component, amount=row.amount,
                    parentfield=component_type, additional_salary=row.additional_salary,
                    salary_structure=slip.salary_structure, employee=slip.employee))
        return rows

    def get_salary_component_total(self, component_type=None, employee_wise_accounting_enabled=False):
        totals = super().get_salary_component_total(component_type, employee_wise_accounting_enabled) or {}
        for entry in getattr(self, "_pph21_journal_routes", None) or []:
            account = entry["expense_account"] if component_type == "earnings" else entry["payable_account"]
            cost_centers = self.get_payroll_cost_centers_for_employee(entry["employee"], entry["salary_structure"])
            for cost_center, percentage in cost_centers.items():
                amount = flt(entry["amount"]) * percentage / 100
                key = (account, cost_center)
                totals[key] = totals.get(key, 0) + amount
                if employee_wise_accounting_enabled:
                    # Equal debit/credit contributions cancel in the employee payable.
                    self.set_employee_based_payroll_payable_entries(component_type, entry["employee"], amount)
        return totals

    def get_salary_slip_details(self, for_withheld_salaries=False):
        rows = super().get_salary_slip_details(for_withheld_salaries)
        direct_by_slip = {}
        for row in rows:
            if row.name not in direct_by_slip:
                slip = frappe.get_doc("Salary Slip", row.name)
                direct_by_slip[row.name] = {entry["component"] for entry in direct_ledger(slip)}
        # Bank Entry pays only cash salary. Legacy source/counterpart rows still cancel normally.
        return [row for row in rows if row.salary_component not in direct_by_slip[row.name]]
