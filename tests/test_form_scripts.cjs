const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const base = path.join(__dirname, '../frappe_hr_pph21/frappe_hr_pph21/doctype');
function harness(slug) {
  const handlers = {}, locals = {}, pending = [];
  const frappe = {
    ui: { form: { on: (dt, obj) => handlers[dt] = obj } },
    datetime: { get_today: () => '2026-09-23' },
    call: () => new Promise(resolve => pending.push(resolve)),
    model: { set_value: async (dt, name, values) => Object.assign(locals[dt][name], values) },
  };
  vm.runInNewContext(fs.readFileSync(path.join(base, slug, slug + '.js'), 'utf8'), { frappe, locals, __: x => x });
  return { handlers, locals, pending };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
test('Settings configures component lookup without account queries', () => {
  const {handlers} = harness('pph21_settings'), queries = {};
  handlers['PPh21 Settings'].setup({set_query:(f,a,b)=>queries[f]=b||a});
  assert.deepEqual(Object.keys(queries),['allowance_component','withholding_component','refund_component','salary_component']);
  assert.equal(queries.allowance_component().filters.is_tax_applicable,1);
  assert.equal(queries.withholding_component().filters.type,'Deduction');
  assert.equal(queries.refund_component().filters.is_tax_applicable,0);
  assert.equal(queries.salary_component().query,'frappe_hr_pph21.queries.salary_component_query');
});
test('bulk new rows inherit defaults without overwriting existing rows', async () => {
  const h = harness('bulk_pph21_employee_tax_profile');
  const dt='Bulk PPh21 Employee Tax Profile Row';
  h.locals[dt]={r:{}};
  h.handlers[dt].employees_add({doc:{default_fiscal_year:'FY-2025',default_method:'Gross'}},dt,'r');
  await tick();
  assert.equal(h.locals[dt].r.fiscal_year,'FY-2025');
  assert.equal(h.locals[dt].r.method,'Gross');
});
test('bulk employee changes clear stale identity and load defaults', async () => {
  const h=harness('bulk_pph21_employee_tax_profile');
  const dt='Bulk PPh21 Employee Tax Profile Row';
  h.locals[dt]={r:{employee:'A',company:'Old',tax_id:'old-id',ptkp_status:'K/3',pph21_settings:'Old setting'}};
  const action=h.handlers[dt].employee({},dt,'r'); await tick();
  assert.equal(h.locals[dt].r.tax_id,'');
  assert.equal(h.locals[dt].r.pph21_settings,null);
  h.pending[0]({message:{company:'Company A',employee_name:'Alice',ptkp_status:'TK/0'}});
  await action;
  assert.equal(h.locals[dt].r.company,'Company A');
  assert.equal(h.locals[dt].r.ptkp_status,'TK/0');
});
test('late employee lookup cannot overwrite a different employee', async () => {
  const h=harness('bulk_pph21_employee_tax_profile');
  const dt='Bulk PPh21 Employee Tax Profile Row';
  h.locals[dt]={r:{employee:'A'}};
  const a=h.handlers[dt].employee({},dt,'r'); await tick();
  h.locals[dt].r.employee='B';
  const b=h.handlers[dt].employee({},dt,'r'); await tick();
  h.pending[1]({message:{company:'B Co',employee_name:'Bob',ptkp_status:'K/1'}}); await b;
  h.pending[0]({message:{company:'A Co',employee_name:'Alice',ptkp_status:'TK/0'}}); await a;
  assert.equal(h.locals[dt].r.company,'B Co');
  assert.equal(h.locals[dt].r.ptkp_status,'K/1');
});
test('manual PTKP selected during lookup is preserved', async () => {
  const h=harness('bulk_pph21_employee_tax_profile');
  const dt='Bulk PPh21 Employee Tax Profile Row'; h.locals[dt]={r:{employee:'A'}};
  const a=h.handlers[dt].employee({},dt,'r'); await tick();
  h.locals[dt].r.ptkp_status='TK/2';
  h.pending[0]({message:{company:'A',employee_name:'Alice',ptkp_status:'TK/0'}}); await a;
  assert.equal(h.locals[dt].r.ptkp_status,'TK/2');
});
test('individual profile loads Employee defaults and resets previous identity', async () => {
  const h=harness('pph21_employee_tax_profile');
  const frm={doc:{employee:'A',tax_id:'old',ptkp_status:'K/3'},set_value:async (key,val)=> {
    if (typeof key==='object') Object.assign(frm.doc,key); else frm.doc[key]=val;
  }};
  const handler=h.handlers['PPh21 Employee Tax Profile'];
  const a=handler.employee(frm); await tick();
  h.pending[0]({message:{company:'A Co',employee_name:'Alice',ptkp_status:'TK/0'}}); await a;
  await handler.ptkp_status(frm);
  assert.equal(frm.doc.company,'A Co');
  assert.equal(frm.doc.tax_id,'');
  assert.equal(frm.doc.ter_category,'A');
});
test('Fiscal Year links use master records on individual and bulk forms', () => {
  for (const [slug,doctype,expected] of [
    ['pph21_employee_tax_profile','PPh21 Employee Tax Profile',['fiscal_year']],
    ['bulk_pph21_employee_tax_profile','Bulk PPh21 Employee Tax Profile',['default_fiscal_year','fiscal_year']],
  ]) {
    const h=harness(slug), queries={};
    h.handlers[doctype].setup({set_query:(name,a,b)=>queries[name]=b||a});
    for (const name of expected) assert.equal(queries[name]().filters.disabled,0);
  }
});

test('settings links follow employee company on individual and bulk profiles', async () => {
  const h=harness('pph21_employee_tax_profile'), queries={};
  const frm={doc:{company:'A'},set_query:(field,a,b)=>queries[field]=b||a};
  h.handlers['PPh21 Employee Tax Profile'].setup(frm);
  assert.equal(queries.pph21_settings().filters.company,'A');
  assert.equal(queries.pph21_settings().filters.enabled,1);
  frm.doc.company='B';assert.equal(queries.pph21_settings().filters.company,'B');
  const bulk=harness('bulk_pph21_employee_tax_profile'), bq={},dt='Bulk PPh21 Employee Tax Profile Row';
  bulk.locals[dt]={one:{company:'A'},two:{company:'B'}};
  bulk.handlers['Bulk PPh21 Employee Tax Profile'].setup({set_query:(field,a,b)=>bq[field]=b||a});
  assert.equal(bq.pph21_settings({},dt,'one').filters.company,'A');
  assert.equal(bq.pph21_settings({},dt,'two').filters.company,'B');
});

test('Settings and tax mapping have no Account selectors', () => {
  for (const slug of ['pph21_settings','pph21_component_tax_mapping']) {
    const meta=JSON.parse(fs.readFileSync(path.join(base,slug,slug+'.json'),'utf8'));
    assert.equal(meta.fields.some(f=>f.fieldtype==='Link' && f.options==='Account'),false);
  }
});

test('legacy noncash pair is hidden and read only', () => {
  const meta=JSON.parse(fs.readFileSync(path.join(base,'pph21_component_tax_mapping/pph21_component_tax_mapping.json'),'utf8'));
  const field=meta.fields.find(f=>f.fieldname==='noncash_offset_component');
  assert.equal(field.read_only,1);
  assert.equal(field.hidden,1);
  assert.equal(field.options,'Salary Component');
});


test('three tax roles are required editable reusable Salary Component links', () => {
  const meta=JSON.parse(fs.readFileSync(path.join(base,'pph21_settings/pph21_settings.json'),'utf8'));
  for (const name of ['allowance_component','withholding_component','refund_component']) {
    const field=meta.fields.find(f=>f.fieldname===name);
    assert.ok(!field.read_only);
    assert.ok(!field.no_copy);
    assert.equal(field.reqd,1);
    assert.equal(field.options,'Salary Component');
  }
});


test('noncash payable filters per row Company and resets when Company changes', async () => {
  const handlers={},queries={},locals={'Salary Component Account':{a:{company:'PUP'},b:{company:'OTHER'}}};
  const frappe={ui:{form:{on:(dt,obj)=>handlers[dt]=obj}},model:{set_value:async (dt,name,field,value)=>locals[dt][name][field]=value}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frappe_hr_pph21/public/js/salary_component.js'),'utf8'),{frappe,locals});
  handlers['Salary Component'].setup({set_query:(field,table,fn)=>queries[field]=fn});
  const query=queries.pph21_noncash_payable_account;
  assert.equal(query({},'Salary Component Account','a').filters.company,'PUP');
  assert.equal(query({},'Salary Component Account','b').filters.company,'OTHER');
  assert.equal(query({},'Salary Component Account','a').filters.root_type,'Liability');
  locals['Salary Component Account'].a.pph21_noncash_payable_account='Old Account';
  await handlers['Salary Component Account'].company({},'Salary Component Account','a');
  assert.equal(locals['Salary Component Account'].a.pph21_noncash_payable_account,null);
});
function payrollHarness(canCreate = true) {
  const handlers = {}, module = {exports: {}}, listeners = {};
  const escape_html = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const frappe = {
    ui: {form: {on: (dt, obj) => handlers[dt] = obj}}, utils: {escape_html},
    model: {can_create: () => canCreate}, realtime: {on: (event, fn) => listeners[event] = fn},
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../frappe_hr_pph21/public/js/payroll_entry.js'), 'utf8'),
    {frappe, module, __: (x, args) => (args || []).reduce((s, a, i) => s.replace(`{${i}}`, a), x), Intl});
  return {handlers: handlers['Payroll Entry'], api: module.exports, listeners};
}
function payrollForm(doc, perm = {cancel: 1}) {
  const buttons = [], html = [];
  return {buttons, html, frm: {doc, perm: [perm], is_new: () => false,
    add_custom_button: label => buttons.push(label),
    fields_dict: {pph21_correction_summary: {$wrapper: {html: value => html.push(value)}}}}};
}
test('Koreksi Payroll Entry button only on submitted entries with cancel and create rights', () => {
  const h = payrollHarness();
  for (const [doc, perm, expected] of [[{docstatus: 1}, {cancel: 1}, 1], [{docstatus: 0}, {cancel: 1}, 0],
                                         [{docstatus: 2}, {cancel: 1}, 0], [{docstatus: 1}, {}, 0]]) {
    const f = payrollForm(doc, perm); h.handlers.refresh(f.frm);
    assert.equal(f.buttons.length, expected);
  }
  const noCreate = payrollHarness(false), f = payrollForm({docstatus: 1}); noCreate.handlers.refresh(f.frm);
  assert.equal(f.buttons.length, 0);
  h.handlers.onload(); assert.equal(typeof h.listeners.pph21_payroll_correction, 'function');
});
test('correction summary escapes values and highlights changed tax', () => {
  const h = payrollHarness();
  const log = {old_payroll_entry: 'PE-1', user: 'hr', corrected_at: 'now', submit_slips: false,
    changed_fields: {posting_date: ['2026-12-25', '2026-11-25']},
    slips: [{employee: 'EMP-1', employee_name: '<b>Ani</b>', old: {name: 'SS-1', tax_month: 12, tax_year: 2026, net_pay: 100, tax_withholding: 5},
             new: {name: 'SS-1-1', tax_month: 11, tax_year: 2026, net_pay: 100, tax_withholding: 7},
             component_changes: [{component: 'Bonus', old: 10, new: 0}]}]};
  const f = payrollForm({docstatus: 1, pph21_correction_log: JSON.stringify(log)}); h.handlers.refresh(f.frm);
  const out = f.html[0];
  assert.match(out, /&lt;b&gt;Ani/); assert.doesNotMatch(out, /<b>Ani/);
  assert.match(out, /12\/2026 → 11\/2026/);
  assert.match(out, /class="num diff">7</);
  assert.match(out, /Bonus: 10 → 0/);
  const empty = payrollForm({docstatus: 1, pph21_correction_log: '{bad'}); h.handlers.refresh(empty.frm);
  assert.equal(empty.html[0], '');
});
test('correction context warns about journals and blocking newer slips', () => {
  const {api} = payrollHarness();
  const html = api.contextHtml({slips: 2, submitted_slips: 2, draft_slips: 0, employees: 2, background: false,
    journals: [{name: 'ACC-JV-1', voucher_type: 'Bank Entry', total_debit: 10}],
    blocked: [{employee: 'EMP-1', slip: 'SS-1', newer: ['SS-DES']}]});
  assert.match(html, /ACC-JV-1 — Bank Entry/);
  assert.match(html, /SS-DES/);
});
