"""Off-cycle payroll (e.g. Gaji ke-13): a second slip in the same tax month.

Controller contract tests reuse the v15 harness of test_v15_adapter (actual HRMS
v15 arithmetic, mocked DB). Payroll Entry selection uses an in-memory stub.
"""
import importlib.util
import json
import sys
import types
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from frappe_hr_pph21.tax.engine import final_period, monthly, monthly_period
from test_v15_adapter import Box, Environment, SOURCE, TAX, fail, load_controller, row

ROOT = Path(__file__).resolve().parents[1]
GAJI13 = 'Gaji ke-13'


class MonthlyPeriodEngineTest(unittest.TestCase):
    def test_single_payment_is_plain_monthly(self):
        for method in ('Gross', 'Gross Up'):
            self.assertEqual(monthly_period(10000000, 'TK/0', method), monthly(10000000, 'TK/0', method))

    def test_two_payments_sum_to_monthly_on_combined_gross_in_either_order(self):
        for method in ('Gross', 'Gross Up'):
            for status in ('TK/0', 'K/1', 'K/3'):
                for first, second in ((10000000, 10000000), (7500000, 30000000), (30000000, 1250000)):
                    with self.subTest(method=method, status=status, first=first, second=second):
                        a = monthly(first, status, method)
                        b = monthly_period(second, status, method, prior_base=first,
                                           prior_allowance=a.allowance, prior_tax=a.withholding)
                        total = monthly(first + second, status, method)
                        self.assertEqual(a.withholding + b.withholding, total.withholding)
                        self.assertEqual(a.allowance + b.allowance, total.allowance)
                        self.assertEqual(b.rate, total.rate)
                        self.assertEqual(b.period_tax, total.withholding)
                        self.assertEqual(b.period_prior_tax, a.withholding)
                        self.assertEqual(b.base_gross, Decimal(second))
                        self.assertEqual(b.taxable_gross, Decimal(second) + b.allowance)

    def test_bonus_pushes_month_into_higher_ter_band(self):
        regular = monthly(10000000, 'TK/0', 'Gross')
        bonus = monthly_period(10000000, 'TK/0', 'Gross', prior_base=10000000, prior_tax=regular.withholding)
        # Separate calculations would under-withhold: TER of 20 juta > TER of 10 juta.
        self.assertGreater(bonus.withholding, monthly(10000000, 'TK/0', 'Gross').withholding)
        self.assertGreater(bonus.rate, regular.rate)

    def test_inconsistent_prior_tax_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'masa gabungan'):
            monthly_period(1000000, 'TK/0', 'Gross', prior_base=1000000, prior_tax=999999999)


@unittest.skipUnless(SOURCE and Path(SOURCE).is_file(), 'Set HRMS_SALARY_SLIP_SOURCE for controller contract tests')
class OffCycleSlipTest(unittest.TestCase):
    def setUp(self):
        self.env = Environment()
        self.cls = load_controller(self.env)
        self.env.settings.component_mapping.append(Box(salary_component=GAJI13, treatment='Taxable Cash'))
        self.env.payroll_entries = {'PE-REG': {'pph21_off_cycle': 0}, 'PE-13': {'pph21_off_cycle': 1}}
        self.env.additional_salaries = [self.additional('AS-13', GAJI13, 10000000, date(2026, 6, 20))]
        # Opening balance covers January-May; June has regular + off-cycle.
        self.env.profile.update(opening_through_month=5, opening_gross=51150895, opening_tax=1150895,
                                opening_allowance=1150895)

    def additional(self, name, component, amount, day, off_cycle=1, table='earnings'):
        return Box(name=name, component=component, amount=amount, table=table, payroll_date=day, is_recurring=0,
                   overwrite=0, deduct_full_tax_on_selected_payroll_date=0, off_cycle=off_cycle)

    def slip(self, name, payroll_entry, month=6, basic=10000000):
        start = date(2026, month, 1)
        end = date(2026, month, 30 if month in (4, 6, 9, 11) else 31)
        return self.cls(employee='EMP-001', company='PT PUP', name=name, payroll_entry=payroll_entry,
                        posting_date=end, start_date=start, end_date=end, currency='IDR', exchange_rate=1,
                        payroll_frequency='Monthly', salary_slip_based_on_timesheet=0, salary_structure='Test',
                        earnings=[], deductions=[], total_working_days=30, payment_days=30, payroll_period=None,
                        total_loan_repayment=0, hour_rate=0, _salary_structure_doc=Box(salary_component=None),
                        joining_date=date(2026, 1, 1), relieving_date=None,
                        templates={'earnings': [row('Basic', basic)], 'deductions': []})

    def submitted(self, slip):
        slip.calculate_net_pay()
        slip.before_submit()
        record = Box(slip)
        record.docstatus = 1
        self.env.history.append(record)
        return slip

    def amounts(self, slip, table='earnings'):
        return {r.salary_component: r.amount for r in slip[table]}

    def test_off_cycle_slip_holds_only_off_cycle_additional_salary_and_tops_up_month_tax(self):
        for method in ('Gross', 'Gross Up'):
            with self.subTest(method=method):
                self.env.history = []
                self.env.profile.method = method
                regular = self.submitted(self.slip('JUN', 'PE-REG'))
                bonus = self.slip('JUN-13', 'PE-13')
                bonus.calculate_net_pay()
                earnings = self.amounts(bonus)
                self.assertNotIn('Basic', earnings)
                self.assertEqual(earnings[GAJI13], 10000000)
                self.assertEqual(bonus.earnings[0].additional_salary, 'AS-13')
                self.assertEqual(bonus.pph21_off_cycle, 1)
                total = monthly(20000000, 'TK/0', method)
                self.assertEqual(regular.pph21_tax_withholding + bonus.pph21_tax_withholding, float(total.withholding))
                self.assertEqual(regular.pph21_tax_allowance + bonus.pph21_tax_allowance, float(total.allowance))
                self.assertEqual(bonus.pph21_tax_rate, float(total.rate * 100))
                self.assertEqual(bonus.pph21_tax_sequence, 2)
                self.assertEqual(self.amounts(bonus, 'deductions')[TAX], bonus.pph21_tax_withholding)
                expected_net = 10000000 + bonus.pph21_tax_allowance - bonus.pph21_tax_withholding
                self.assertEqual(bonus.net_pay, expected_net)
                data = json.loads(bonus.pph21_tax_snapshot)
                self.assertEqual(data['same_period_slips'], ['JUN'])
                self.assertTrue(data['off_cycle'])
                self.assertEqual(data['payroll_entry'], 'PE-13')
                self.assertEqual(Decimal(data['result']['period_tax']), total.withholding)

    def test_off_cycle_before_regular_gives_the_same_month_total(self):
        for method in ('Gross', 'Gross Up'):
            with self.subTest(method=method):
                self.env.history = []
                self.env.profile.method = method
                bonus = self.submitted(self.slip('JUN-13', 'PE-13'))
                self.assertEqual(bonus.pph21_tax_withholding, float(monthly(10000000, 'TK/0', method).withholding))
                regular = self.slip('JUN', 'PE-REG')
                regular.calculate_net_pay()
                self.assertEqual(self.amounts(regular), {'Basic': 10000000, **(
                    {'PPh21 Tunjangan Pajak': regular.pph21_tax_allowance} if method == 'Gross Up' else {})})
                total = monthly(20000000, 'TK/0', method)
                self.assertEqual(regular.pph21_tax_withholding + bonus.pph21_tax_withholding, float(total.withholding))
                self.assertEqual((regular.pph21_tax_sequence, regular.pph21_off_cycle), (2, 0))

    def test_next_month_counts_both_slips_once(self):
        self.submitted(self.slip('JUN', 'PE-REG'))
        self.submitted(self.slip('JUN-13', 'PE-13'))
        july = self.slip('JUL', 'PE-REG', month=7)
        july.calculate_net_pay()
        data = json.loads(july.pph21_tax_snapshot)
        self.assertEqual(data['prior_slips'], ['JUN', 'JUN-13'])
        self.assertEqual(data['same_period_slips'], [])
        self.assertEqual(july.pph21_tax_withholding, float(monthly(10000000, 'TK/0', 'Gross Up').withholding))
        expected_gross = Decimal(51150895) + sum(Decimal(str(r.pph21_tax_gross)) for r in self.env.history)
        self.assertEqual(Decimal(data['prior_gross']), expected_gross)

    def test_december_off_cycle_joins_annual_reconciliation(self):
        for method in ('Gross', 'Gross Up'):
            with self.subTest(method=method):
                self.env.history = []
                self.env.profile.update(method=method, opening_through_month=11, opening_gross=110000000,
                                        opening_tax=2200000, opening_deductions=1100000, ptkp_status='K/0')
                self.env.additional_salaries = [self.additional('AS-13', GAJI13, 10000000, date(2026, 12, 20))]
                regular = self.submitted(self.slip('DEC', 'PE-REG', month=12))
                bonus = self.slip('DEC-13', 'PE-13', month=12)
                bonus.calculate_net_pay()
                self.assertEqual((regular.pph21_tax_final, bonus.pph21_tax_final), (1, 1))
                combined = final_period(20000000, 110000000, 1100000, 2200000, 'K/0', 12, method)
                self.assertEqual(bonus.pph21_tax_annual, float(combined.annual_tax))
                net = lambda s: Decimal(str(s.pph21_tax_withholding)) - Decimal(str(s.pph21_tax_refund))
                self.assertEqual(net(regular) + net(bonus), combined.withholding - combined.refund)

    def test_regular_slip_excludes_off_cycle_additional_salary(self):
        self.env.additional_salaries.append(self.additional('AS-BONUS', 'Bonus', 500000, date(2026, 6, 10), off_cycle=0))
        regular = self.slip('JUN', 'PE-REG')
        regular._pph21_is_off_cycle()
        regular.earnings = [Box(row(GAJI13, 10000000, 0), additional_salary='AS-13')]  # stale draft row
        regular.add_additional_salary_components('earnings')
        self.assertEqual([(r.salary_component, r.additional_salary) for r in regular.earnings], [('Bonus', 'AS-BONUS')])

    def test_off_cycle_additional_salary_is_paid_once(self):
        self.env.taken = {'AS-13'}
        with self.assertRaisesRegex(ValueError, 'Tidak ada Additional Salary off-cycle'):
            self.slip('JUN-13B', 'PE-13').calculate_net_pay()

    def test_off_cycle_rejects_payment_days_component_and_disabled_employee(self):
        self.env.salary_components[GAJI13] = Box(type='Earning', depends_on_payment_days=1, do_not_include_in_total=0)
        with self.assertRaisesRegex(ValueError, 'Depends on Payment Days'):
            self.slip('JUN-13', 'PE-13').calculate_net_pay()
        self.env.employee.pph21_enabled = 0
        with self.assertRaisesRegex(ValueError, 'PPh21 Enabled'):
            self.slip('JUN-13', 'PE-13').calculate_net_pay()

    def test_two_regular_slips_in_one_month_still_rejected(self):
        self.submitted(self.slip('JUN', 'PE-REG'))
        with self.assertRaisesRegex(ValueError, 'tumpang tindih'):
            self.slip('JUN-B', 'PE-REG').calculate_net_pay()
        # Different work period, same payment month: still one regular slip per month.
        other = self.slip('JUN-B', 'PE-REG', month=5)
        other.posting_date = date(2026, 6, 30)
        self.env.profile.opening_through_month = 4
        with self.assertRaisesRegex(ValueError, 'masa yang sama/lebih baru'):
            other.calculate_net_pay()

    def test_off_cycle_in_earlier_month_completes_history_but_newer_month_blocks(self):
        self.submitted(self.slip('JUN', 'PE-REG'))
        self.submitted(self.slip('JUN-13', 'PE-13'))
        self.submitted(self.slip('JUL', 'PE-REG', month=7))
        with self.assertRaisesRegex(ValueError, 'masa yang sama/lebih baru'):
            self.slip('JUN-13B', 'PE-13').calculate_net_pay()

    def test_method_change_inside_month_rejected(self):
        self.submitted(self.slip('JUN', 'PE-REG'))
        self.env.profile.method = 'Gross'
        with self.assertRaisesRegex(ValueError, 'metode yang sama'):
            self.slip('JUN-13', 'PE-13').calculate_net_pay()

    def test_unique_key_and_cancel_order_follow_sequence(self):
        regular = self.submitted(self.slip('JUN', 'PE-REG'))
        bonus = self.submitted(self.slip('JUN-13', 'PE-13'))
        self.assertNotEqual(regular.pph21_tax_key, bonus.pph21_tax_key)
        captured = []
        original = self.env.sql

        def sql(query, params, **kwargs):
            if 'pph21_tax_month>' in query:
                captured.append((query, params))
            return original(query, params, **kwargs)
        self.env.frappe.db.sql = sql
        self.env.newer = True
        with self.assertRaisesRegex(ValueError, 'masa terbaru'):
            regular.before_cancel()
        query, params = captured[-1]
        self.assertIn('IFNULL(pph21_tax_sequence, 1)>%s', query)
        self.assertEqual(params[-3:], (6, 6, 1))
        self.env.newer = False
        bonus.before_cancel()
        self.assertEqual(captured[-1][1][-1], 2)
        self.assertIsNone(bonus.pph21_tax_key)

    def test_check_existing_separates_regular_and_off_cycle(self):
        seen = []
        self.env.frappe.db.exists = lambda dt, filters: seen.append(filters) or False
        self.slip('JUN-13', 'PE-13').check_existing()
        self.slip('JUN', None).check_existing()
        self.assertEqual((seen[0]['pph21_off_cycle'], seen[0]['payroll_entry']), (1, 'PE-13'))
        self.assertEqual(seen[1]['pph21_off_cycle'], 0)
        self.assertNotIn('payroll_entry', seen[1])
        self.env.frappe.db.exists = lambda dt, filters: True
        with self.assertRaisesRegex(ValueError, 'already created'):
            self.slip('JUN', 'PE-REG').check_existing()


class OffCyclePayrollEntryTest(unittest.TestCase):
    """Employee selection and pre-submit checks of the Payroll Entry override."""

    def setUp(self):
        self.slips, self.additional, self.details = [], [], []
        self.enabled = {'EMP-1', 'EMP-2'}
        frappe = types.ModuleType('frappe')
        frappe.whitelist = lambda *a, **k: (lambda fn: fn)
        frappe.throw = lambda msg, title=None: fail(msg)
        frappe._dict = Box
        frappe.get_all = self.get_all
        utils = types.ModuleType('frappe.utils')
        utils.cint, utils.flt = (lambda v: int(v or 0)), (lambda v, p=None: float(v or 0))
        base = types.ModuleType('hrms.payroll.doctype.payroll_entry.payroll_entry')

        class NativePayrollEntry(Box):
            def get_employees_with_unmarked_attendance(self):
                return ['NATIVE']
        base.PayrollEntry = NativePayrollEntry
        base.get_salary_structure = lambda *a: ['STRUCT']
        base.get_filtered_employees = lambda structures, filters, **kw: [Box(employee=e) for e in ('EMP-1', 'EMP-2', 'EMP-3')]
        setup = types.ModuleType('frappe_hr_pph21.setup')
        setup.validate_noncash_account = lambda *a, **k: None
        engine = types.ModuleType('frappe_hr_pph21.tax.engine')
        engine.dec = Decimal
        spec = importlib.util.spec_from_file_location('payroll_entry_off_cycle_test', ROOT / 'frappe_hr_pph21/overrides/payroll_entry.py')
        modules = {'frappe': frappe, 'frappe.utils': utils, 'frappe_hr_pph21.setup': setup,
                   'frappe_hr_pph21.tax.engine': engine, 'hrms.payroll.doctype.payroll_entry.payroll_entry': base}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def match(self, record, filters):
        for key, condition in filters.items():
            value = record.get(key)
            if isinstance(condition, list):
                op, operand = condition
                ok = {'in': lambda: value in operand, '!=': lambda: value != operand, '<': lambda: value < operand,
                      'between': lambda: operand[0] <= value <= operand[1]}[op]()
            else:
                ok = value == condition
            if not ok:
                return False
        return True

    def get_all(self, dt, filters=None, fields=None, pluck=None, **kw):
        source = {'Salary Slip': self.slips, 'Additional Salary': self.additional, 'Salary Detail': self.details,
                  'Employee': [Box(name=e, pph21_enabled=int(e in self.enabled)) for e in ('EMP-1', 'EMP-2', 'EMP-3')]}[dt]
        rows = [r for r in source if self.match(r, filters or {})]
        return [r[pluck] for r in rows] if pluck else rows

    def entry(self, off_cycle):
        pe = self.module.PPh21PayrollEntry(pph21_off_cycle=off_cycle, company='PT PUP', start_date=date(2026, 6, 1),
                                           end_date=date(2026, 6, 30), salary_slip_based_on_timesheet=0,
                                           currency='IDR', payroll_frequency='Monthly')
        pe.make_filters = lambda: Box(company='PT PUP', currency='IDR', salary_slip_based_on_timesheet=0,
                                      payroll_frequency='Monthly', start_date=pe.start_date, end_date=pe.end_date)
        pe.update_employees_with_withheld_salaries = lambda: None
        return pe

    def add_bonus(self, name, employee, day=date(2026, 6, 20), **extra):
        self.additional.append(Box(dict(name=name, employee=employee, docstatus=1, disabled=0, is_recurring=0,
                                        pph21_off_cycle=1, payroll_date=day), **extra))

    def test_regular_run_ignores_submitted_off_cycle_slips(self):
        self.slips = [Box(employee='EMP-1', docstatus=1, pph21_off_cycle=1, start_date=date(2026, 6, 1), end_date=date(2026, 6, 30)),
                      Box(employee='EMP-2', docstatus=1, pph21_off_cycle=0, start_date=date(2026, 6, 1), end_date=date(2026, 6, 30))]
        pe = self.entry(0)
        self.assertEqual(pe.fill_employee_details(), ['NATIVE'])
        self.assertEqual([r.employee for r in pe.employees], ['EMP-1', 'EMP-3'])

    def test_off_cycle_run_selects_pph21_employees_with_unpaid_off_cycle_additional_salary(self):
        self.slips = [Box(employee=e, docstatus=1, pph21_off_cycle=0, start_date=date(2026, 6, 1), end_date=date(2026, 6, 30))
                      for e in ('EMP-1', 'EMP-2', 'EMP-3')]
        self.add_bonus('AS-1', 'EMP-1')
        self.add_bonus('AS-2', 'EMP-2')
        self.add_bonus('AS-3', 'EMP-3')  # not PPh21 Enabled
        self.add_bonus('AS-OUT', 'EMP-2', day=date(2026, 7, 1))
        self.details = [Box(additional_salary='AS-2', parenttype='Salary Slip', docstatus=1)]
        pe = self.entry(1)
        self.assertIsNone(pe.fill_employee_details())  # attendance irrelevant off-cycle
        self.assertEqual([r.employee for r in pe.employees], ['EMP-1'])
        pe.validate_existing_salary_slips()
        pe.employees.append(Box(employee='EMP-2'))
        with self.assertRaisesRegex(ValueError, 'EMP-2'):
            pe.validate_existing_salary_slips()

    def test_off_cycle_without_candidates_explains_why(self):
        with self.assertRaisesRegex(ValueError, 'off-cycle yang belum dibayar'):
            self.entry(1).fill_employee_details()

    def test_regular_submit_check_ignores_off_cycle_but_blocks_regular_duplicate(self):
        june = dict(start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), docstatus=1)
        self.slips = [Box(june, employee='EMP-1', name='SS-13', pph21_off_cycle=1)]
        pe = self.entry(0)
        pe.employees = [Box(employee='EMP-1')]
        pe.validate_existing_salary_slips()
        self.slips.append(Box(june, employee='EMP-1', name='SS-REG', pph21_off_cycle=0))
        with self.assertRaisesRegex(ValueError, 'SS-REG'):
            pe.validate_existing_salary_slips()


if __name__ == '__main__':
    unittest.main()
