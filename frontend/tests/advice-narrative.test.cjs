const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const Module = require('node:module');
const src = path.resolve(__dirname, '../src/components/adviceNarrative.ts');
const mod = new Module(src, module);
mod._compile(ts.transpileModule(fs.readFileSync(src, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText, src);
const { adviceNarrative, separateCalculationNotes } = mod.exports;
const summary = '핵심 결론입니다.';
const a = { title: '전략', body: '예상 원금 100만원', metrics: [{ source_task_id: 'a', value: 1000000 }] };
const b = { ...a, metrics: [{ source_task_id: 'b', value: 1000000 }] };
const warning = '확정된 금액이 아닙니다.';
const fixture = (sections, tail = '', warnings = []) => ({ summary, sections, warnings, answer: [summary, ...sections.map(s => `${s.title}\n${s.body}`), ...(tail ? [tail] : [])].join('\n\n') });
test('text-only and card responses use the same structured view', () => {
  const r = fixture([a], `주의사항\n- ${warning}`, [warning]);
  assert.deepEqual(adviceNarrative(r), { lead: summary, sections: [{ title: a.title, body: a.body }], warnings: [warning], extras: [], structured: true });
});
test('same amount across sources is not deduplicated, exact same section is', () => {
  const r = fixture([a, a, b]);
  const before = JSON.stringify(r);
  assert.equal(adviceNarrative(r).sections.length, 2);
  assert.equal(JSON.stringify(r), before);
});
test('comparison sections stay distinct', () => {
  const c = { ...a, comparison: { status: 'not_comparable' } };
  assert.equal(adviceNarrative(fixture([c, c])).sections.length, 2);
});
test('partial coverage note and warning block appear once', () => {
  const note = '일부 항목은 확인하지 못했습니다.';
  const r = fixture([a], `주의사항\n- ${warning}\n\n${note}`, [warning, note]);
  assert.deepEqual(adviceNarrative(r).warnings, [warning, note]);
  assert.deepEqual(adviceNarrative(r).extras, []);
});
test('links are suppressed only if the identical rendered card link is present', () => {
  const link = '- 가상 정책: https://example.org/apply';
  const other = '- 다른 정책: https://example.org/other';
  const r = fixture([a], `정책 신청 링크\n${link}\n${other}`);
  assert.deepEqual(adviceNarrative(r, [link]).extras, [`정책 신청 링크\n${other}`]);
  assert.deepEqual(adviceNarrative(r).extras, [`정책 신청 링크\n${link}\n${other}`]);
});
test('unaccounted legacy text is never lost', () => {
  const r = { ...fixture([a]), answer: '별도 구형 안내 내용' };
  assert.deepEqual(adviceNarrative(r), { lead: r.answer, sections: [], warnings: [], extras: [], structured: false });
  assert.deepEqual(adviceNarrative(fixture([a], '다른 안내')).extras, ['다른 안내']);
});
test('nonidentical warnings and assumptions are preserved', () => {
  assert.deepEqual(separateCalculationNotes(['세전 기준', warning, '세전 기준'], [warning, warning, '세후 기준']), { assumptions: ['세전 기준'], warnings: [warning, '세후 기준'] });
});
