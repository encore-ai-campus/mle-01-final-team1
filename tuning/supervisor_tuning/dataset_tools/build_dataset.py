"""Rebuild synthetic Korean intent-selection data from reviewed intent families.
No network, no teacher API, no official gold question/answer import.
"""
import collections, hashlib, json, random, re, string, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent/'data'
SEED = 48162
CAT = json.loads((DATA/'catalog.json').read_text(encoding='utf-8'))
SUP = json.loads((ROOT/'supplemental.json').read_text(encoding='utf-8'))
PROTECTED = set(json.loads((DATA/'protected_fingerprints.json').read_text(encoding='utf-8'))['hashes'])
SPLITS = ('train','dev','test')
RNG = random.Random(SEED)

def compact(v): return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
def write(p, obj): p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def norm(q): return ''.join(c for c in unicodedata.normalize('NFKC',q).lower() if unicodedata.category(c)[0] in 'LN')
def fingerprint(q):
    h=2166136261
    for c in norm(q): h=((h^ord(c))*16777619)&0xffffffff
    return f'{h:08x}'

# Distinct values by split to avoid exact numeric/lexical paraphrases spilling across partitions.
VALUES = {
 'amt':[[18,27,35,42,63,78,95,115,130,52,68,87],[22,38,57,73,106,49],[16,33,46,64,83,122]],
 'altamt':[[145,155,175,190,205,225],[136,164,181,214],[139,168,197,230]],
 'months':[[7,10,13,16,20,24,31,36,42,48],[8,15,21,27,34],[9,17,23,29,39]],
 'altmonths':[[50,54,60,72,84,96],[51,63,75,87],[53,65,77,90]],
 'capital':[[320,480,620,850,1120,1460,1800,2340],[380,710,980,1320,2050],[410,790,1260,1690,2180]],
 'reserve':[[70,100,130,170,210,250],[80,115,185,235],[90,145,195,265]],
 'asset':[[6300,8200,11200,15400,21000,28000],[6900,9400,17300,24500],[7300,10400,18200,26000]],
 'debt':[[850,1200,1800,2600,3800,5200],[970,1530,2950,4600],[1060,1920,3300,5800]],
 'income':[[225,270,315,365,410,475,530],[245,292,348,438,505],[255,306,382,455,550]],
 'expense':[[85,105,125,150,175,190],[95,120,145,165],[90,115,140,160]],
 'payment':[[12,24,36,48,62,80],[19,29,43,57],[17,32,46,66]],
 'goal':[[2800,3400,4500,5200,6800,8500],[3100,3900,5600,7300],[2950,4200,6100,9200]],
 'house':[[8500,11000,14500,18000,23000,28000],[9700,13200,19700,25000],[10600,15800,21400,29500]],
 'own':[[2300,3100,4100,5200,6300,7100],[2600,3650,4800,6550],[2750,3850,5600,6800]],
 'rate':[[2.4,2.7,3.1,3.6,4.2,4.8,5.4,6.2],[2.6,3.3,3.9,4.6,5.7],[2.5,3.4,4.3,5.1,6.6]],
 'rate2':[[7.1,7.5,8.2,8.6],[7.2,7.8,8.4],[7.3,7.9,8.8]],
 'product':[['토스뱅크 키워봐요 적금','KB국민은행 KB스타적금','신한은행 쏠편한 적금','하나은행 주거래하나 월복리 적금','우리은행 우리 WON 적금','카카오뱅크 26주적금'],['IBK기업은행 IBK D-day적금','NH농협은행 NH1934월복리적금','케이뱅크 주거래우대 자유적금'],['부산은행 더 특판 적금','수협은행 Sh해양플라스틱Zero!적금','카카오뱅크 자유적금']],
 'product2':[['신한 청년처음적금','우리 퍼스트 정기적금','하나 타이밍 적금','케이뱅크 코드K 자유적금'],['KB국민은행 KB차차차 적금','토스뱅크 굴비 적금'],['NH올원e 미니적금','IBK탄소제로적금']],
 'policy':[['청년내일저축계좌','청년도약계좌','청년월세 특별지원','국민내일배움카드','청년 주택드림 청약통장','근로장려금'],['국민취업지원제도','청년 일자리 도약장려금','서울시 청년수당'],['청년문화예술패스','햇살론유스','경기도 청년기본소득']],
 'financial_policy':[['청년도약계좌','청년내일저축계좌','서울시 희망두배 청년통장','청년희망적금'],['청년 자산형성 매칭지원 통장','청년형 장기 저축 계좌'],['청년 정책형 매칭 저축상품','지역 청년 자산형성 지원계좌']],
 'policy2':[['서울시 희망두배 청년통장','청년 도전 지원사업','경기도 청년 노동자 통장','청년 전세보증금 반환보증 보증료 지원'],['청년 임차보증금 이자지원','청년 마음건강 지원사업'],['자립준비청년 자립수당','청년 자격증 응시료 지원']],
 'bank':[['신한은행','우리은행','하나은행','KB국민은행','토스뱅크','카카오뱅크'],['NH농협은행','IBK기업은행','케이뱅크'],['부산은행','광주은행','수협은행']],
 'area':[['서울','인천','대전','울산','경기 수원','충북 청주'],['광주','경기 성남','강원 춘천'],['부산','대구','전북 전주']],
 'age':[[19,22,26,29,32,34],[21,24,28,31],[20,23,27,33]],
 'job':[['직장인','취업준비생','대학생','프리랜서','계약직 근로자','아르바이트생'],['미취업 청년','신입 사원','자영업자'],['인턴','구직자','기간제 근로자']],
 'topic':[['취업','직업훈련','주거비','교통비','창업','생활비'],['교육비','구직','이사비'],['자격증','문화생활','주거']],
 'concept':[['복리','예금자보호','실질금리','유동성','신용점수','우대금리','원리금균등상환','만기'],['채권','고정금리','인플레이션','중도해지이율'],['명목금리','기회비용','변동금리','상환기간']],
 'goalname':[['독립','결혼','학비','차량 구입','전세 이사','직업 교육'],['가족 여행','주택 보증금','유학'],['대학원 진학','이직 준비','신혼집 마련']],
 'rent':[[38,51,67,82,105,125],[45,59,73,96],[42,62,88,110]],
 'deposit':[[500,800,1000,1500,2000],[600,900,1300],[700,1200,1800]],
 'loan':[[720,1450,2500,3900,6400,9700],[910,2170,4500,8200],[1080,2750,5100,9000]],
 'elapsed':[[3,4,6,8,11,14],[2,5,9,12],[1,7,10,15]],
 'repay':[[90,140,200,260,300],[110,160,230,280],[120,180,240,310]],
 'limit':[[1,2,3],[1,2,3],[1,2,3]],
}

def render(pattern, split):
    fields={x[1] for x in string.Formatter().parse(pattern) if x[1]}
    vals={f:RNG.choice(VALUES[f][SPLITS.index(split)]) for f in sorted(fields)}
    # Match particles to the instantiated noun (Korean final consonant).
    # Only lexical placeholders are eligible, never numbers or fixed text.
    lexical={'product','product2','policy','policy2','financial_policy','concept','job','area','bank','goalname'}
    def particle(m):
        field, suffix=m.group(1),m.group(2)
        if field not in lexical: return m.group(0)
        value=str(vals[field]); last=value[-1]
        if not ('가'<=last<='힣'): return m.group(0)
        batchim=(ord(last)-0xAC00)%28
        pairs={'이':('이','가'),'가':('이','가'),'을':('을','를'),'를':('을','를'),'은':('은','는'),'는':('은','는'),'과':('과','와'),'와':('과','와'),'이라는':('이라는','라는'),'이라고':('이라고','라고'),'이라':('이라','라'),'이에요':('이에요','예요')}
        if suffix in ('으로','로'): return value+('로' if batchim in (0,8) else '으로')
        pair=pairs[suffix]
        return value+pair[0 if batchim else 1]
    pattern=re.sub(r'\{([a-z_0-9]+)\}(이라는|이라고|이에요|이라|으로|이|가|을|를|은|는|과|와|로)',particle,pattern)
    return pattern.format(**vals)

def patterns():
    out={}; label=None; split='train'
    for line in (ROOT/'patterns.txt').read_text(encoding='utf-8').splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        if line.startswith('['): label=line[1:-1]; out[label]={s:[] for s in SPLITS}; split='train'
        elif line.startswith('--'): split=line[2:]
        else: out[label][split].append(line)
    return out

rows={s:[] for s in SPLITS}; used={}; groups={}; rejected=collections.Counter()

def add(split, group, q, ids, route='template', *, context=None, kind='single'):
    if not q.strip(): raise ValueError('empty question')
    if fingerprint(q) in PROTECTED: rejected['official_exact_fingerprint']+=1; return False
    key=norm(q)
    if key in used: rejected['duplicate_normalized_question']+=1; return False
    if len(ids)!=len(set(ids)) or len(ids)>4 or sum(i in CAT['strategy_ids'] for i in ids)>1: raise ValueError(ids)
    if (route=='template')!=bool(ids): raise ValueError(route)
    if not set(ids)<={x['id'] for x in CAT['templates']}: raise ValueError(ids)
    groups.setdefault(group,split)
    if groups[group]!=split: raise ValueError('group leaked')
    used[key]=split
    inp={'question':q,'recent':[]}
    if context: inp.update(context)
    rows[split].append({'id':f'{split}-{len(rows[split])+1:05d}','group_id':group,'kind':kind,'input':inp,'output':{'route':route,'selections':[{'template_id':tid} for tid in ids]}})
    return True

def active(old, objective, scenarios=None):
    return {'active_consultation':{'template_ids':old,'objective':objective,'scenarios':scenarios or []},'recent':[{'role':'user','content':objective+'을(를) 상담하고 싶어.'},{'role':'assistant','content':'해당 상담을 진행 중입니다. 조건이나 목적을 추가로 알려주세요.'}]}

def emit(split, group, pat, ids, route='template', *, context=None, kind='single', n=None):
    # Stable family fingerprint independent of split and label.
    group='family:'+hashlib.sha256(norm(pat).encode()).hexdigest()[:20]
    # Each seed has a bounded number of slot-instantiated variants, no superficial punctuation padding.
    n=n if n is not None else {'train':7,'dev':3,'test':2}[split]
    if '{' not in pat: n=1
    done=0
    for _ in range(n*12):
        if done>=n: break
        q=render(pat,split)
        if add(split,group,q,ids,route,context=context,kind=kind): done+=1

base=patterns()
assert set(base)|{'product_policy_combination'}=={r['id'] for r in CAT['templates']}
# Generate held-out partitions first: ensure no train row takes precedence over their wording.
for split in ('test','dev','train'):
    for tid,p in base.items():
        for i,pat in enumerate(p[split]): emit(split,f'{tid}:{split}:{i}',pat,[tid],kind='strategy' if tid in CAT['strategy_ids'] else 'single')
    legacy=SUP['legacy']
    for i,pat in enumerate(legacy[split]):
        emit(split,f'legacy:{split}:{i}',pat,['product_policy_combination'],context=active(['product_policy_combination'],legacy['objective']),kind='legacy_continuation',n={'train':4,'dev':3,'test':2}[split])
    for route,patterns_ in SUP['controls'].items():
        for i,pat in enumerate(patterns_[split]): emit(split,f'control:{route}:{split}:{i}',pat,[],route,kind='control')
    for idx,f in enumerate(SUP['compound']):
        for i,pat in enumerate(f[split]): emit(split,f'compound:{idx}:{split}:{i}',pat,f['ids'],kind='strategy_extra' if any(x in CAT['strategy_ids'] for x in f['ids']) else 'compound',n={'train':8,'dev':3,'test':2}[split])
    for idx,f in enumerate(SUP['followups']):
        for i,pat in enumerate(f[split]): emit(split,f'followup:{idx}:{split}:{i}',pat,f.get('new',f['old']),context=active(f['old'],f['objective'],f.get('scenarios')),kind='active_context',n={'train':6,'dev':3,'test':2}[split])
# Independently authored terse and confusing boundary examples (not slot expansion).
for index,line in enumerate((ROOT/'hard_cases.tsv').read_text(encoding='utf-8').splitlines()):
    line=line.strip()
    if not line or line.startswith('#'): continue
    split,target,q=line.split('|',2)
    route=target[1:] if target.startswith('@') else 'template'
    chosen=[] if target.startswith('@') else target.split(',')
    add(split,'family:'+hashlib.sha256(norm(q).encode()).hexdigest()[:20],q,chosen,route,kind='hard_boundary')
# Deterministic within-split shuffle so adjacent samples aren't repetitive.
for s in SPLITS:
    RNG.shuffle(rows[s])
    write(DATA/(s+'.json'),rows[s])
summary={'seed':SEED,'source':'synthetic_intent_families_and_slot_variation','official_gold_fingerprints':len(PROTECTED),'rejected_attempts':dict(rejected),'splits':{}}
for s in SPLITS:
    count=collections.Counter(x['template_id'] for r in rows[s] for x in r['output']['selections'])
    summary['splits'][s]={'rows':len(rows[s]),'groups':len({r['group_id'] for r in rows[s]}),'coverage':len(count),'labels':dict(sorted(count.items())),'routes':dict(collections.Counter(r['output']['route'] for r in rows[s])),'kinds':dict(collections.Counter(r['kind'] for r in rows[s])),'sha256':hashlib.sha256((DATA/(s+'.json')).read_bytes()).hexdigest()}
    assert len(count)==53, (s,set(x['id'] for x in CAT['templates'])-set(count))
write(DATA/'dataset_manifest.json',summary)
print(json.dumps({s:{k:v for k,v in summary['splits'][s].items() if k!='labels'} for s in SPLITS},ensure_ascii=False,indent=2))
