"""Koreksi Payroll Entry: cancel + amend + salin slip dalam satu transaksi.

Orkestrasi diuji dengan dokumen tiruan; perhitungan slip/PPh21 sendiri diuji pada
test_v15_adapter dan test_off_cycle. Integrasi bench (rollback DB nyata) tetap UAT.
"""
import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TAX, ALLOW = 'PPh21 Potongan Pajak', 'PPh21 Tunjangan Pajak'


class PermissionError_(Exception):
    pass


class Box(dict):
    def __getattr__(self, key):
        if key.startswith('__') and key.endswith('__'):
            raise AttributeError(key)
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value

    def set(self, key, value):
        self[key] = value


def getdate(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def fail(message, *args, **kwargs):
    raise ValueError(message)


class Doc(Box):
    """Dokumen tiruan yang mencatat setiap aksi ke log bersama."""
    world = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setdefault('flags', Box())

    def update(self, values=None, **kw):
        dict.update(self, values or {}, **kw)

    def _log(self, action):
        self.world.events.append((action, self.doctype, self.name))

    def insert(self):
        if self.doctype == 'Salary Slip':
            if self.employee in self.world.insert_errors:
                raise ValueError(self.world.insert_errors[self.employee])
            self.name = self.world.next_name(self)
            # Simulasi validate: slip kosong ditarik dari struktur, AS dimasukkan ulang,
            # PPh21 dihitung dengan masa baru.
            if not self.earnings:
                self.earnings.append(Box(salary_component='Basic', amount=5000000))
            for additional in self.world.additional.get(self.employee, []):
                self.earnings.append(Box(salary_component=additional[0], amount=additional[1], additional_salary=additional[2]))
            self.deductions.append(Box(salary_component=TAX, amount=self.world.tax.get(self.employee, 100)))
            self.gross_pay = sum(r.amount for r in self.earnings)
            self.total_deduction = sum(r.amount for r in self.deductions)
            self.net_pay = self.gross_pay - self.total_deduction
            self.pph21_tax_month = getdate(self.posting_date).month
            self.pph21_tax_year = getdate(self.posting_date).year
            self.pph21_tax_withholding = self.world.tax.get(self.employee, 100)
        else:
            self.name = (self.amended_from + '-1') if self.amended_from else 'PE-NEW'
            self.flags_at_insert = dict(self.flags)
        self.world.store[(self.doctype, self.name)] = self
        self._log('insert')
        return self

    def submit(self):
        self.docstatus = 1
        self._log('submit')
        if self.doctype == 'Payroll Entry':
            self.create_salary_slips()

    def create_salary_slips(self):
        if self.flags.get('pph21_correction'):
            return
        self._log('native-create-slips')

    def _cancel(self):
        assert self.flags.get('pph21_correction'), 'cancel tanpa flag koreksi'
        for key, slip in list(self.world.store.items()):
            if key[0] == 'Salary Slip' and slip.payroll_entry == self.name and slip.docstatus == 1:
                slip.docstatus = 2
                slip._log('cancel')
        self.docstatus = 2
        self._log('cancel')

    def add_comment(self, kind, text):
        self.world.comments.append((self.name, text))

    def db_set(self, values, value=None):
        values = values if isinstance(values, dict) else {values: value}
        dict.update(self, values)

    def make_accrual_jv_entry(self, slips):
        self._log('accrual')
        self.world.accrual = [s.name for s in slips]


class Profile(Doc):
    def save(self):
        used = [s for (dt, _), s in self.world.store.items() if dt == 'Salary Slip'
                and s.docstatus == 1 and s.pph21_tax_profile == self.name]
        if used:
            raise ValueError('Profil sudah digunakan pada slip submitted.')
        if self.employee == 'EMP-BAD':
            raise ValueError('Tahun/bulan saldo awal tidak sesuai tanggal mulai bekerja.')
        source = next(p for p in self.world.profiles if p['name'] == self.name)
        source['opening_through_month'] = self.opening_through_month
        self._log('save')


class World:
    def __init__(self):
        self.store, self.events, self.comments = {}, [], []
        self.additional, self.tax, self.blocked, self.denied = {}, {}, {}, set()
        self.accrual = None
        self.counter = 0
        self.pph21_enabled = {'EMP-1', 'EMP-2'}
        self.other_slips, self.joined = [], {}
        self.assignments = [dict(employee=e, salary_structure='Struktur Kantor', from_date=date(2026, 1, 1))
                            for e in ('EMP-1', 'EMP-2', 'EMP-3')]
        self.insert_errors = {}
        self.profiles = [dict(name=f'{e}-2026', employee=e, tax_year=2026, opening_through_month=0)
                         for e in ('EMP-1', 'EMP-2')]

    def next_name(self, slip):
        if slip.amended_from:
            return slip.amended_from + '-1'
        self.counter += 1
        return f'SS-NEW-{self.counter}'


class CorrectionTest(unittest.TestCase):
    def setUp(self):
        self.world = world = World()
        Doc.world = world
        frappe = types.ModuleType('frappe')
        frappe.throw = fail
        frappe.PermissionError = PermissionError_
        frappe.whitelist = lambda *a, **k: (lambda fn: fn)
        frappe.session = Box(user='hr@pup')
        frappe.flags = Box()
        frappe.get_meta = lambda dt: Box(has_field=lambda f: f != 'bank_account',
                                         get_field=lambda f: Box(label=f.title(), fieldtype='Date' if 'date' in f else 'Link',
                                                                 options=None, reqd=0))
        frappe.has_permission = lambda dt, ptype, doc=None: (dt, ptype) not in world.denied
        frappe.get_doc = self.get_doc
        frappe.copy_doc = self.copy_doc
        frappe.get_all = self.get_all
        frappe.db = Box(sql=self.sql, get_value=lambda dt, name, field: world.joined.get(name, date(2020, 1, 1)))
        utils = types.ModuleType('frappe.utils')
        utils.cint = lambda v: int(v or 0)
        utils.flt = lambda v, p=None: round(float(v or 0), p) if p is not None else float(v or 0)
        utils.getdate = getdate
        utils.now_datetime = lambda: '2026-12-10 17:00:00'
        utils.strip_html = lambda s: s
        html = types.ModuleType('frappe.utils.html_utils')
        html.escape_html = lambda s: str(s).replace('<', '&lt;')
        setup = types.ModuleType('frappe_hr_pph21.setup')
        setup.component_role = lambda name: name if name in (TAX, ALLOW) else None
        setup.is_tax_component = lambda name: False
        modules = {'frappe': frappe, 'frappe.utils': utils, 'frappe.utils.html_utils': html,
                   'frappe_hr_pph21.setup': setup}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location('payroll_correction_test', ROOT / 'frappe_hr_pph21/payroll_correction.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.frappe = frappe
        self.fixture()

    # --- dunia tiruan -------------------------------------------------------
    def fixture(self):
        pe = Doc(doctype='Payroll Entry', name='PE-001', docstatus=1, status='Submitted', company='PT PUP',
                 posting_date=date(2026, 12, 25), start_date=date(2026, 11, 1), end_date=date(2026, 11, 30),
                 payroll_frequency='Monthly', currency='IDR', exchange_rate=1, salary_slip_based_on_timesheet=0,
                 cost_center='Main', payroll_payable_account='Payroll Payable', payment_account='Bank',
                 project=None, employees=[Box(employee='EMP-1'), Box(employee='EMP-2'), Box(employee='EMP-3')])
        self.world.store[('Payroll Entry', 'PE-001')] = pe
        snapshot = json.dumps({'generated_components': {'a': ALLOW, 'w': TAX}})
        for employee, docstatus in (('EMP-1', 1), ('EMP-2', 0)):
            slip = Doc(doctype='Salary Slip', name=f'SS-{employee}', employee=employee, employee_name=employee.title(),
                       docstatus=docstatus, payroll_entry='PE-001', company='PT PUP', posting_date=pe.posting_date,
                       start_date=pe.start_date, end_date=pe.end_date, payroll_frequency='Monthly', currency='IDR',
                       exchange_rate=1, journal_entry='JV-1' if docstatus else None, status='Submitted',
                       salary_structure='Struktur Kantor',
                       pph21_tax_profile='PROF-' + employee, pph21_tax_year=2026, pph21_tax_month=12,
                       pph21_tax_sequence=1, pph21_tax_withholding=500, pph21_tax_snapshot=snapshot,
                       gross_pay=13500000, total_deduction=500, net_pay=13499500,
                       earnings=[Box(salary_component='Basic', amount=10000000),
                                 Box(salary_component='Lembur Manual', amount=1250000),
                                 Box(salary_component='Bonus', amount=2250000, additional_salary='AS-OLD')],
                       deductions=[Box(salary_component='Potongan Koperasi', amount=0),
                                   Box(salary_component=TAX, amount=500)])
            self.world.store[('Salary Slip', slip.name)] = slip
        self.world.additional = {'EMP-1': [('Bonus', 2250000, 'AS-OLD')]}

    def get_doc(self, doctype, name=None, for_update=False):
        if isinstance(doctype, dict):
            values = dict(doctype)
            values.setdefault('earnings', [])
            values.setdefault('deductions', [])
            return Doc(values)
        if doctype == 'PPh21 Employee Tax Profile':
            source = next(p for p in self.world.profiles if p['name'] == name)
            return Profile(source, doctype=doctype)
        return self.world.store[(doctype, name)]

    def copy_doc(self, doc, ignore_no_copy=True):
        self.assertFalse(ignore_no_copy)
        new = Doc(copy.deepcopy({k: v for k, v in doc.items() if k != 'flags'}))
        for field in ('name', 'amended_from', 'pph21_correction_reason', 'pph21_correction_log', 'pph21_tax_snapshot',
                      'pph21_tax_withholding', 'pph21_tax_month', 'pph21_tax_year', 'pph21_tax_profile'):
            new.pop(field, None)
        return new

    def get_all(self, doctype, filters=None, fields=None, pluck=None, **kw):
        if doctype == 'Salary Slip' and 'pph21_tax_profile' in filters:
            return [Box(r) for r in self.world.other_slips if r['pph21_tax_profile'] in filters['pph21_tax_profile'][1]]
        if doctype == 'Salary Slip':
            rows = [Box(s) for (dt, _), s in self.world.store.items() if dt == doctype
                    and s.payroll_entry == filters['payroll_entry'] and s.docstatus < 2]
            return sorted(rows, key=lambda r: r.name)
        if doctype == 'Journal Entry Account':
            return ['JV-1'] if filters['reference_name'] == 'PE-001' else []
        if doctype == 'Journal Entry':
            return [Box(name='JV-1', voucher_type='Journal Entry', total_debit=10)]
        if doctype == 'Employee' and fields:
            return [Box(name=e, employee_name=e.title(), date_of_joining=self.world.joined.get(e, date(2020, 1, 1)))
                    for e in filters['name'][1]]
        if doctype == 'Salary Structure Assignment':
            return [Box(a) for a in self.world.assignments if a['employee'] in filters['employee'][1]
                    and a['from_date'] <= filters['from_date'][1]]
        if doctype == 'Employee':
            return [e for e in filters['name'][1] if e in self.world.pph21_enabled]
        if doctype == 'PPh21 Employee Tax Profile':
            return [Box(p) for p in self.world.profiles if p['employee'] in filters['employee'][1]
                    and p['tax_year'] == filters['tax_year']]
        raise AssertionError(doctype)

    def sql(self, query, values, pluck=False):
        return self.world.blocked.get(values[0], [])

    # --- tes ----------------------------------------------------------------
    def test_only_payroll_entry_fields_can_change_and_a_change_is_required(self):
        pe = self.world.store[('Payroll Entry', 'PE-001')]
        fields = self.module.editable_fields()
        self.assertNotIn('bank_account', fields)  # field yang tidak ada di meta tidak ditawarkan
        changed = self.module.changed_values(pe, json.dumps({'posting_date': '2026-11-25', 'start_date': '2026-11-01',
                                                             'cost_center': ' Main '}), fields)
        self.assertEqual(changed, {'posting_date': date(2026, 11, 25)})
        with self.assertRaisesRegex(ValueError, 'Tidak ada perubahan'):
            self.module.changed_values(pe, {'posting_date': '2026-12-25', 'project': ''}, fields)
        with self.assertRaisesRegex(ValueError, 'employees'):
            self.module.changed_values(pe, {'posting_date': '2026-11-25', 'employees': []}, fields)
        with self.assertRaisesRegex(ValueError, 'End Date'):
            self.module.changed_values(pe, {'end_date': '2026-10-31'}, fields)
        with self.assertRaisesRegex(ValueError, 'wajib'):
            self.module.changed_values(pe, {'posting_date': ''}, fields)

    def test_copied_slip_keeps_manual_rows_and_refreshes_additional_salary_and_tax(self):
        old = self.world.store[('Salary Slip', 'SS-EMP-1')]
        entry = Doc(name='PE-001-1', company='PT PUP', posting_date=date(2026, 11, 25), start_date=date(2026, 11, 1),
                    end_date=date(2026, 11, 30), payroll_frequency='Monthly', currency='IDR', exchange_rate=1)
        slip = self.module.corrected_slip(old, entry)
        self.assertEqual([r.salary_component for r in slip.earnings], ['Basic', 'Lembur Manual'])
        self.assertEqual(slip.earnings[1].amount, 1250000)
        self.assertEqual([r.salary_component for r in slip.deductions], ['Potongan Koperasi'])
        self.assertEqual((slip.amended_from, slip.payroll_entry, slip.posting_date, slip.docstatus),
                         ('SS-EMP-1', 'PE-001-1', date(2026, 11, 25), 0))
        self.assertIsNone(slip.journal_entry)
        self.assertEqual(len(old.earnings), 3)  # slip lama tidak diubah
        draft = self.module.corrected_slip(self.world.store[('Salary Slip', 'SS-EMP-2')], entry)
        self.assertIsNone(draft.amended_from)  # draft lama dihapus HRMS; tidak ada Amended From

    def test_correction_cancels_amends_and_copies_slips_as_drafts(self):
        result = self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Posting date salah ketik')
        events = self.world.events
        self.assertEqual(events.index(('cancel', 'Payroll Entry', 'PE-001')) < events.index(('insert', 'Payroll Entry', 'PE-001-1')), True)
        self.assertNotIn(('native-create-slips', 'Payroll Entry', 'PE-001-1'), events)
        new = self.world.store[('Payroll Entry', 'PE-001-1')]
        self.assertEqual((new.amended_from, new.posting_date, new.docstatus), ('PE-001', date(2026, 11, 25), 1))
        self.assertEqual((new.cost_center, len(new.employees)), ('Main', 3))
        self.assertTrue(new.flags_at_insert['pph21_correction'])
        self.assertEqual(new.pph21_correction_reason, 'Posting date salah ketik')
        self.assertEqual(self.world.store[('Salary Slip', 'SS-EMP-1')].docstatus, 2)  # tetap ada, Cancelled
        copied = self.world.store[('Salary Slip', 'SS-EMP-1-1')]
        self.assertEqual(copied.docstatus, 0)
        self.assertEqual({r.salary_component: r.amount for r in copied.earnings},
                         {'Basic': 10000000, 'Lembur Manual': 1250000, 'Bonus': 2250000})
        self.assertEqual(copied.pph21_tax_month, 11)
        self.assertIn(('insert', 'Salary Slip', 'SS-NEW-2'), events)  # EMP-3 tanpa slip lama: slip baru standar
        self.assertEqual(result['slips'], 3)
        self.assertFalse(result['submitted'])
        self.assertIsNone(self.world.accrual)
        self.assertEqual((new.salary_slips_created, new.salary_slips_submitted), (1, 0))
        log = json.loads(new.pph21_correction_log)
        self.assertEqual(log['changed_fields'], {'posting_date': ['2026-12-25', '2026-11-25']})
        first = log['slips'][0]
        self.assertEqual((first['old']['tax_month'], first['new']['tax_month']), (12, 11))
        self.assertEqual(first['component_changes'], [])  # nilai non-pajak sama persis
        self.assertIsNone(log['slips'][2]['old'])
        self.assertTrue(any('PE-001-1' in text for name, text in self.world.comments if name == 'PE-001'))

    def test_optional_submit_posts_accrual_for_all_new_slips(self):
        result = self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Salah masa pajak', submit_slips=1)
        self.assertTrue(result['submitted'])
        self.assertEqual(self.world.accrual, ['SS-EMP-1-1', 'SS-NEW-1', 'SS-NEW-2'])
        new = self.world.store[('Payroll Entry', 'PE-001-1')]
        self.assertEqual(new.salary_slips_submitted, 1)
        self.assertFalse(self.frappe.flags.via_payroll_entry)

    def test_component_differences_are_reported(self):
        self.world.additional = {}  # Additional Salary tidak lagi dalam periode baru
        self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Ubah periode')
        log = json.loads(self.world.store[('Payroll Entry', 'PE-001-1')].pph21_correction_log)
        self.assertEqual(log['slips'][0]['component_changes'],
                         [{'table': 'earnings', 'component': 'Bonus', 'old': 2250000.0, 'new': 0.0}])

    def test_blocked_or_unauthorised_correction_changes_nothing(self):
        self.world.blocked['EMP-1'] = ['SS-DES']
        with self.assertRaisesRegex(ValueError, 'SS-DES'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Salah tanggal')
        self.world.blocked = {}
        self.world.denied.add(('Salary Slip', 'cancel'))
        with self.assertRaisesRegex(ValueError, r'Salary Slip \(cancel\)'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Salah tanggal')
        self.world.denied = set()
        with self.assertRaisesRegex(ValueError, 'alasan'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, '  ')
        self.world.store[('Payroll Entry', 'PE-001')].status = 'Queued'
        with self.assertRaisesRegex(ValueError, 'Queued'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-25'}, 'Salah tanggal')
        self.assertEqual(self.world.events, [])

    def test_new_posting_date_inside_opening_balance_or_without_profile_is_rejected_before_cancel(self):
        self.world.profiles[0]['opening_through_month'] = 11
        queued = []
        self.frappe.enqueue = lambda method, **kw: queued.append(method)
        self.module.ASYNC_THRESHOLD = 1
        with self.assertRaisesRegex(ValueError, r'masa pajak 11/2026.*EMP-1 \(EMP-1-2026, saldo awal s.d. bulan 11\)'):
            self.module.correct_payroll_entry('PE-001', {'posting_date': '2026-11-28'}, 'Salah tanggal', 0)
        with self.assertRaisesRegex(ValueError, 'saldo awal'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-28'}, 'Salah tanggal')
        self.assertEqual((queued, self.world.events), ([], []))
        # Desember tetap boleh; tahun 2027 tanpa profil ditolak.
        self.module.check_tax_profiles(self.world.store[('Payroll Entry', 'PE-001')], {'posting_date': date(2026, 12, 28)})
        with self.assertRaisesRegex(ValueError, 'tahun 2027 untuk: EMP-1, EMP-2'):
            self.module.check_tax_profiles(self.world.store[('Payroll Entry', 'PE-001')], {'posting_date': date(2027, 1, 5)})
        # Hanya periode berubah: profil tidak diperiksa.
        self.module.check_tax_profiles(self.world.store[('Payroll Entry', 'PE-001')], {'start_date': date(2026, 11, 2)})

    def test_opening_balance_can_be_moved_back_inside_the_same_correction(self):
        for p in self.world.profiles:
            p.update(opening_through_month=11, opening_gross=100, opening_tax=1)
        self.world.profiles[1].update(opening_gross=0, opening_tax=0)
        self.world.joined['EMP-2'] = date(2026, 11, 3)  # masuk November, tanpa saldo awal
        self.world.denied.add(('PPh21 Employee Tax Profile', 'write'))
        with self.assertRaisesRegex(ValueError, 'Tax Profile \\(write\\)'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal', adjust_opening=1)
        self.world.denied = set()
        self.world.other_slips = [dict(name='SS-OTHER', pph21_tax_profile='EMP-1-2026')]
        with self.assertRaisesRegex(ValueError, 'SS-OTHER'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal', adjust_opening=1)
        self.assertEqual(self.world.events, [])
        self.world.other_slips = []
        result = self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal', adjust_opening=1)
        events = self.world.events
        # Profil disimpan setelah slip lama di-cancel dan sebelum slip baru dibuat.
        save = events.index(('save', 'PPh21 Employee Tax Profile', 'EMP-1-2026'))
        self.assertLess(events.index(('cancel', 'Salary Slip', 'SS-EMP-1')), save)
        self.assertLess(save, events.index(('insert', 'Salary Slip', 'SS-EMP-1-1')))
        self.assertEqual([p['opening_through_month'] for p in self.world.profiles], [10, 0])
        self.assertEqual(result['opening_adjustments'], 2)
        log = json.loads(self.world.store[('Payroll Entry', 'PE-001-1')].pph21_correction_log)
        self.assertEqual(log['opening_adjustments'], [
            {'profile': 'EMP-1-2026', 'employee': 'EMP-1', 'old': 11, 'new': 10},
            {'profile': 'EMP-2-2026', 'employee': 'EMP-2', 'old': 11, 'new': 0}])
        self.assertTrue(any('11 → 10' in text for name, text in self.world.comments if name == 'EMP-1-2026'))

    def test_opening_adjustment_failure_names_the_profile(self):
        self.world.profiles.append(dict(name='EMP-BAD-2026', employee='EMP-BAD', tax_year=2026, opening_through_month=11))
        self.world.pph21_enabled.add('EMP-BAD')
        self.world.assignments.append(dict(employee='EMP-BAD', salary_structure='Struktur Kantor', from_date=date(2026, 1, 1)))
        self.world.store[('Payroll Entry', 'PE-001')].employees.append(Box(employee='EMP-BAD'))
        with self.assertRaisesRegex(ValueError, 'Profil EMP-BAD-2026 \\(EMP-BAD\\).*bulan 10.*tanggal mulai bekerja'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal', adjust_opening=1)

    def test_missing_structure_assignment_is_reported_for_everyone_before_cancel(self):
        self.world.assignments[0].update(from_date=date(2026, 11, 2))  # EMP-1: mulai setelah awal periode
        self.world.assignments[1].update(salary_structure='Struktur Baru')  # EMP-2: struktur diganti
        self.world.assignments.pop()  # EMP-3 (tanpa slip lama): tidak ada assignment
        self.module.ASYNC_THRESHOLD = 1
        self.frappe.enqueue = lambda *a, **k: self.fail('tidak boleh diantrikan')
        pattern = (r'3 pegawai.*EMP-1.*Struktur Kantor berlaku sejak 2026-11-01.*Struktur Kantor \(dari 2026-11-02\)'
                   r'.*EMP-2.*Struktur Baru.*EMP-3.*tidak ada assignment')
        with self.assertRaisesRegex(ValueError, pattern):
            self.module.correct_payroll_entry('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal', 0)
        with self.assertRaisesRegex(ValueError, 'EMP-2'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal')
        self.assertEqual(self.world.events, [])
        # Pegawai yang masuk di tengah periode cukup punya assignment sejak tanggal masuk.
        self.world.assignments = [dict(employee=e, salary_structure='Struktur Kantor', from_date=date(2026, 11, 10))
                                  for e in ('EMP-1', 'EMP-2', 'EMP-3')]
        self.world.joined = {e: date(2026, 11, 10) for e in ('EMP-1', 'EMP-2', 'EMP-3')}
        self.module.check_structure_assignments(self.world.store[('Payroll Entry', 'PE-001')], {}, [
            Box(employee='EMP-1', salary_structure='Struktur Kantor')])

    def test_every_failing_slip_is_listed_and_nothing_is_kept(self):
        self.world.insert_errors = {'EMP-1': 'Error A', 'EMP-3': 'Error <b>C</b>'}
        with self.assertRaisesRegex(ValueError, r'2 pegawai gagal.*\(EMP-1\): Error A.*\(EMP-3\): Error <b>C</b>'):
            self.module.apply_correction('PE-001', {'posting_date': '2026-11-27'}, 'Salah tanggal')
        self.assertIn(('insert', 'Salary Slip', 'SS-NEW-1'), self.world.events)  # EMP-2 tetap dicoba

    def test_large_payroll_is_queued_once_with_serialisable_values(self):
        queued = []
        self.frappe.enqueue = lambda method, **kw: queued.append((method, kw))
        self.module.ASYNC_THRESHOLD = 1
        result = self.module.correct_payroll_entry('PE-001', {'posting_date': '2026-11-25'}, 'Salah tanggal', 1)
        self.assertEqual(result, {'queued': True, 'payroll_entry': 'PE-001', 'slips': 3})
        method, kw = queued[0]
        self.assertEqual(method, 'frappe_hr_pph21.payroll_correction.run_correction')
        self.assertEqual((kw['job_id'], kw['deduplicate'], kw['values']),
                         ('pph21-payroll-correction::PE-001', True, {'posting_date': '2026-11-25'}))
        self.assertEqual(self.world.events, [])

    def test_context_lists_journals_slips_and_blockers(self):
        self.world.store[('Payroll Entry', 'PE-001')].check_permission = lambda p: None
        self.world.blocked['EMP-1'] = ['SS-DES']
        ctx = self.module.get_correction_context('PE-001')
        self.assertEqual((ctx['slips'], ctx['submitted_slips'], ctx['draft_slips']), (2, 1, 1))
        self.assertEqual(ctx['journals'][0]['name'], 'JV-1')
        self.assertEqual(ctx['blocked'][0]['newer'], ['SS-DES'])
        self.assertEqual([f['fieldname'] for f in ctx['fields']][:3], ['posting_date', 'start_date', 'end_date'])


class PayrollEntryOverrideTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        frappe = types.ModuleType('frappe')
        frappe.whitelist = lambda *a, **k: (lambda fn: fn)
        frappe.throw = fail
        frappe.get_doc = lambda dt, name: Box(cancel=lambda: self.calls.append(('cancel', name)))
        frappe.delete_doc = lambda dt, name: self.calls.append(('delete', name))
        utils = types.ModuleType('frappe.utils')
        utils.cint, utils.flt = (lambda v: int(v or 0)), (lambda v, p=None: float(v or 0))
        base = types.ModuleType('hrms.payroll.doctype.payroll_entry.payroll_entry')
        calls = self.calls

        class NativePayrollEntry(Box):
            def create_salary_slips(self):
                calls.append(('native-create', None))

            def delete_linked_salary_slips(self):
                calls.append(('native-delete', None))

            def get_linked_salary_slips(self):
                return [Box(name='SS-1', docstatus=1), Box(name='SS-2', docstatus=0), Box(name='SS-3', docstatus=2)]
        base.PayrollEntry = NativePayrollEntry
        setup = types.ModuleType('frappe_hr_pph21.setup')
        setup.validate_noncash_account = lambda *a, **k: None
        engine = types.ModuleType('frappe_hr_pph21.tax.engine')
        engine.dec = Decimal
        modules = {'frappe': frappe, 'frappe.utils': utils, 'frappe_hr_pph21.setup': setup,
                   'frappe_hr_pph21.tax.engine': engine, 'hrms.payroll.doctype.payroll_entry.payroll_entry': base}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location('payroll_entry_correction_test', ROOT / 'frappe_hr_pph21/overrides/payroll_entry.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_native_behaviour_without_correction_flag(self):
        pe = self.module.PPh21PayrollEntry(flags=Box())
        pe.create_salary_slips()
        pe.delete_linked_salary_slips()
        self.assertEqual(self.calls, [('native-create', None), ('native-delete', None)])

    def test_correction_keeps_submitted_slips_cancelled_and_skips_native_creation(self):
        pe = self.module.PPh21PayrollEntry(flags=Box(pph21_correction=True))
        self.assertIsNone(pe.create_salary_slips())
        pe.delete_linked_salary_slips()
        self.assertEqual(self.calls, [('cancel', 'SS-1'), ('delete', 'SS-2')])


if __name__ == '__main__':
    unittest.main()
