// Run after npm install: node --test tests/catalog-condition-view.test.cjs
const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const ts=require('typescript');const Module=require('node:module');
const src=path.resolve(__dirname,'../src/components/consultationView.ts');const mod=new Module(src,module);mod._compile(ts.transpileModule(fs.readFileSync(src,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,src);const v=mod.exports;
const card=(conditions, status='eligible', availability='unknown', agent='product')=>({agent,availability,eligibility:{status},condition_assessment:{assessment_scope:'catalog_record',conditions}});
const row=(field,status)=>({field,status});
test('explicit no restrictions with unknown sale status',()=>{const s=v.candidateConditionHeadline(card([row('eligible_member','no_restriction'),row('special_condition','no_preferential_condition')]));assert.match(s,/가입 대상.*제한 없음/);assert.match(s,/별도 우대조건 없음/);assert.match(s,/판매·모집 상태 미확인/);assert.doesNotMatch(s,/가입·신청 조건 (미확인|확인 필요)/)});
test('blank optional field is not a warning',()=>{const s=v.candidateConditionHeadline(card([row('eligible_member','not_listed'),row('special_condition','not_listed')],'eligible','active'));assert.match(s,/기재 없음/);assert.doesNotMatch(s,/미확인|확인 필요/);assert.equal(v.conditionStatusLabel('not_listed'),'별도 조건 기재 없음')});
test('restriction code and blank member retain genuine unknown',()=>{const s=v.candidateConditionHeadline(card([row('eligible_member','not_listed'),row('join_restriction_code','needs_check'),row('special_condition','not_listed')],'needs_check','active'));assert.match(s,/가입 제한 조건 미확인/);assert.doesNotMatch(s,/가입 대상.*기재 없음/)});
test('policy age/income absence not reported as missing',()=>{const s=v.candidateConditionHeadline(card([row('age_limit_flag','no_restriction'),row('income_condition_note','not_listed')],'eligible','active','policy'));assert.match(s,/연령.*제한 없음/);assert.match(s,/소득.*기재 없음/);assert.doesNotMatch(s,/미확인|확인 필요/)});
test('legacy missing assessment stays conservative',()=>{assert.match(v.candidateConditionHeadline({agent:'product',availability:'unknown',eligibility:{status:'needs_check'}}),/가입·신청 조건 미확인/)});

test('policy card presents the catalog date, support, period, and original qualifications',()=>{
  const c=card([{field:'age_limit_flag',status:'ambiguous',source_text:'19~34세 무주택 청년'},
                {field:'income_condition_note',status:'needs_check',source_text:'중위소득 60% 이하'}],
                'needs_check','active','policy');
  c.key_attributes={source_updated_on:'2026-04-09',application_start_date:'2026-01-01',
    application_end_date:'2026-12-31',policy_description:'월세 지원 사업',
    benefits:[{description:'대상 안내\n○ 지원내용 : 임차료 월 최대 20만원씩 최대 24개월간 지원(실비지급)'}],
    reference_urls:['https://example.invalid/notice','javascript:bad()']};
  const details=v.policyCardDetails(c);
  assert.equal(details.updatedOn,'2026-04-09');
  assert.equal(details.applicationPeriod,'2026-01-01 ~ 2026-12-31');
  assert.match(details.support,/월 최대 20만원씩 최대 24개월간 지원/);
  assert.equal(details.age,'19~34세 무주택 청년');
  assert.equal(details.income,'중위소득 60% 이하');
  assert.deepEqual(details.referenceUrls,['https://example.invalid/notice']);
  assert.match(v.candidateConditionHeadline(c),/연령 조건 상충/);
  assert.match(v.candidateConditionHeadline(c),/소득 자격 확인 필요/);
});
