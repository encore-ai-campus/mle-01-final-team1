const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const Module = require('node:module');
const src = path.resolve(__dirname, '../src/components/resultDisplay.ts');
const mod = new Module(src, module);
mod._compile(ts.transpileModule(fs.readFileSync(src, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText, src);
const { bodyLines, splitTags, compactWarnings, mentionedCandidate, sharedBasis } = mod.exports;

test('a single amount sentence becomes a label/value row with its tag', () => {
  assert.deepEqual(bodyLines('예상 이자 12,345원 (추정)입니다.'), [{ kind: 'row', label: '예상 이자', value: '12,345원', tag: '추정' }]);
  assert.deepEqual(bodyLines('적용 금리 3.5%입니다.'), [{ kind: 'row', label: '적용 금리', value: '3.5%' }]);
});
test('other sentences stay text, tags split out, order kept', () => {
  const [line] = bodyLines('원금 800,000원 (계산 입력)을 9개월 동안 넣는다고 보면 달라집니다.');
  assert.equal(line.kind, 'text');
  assert.deepEqual(line.pieces, [{ text: '원금 800,000원' }, { text: '', tag: '계산 입력' }, { text: '을 9개월 동안 넣는다고 보면 달라집니다.' }]);
  assert.deepEqual(splitTags('태그 없음'), [{ text: '태그 없음' }]);
});
test('a warning wholly contained in another is merged, others kept', () => {
  assert.deepEqual(compactWarnings(['분기 납입 가정', '정액 적립 및 분기 납입 가정', '세율 미확인', '세율 미확인']), ['정액 적립 및 분기 납입 가정', '세율 미확인']);
});
test('mention badge only for exactly one full-name match', () => {
  assert.equal(mentionedCandidate('먼저 알뜰 자유적금을 살펴보세요.', ['든든 예금', '알뜰 자유적금']), 1);
  assert.equal(mentionedCandidate('모아 정기적금을 권합니다.', ['정기적금', '모아 정기적금']), 1);
  assert.equal(mentionedCandidate('든든 예금과 알뜰 자유적금 모두 가능합니다.', ['든든 예금', '알뜰 자유적금']), -1);
  assert.equal(mentionedCandidate('후보가 없습니다.', ['든든 예금']), -1);
  assert.equal(mentionedCandidate('같은 이름 적금입니다.', ['같은 이름 적금', '같은 이름 적금']), -1);
});
test('shared basis only when every row uses the same inputs', () => {
  const a = { monthly_contribution_krw: 250000, term_months: 18 };
  assert.equal(sharedBasis([[a], [a, a]]), '월 250,000원 × 18개월');
  assert.equal(sharedBasis([[{ principal_krw: 3000000, term_months: 9 }]]), '예치 3,000,000원 × 9개월');
  assert.equal(sharedBasis([[a], [{ ...a, term_months: 12 }]]), '');
  assert.equal(sharedBasis([[a], []]), '');
});
