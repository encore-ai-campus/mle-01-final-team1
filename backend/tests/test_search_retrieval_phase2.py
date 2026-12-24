"""Read-only search routing and fact cache tests. Live driver is never called."""
import unittest
import os
from unittest.mock import patch
from copy import deepcopy
import agent.node_agents.search.retrieval as r
from agent.node_agents.search.validation import filter_and_order, validate_facts
from agent.node_agents.search.retrieval_stability import policy_priority, region_info
from agent.contracts.search_spec import normalize_spec


def request(target=None,fields=None):
    spec={'mode':'facts','targets':[target or {'kind':'product_name','name':'푸른적금'}],'fact_fields':fields or ['product_name']}
    return {'domain':'product','objective':'identity','user_query':'','profile_view':{},'as_of':'2026-12-03','limit':0,'search_spec':normalize_spec('product',spec),'search_criteria':{},'fact_limit':{'max_targets':10,'max_records':30}}


def fact(pid='p1',name='푸른 적금',field='product_name',value=None):
    return {'fact_id':f'product_id:{pid}:{field}','entity_ref':{'kind':'product_id','id':pid},'field':field,'status':'verified','value':name if value is None else value,'source_kind':'catalog','evidence_ref':'neo4j:FinancialProduct:'+pid+'#'+field,'target_name':name,'institution_name':'푸른은행'}


class SearchRetrievalTests(unittest.TestCase):
    def test_checked_in_region_book_is_loaded_without_local_configuration(self):
        fake_connection = {
            'NEO4J_URI': 'bolt://example.invalid',
            'NEO4J_USERNAME': 'test',
            'NEO4J_PASSWORD': 'test',
            'POLICY_REGION_CODEBOOK': '',
        }
        with patch.dict(os.environ, fake_connection), \
             patch.object(r.base, '_env'), \
             patch('neo4j.GraphDatabase.driver'):
            searcher = r.base.Neo4jSearcher.from_env()
        self.assertEqual(searcher.region_codebook['regions']['11440']['sigungu'], '마포구')

    def test_rrf_identity_dedup(self):self.assertEqual(r.fuse_rankings(['a','b','a'],['b','c']),['b','a','c'])

    def test_product_category_words_are_not_name_keywords(self):
        # '정기예금' 필수 키워드는 이름에 그 단어가 없는 예금(JB 다이렉트예금통장)을 뺀다.
        def spec(keywords):
            return normalize_spec('product',{'mode':'recommendations','product_types':['deposit'],
                                             'retrieval':{'strategy':'keyword','keywords':keywords}})
        only_category=spec({'required':['정기예금'],'preferred':['은행']})
        self.assertEqual(r.route_for('product',only_category),'structured')
        self.assertNotIn('keywords',only_category['retrieval'])
        named=spec({'required':['정기예금','청년도약']})
        self.assertEqual(r.route_for('product',named),'keyword')
        self.assertEqual(named['retrieval']['keywords']['required'],['청년도약'])

    def test_region_scope_from_book(self):
        terms,codes,national=r.region_terms(['전남 영암군'],{'regions':{'a':{'sido':'전남','sigungu':'영암군'},'b':{'sido':'전남','sigungu':'목포시'}},'nationwide_codes':['n']})
        self.assertIn('영암군',terms);self.assertEqual(codes,['a']);self.assertEqual(national,['n'])

    def test_city_region_scope_includes_its_district_codes(self):
        book = {'regions': {
            '11110': {'sido': '서울특별시', 'sigungu': '종로구'},
            '11440': {'sido': '서울특별시', 'sigungu': '마포구'},
            '26110': {'sido': '부산광역시', 'sigungu': '중구'},
        }, 'nationwide_codes': []}
        self.assertEqual(r.region_terms(['서울'], book)[1], ['11110', '11440'])

    def test_national_codebook_matches_province_alias_and_city(self):
        from pathlib import Path
        from agent.node_agents.search.retrieval_stability import load_region_codebook
        book = load_region_codebook(Path(__file__).resolve().parents[1] / 'config' / 'policy_regions_seoul_2026.json')
        self.assertIn('44200', r.region_terms(['충남 아산시'], book)[1])
        self.assertIn('44200', r.region_terms(['아산시'], book)[1])
        self.assertIn('12800', r.region_terms(['전남'], book)[1])
        self.assertNotIn('12800', r.region_terms(['광주'], book)[1])
        self.assertIn('12330', r.region_terms(['광주'], book)[1])

    def test_district_name_without_suffix_matches_when_unambiguous(self):
        # Y-009: 플래너가 지역을 "용인"으로 써서 지역 코드가 0개가 되고 지역 정책 채널이 꺼졌다.
        from pathlib import Path
        from agent.node_agents.search.retrieval_stability import load_region_codebook
        book = load_region_codebook(Path(__file__).resolve().parents[1] / 'config' / 'policy_regions_seoul_2026.json')
        full = r.region_terms(['경기도 용인시'], book)[1]
        self.assertTrue(full)
        self.assertEqual(r.region_terms(['용인'], book)[1], full)
        self.assertEqual(r.region_terms(['경기 용인'], book)[1], full)
        self.assertIn('용인시', r.region_terms(['용인'], book)[0])
        # 같은 이름이 두 시도에 있으면(강원·경남 고성군) 어느 쪽인지 모르므로 맞추지 않는다.
        self.assertEqual(r.region_terms(['고성'], book)[1], [])
        self.assertEqual(r.region_terms(['경남 고성'], book)[1], r.region_terms(['경남 고성군'], book)[1])
        # 시도 약칭은 지금처럼 시도로 해석한다(광주 → 광주광역시, 경기 광주시 아님).
        self.assertEqual(r.region_terms(['광주'], book)[1], r.region_terms(['광주광역시'], book)[1])

    def test_city_includes_district_codes_used_by_national_policies(self):
        from pathlib import Path
        from agent.node_agents.search.retrieval_stability import load_region_codebook
        book = load_region_codebook(Path(__file__).resolve().parents[1] / 'config' / 'policy_regions_seoul_2026.json')
        codes = r.region_terms(['경기 수원시'], book)[1]
        self.assertEqual(codes, ['41110', '41111', '41113', '41115', '41117'])
        self.assertEqual(r.region_terms(['경기 수원시 영통구'], book)[1], ['41110', '41117'])

        profile = {'basic_profile': {'region_sido': '경기', 'region_sigungu': '수원시'}}
        self.assertEqual(region_info(codes[1:], profile, book)['status'], 'matched_area')
        self.assertEqual(region_info(['41117'], profile, book)['status'], 'possible_area')
        self.assertEqual(region_info(['41131'], profile, book)['status'], 'different_area')
        profile['basic_profile']['region_sigungu'] = '수원시 영통구'
        self.assertEqual(region_info(['41110'], profile, book)['status'], 'matched_area')
        self.assertEqual(region_info(['41111'], profile, book)['status'], 'different_area')

    def test_policy_region_is_not_required_in_policy_prose(self):
        spec = {'retrieval': {'target_regions': ['서울 마포구'],
                              'keywords': {'required': ['마포구', '주거'], 'preferred': ['서울']}}}
        self.assertEqual(r._keywords(spec, 'policy'),
                         {'required': ['주거'], 'preferred': [], 'excluded': []})
        self.assertEqual(r._keywords(spec, 'product')['required'], ['마포구', '주거'])

    def test_policy_housing_intent_boosts_ranking_without_extra_filter(self):
        searcher = r.Phase2Neo4jSearcher(None)
        spec = {'semantic_query': '서울 전월세 주거 정책',
                'retrieval': {'target_regions': ['서울 마포구'],
                              'keywords': {'required': ['주거']}}}
        req = {'domain': 'policy', 'search_spec': spec}
        with patch.object(searcher, '_run', return_value=[{'scanned': 100, 'rows': []}]) as run:
            searcher._lexical_rows(req)
        self.assertEqual(run.call_args_list[0].kwargs['required'], ['주거'])
        self.assertEqual(run.call_args_list[0].kwargs['boost'], ['전월세'])

    def test_empty_policy_keyword_pool_retries_for_review(self):
        searcher = r.Phase2Neo4jSearcher(None)
        spec = {'semantic_query': '서울 전월세 주거 정책',
                'retrieval': {'target_regions': ['서울 마포구'],
                              'keywords': {'required': ['주거', '1인가구']}}}
        req = {'domain': 'policy', 'search_spec': spec}
        results = [[{'scanned': 100, 'rows': []}],
                   [{'scanned': 100, 'rows': [{'id': 'policy-1', 'name': '전월세 안심계약'}]}]]
        with patch.object(searcher, '_run', side_effect=results) as run:
            rows, partial, warnings = searcher._lexical_rows(req)
        self.assertEqual([row['id'] for row in rows], ['policy-1'])
        self.assertEqual(run.call_args_list[1].kwargs['required'], [])
        self.assertIn('전월세', run.call_args_list[1].kwargs['preferred'])
        self.assertTrue(partial)
        self.assertIn('POLICY_KEYWORD_RELAXED_FOR_REVIEW', warnings)

    def test_empty_hybrid_policy_search_retries_keyword_with_region(self):
        searcher = r.Phase2Neo4jSearcher(None)
        spec = {'mode': 'recommendations', 'semantic_query': '서울 전월세 주거 정책',
                'retrieval': {'strategy': 'hybrid', 'target_regions': ['서울 마포구'],
                              'temporal_scope': 'current'}}
        req = {'domain': 'policy', 'search_spec': spec, 'limit': 3}
        recovered = ([{'source_id': 'policy-1'}], False, False, ['SEARCH_ROUTE_KEYWORD'])
        with patch.object(searcher, '_policy_lexical', side_effect=[([], False, False, []), recovered]) as lexical:
            hits, partial, _, warnings = searcher._policies(req)
        self.assertEqual(hits[0]['source_id'], 'policy-1')
        self.assertTrue(partial)
        self.assertEqual(lexical.call_args_list[1].args[0]['search_spec']['retrieval']['target_regions'], ['서울 마포구'])
        self.assertIn('POLICY_EMPTY_SEARCH_FALLBACK_KEYWORD', warnings)

    def test_empty_semantic_policy_search_retries_without_second_embedding(self):
        searcher = r.Phase2Neo4jSearcher(None)
        spec = {'mode': 'recommendations', 'semantic_query': '서울 전월세 주거 정책',
                'retrieval': {'strategy': 'semantic'}}
        req = {'domain': 'policy', 'search_spec': spec, 'limit': 3}
        recovered = ([{'source_id': 'policy-1'}], False, False, [])
        with patch.object(r.base.Neo4jSearcher, '_policies', return_value=([], False, False, [])) as vector, \
             patch.object(searcher, '_policy_lexical', return_value=recovered) as lexical:
            hits, partial, _, _ = searcher._policies(req)
        self.assertEqual(hits[0]['source_id'], 'policy-1')
        self.assertTrue(partial)
        vector.assert_called_once()
        self.assertEqual(lexical.call_args.args[1], 'keyword')

    def test_existing_policy_hits_do_not_trigger_retry(self):
        searcher = r.Phase2Neo4jSearcher(None)
        spec = {'mode': 'recommendations', 'semantic_query': '전월세 정책',
                'retrieval': {'strategy': 'semantic'}}
        req = {'domain': 'policy', 'search_spec': spec, 'limit': 3}
        found = ([{'source_id': 'policy-1'}], False, False, [])
        with patch.object(r.base.Neo4jSearcher, '_policies', return_value=found), \
             patch.object(searcher, '_policy_lexical') as lexical:
            self.assertEqual(searcher._policies(req), found)
        lexical.assert_not_called()

    def test_region_does_not_guess_numeric_codes(self):self.assertEqual(r.region_terms(['영암군'],None)[1:],([],[]))

    def test_verified_nationwide_policy_uses_official_coverage_for_new_districts(self):
        book = {'regions': {
            '28155': {'sido': '인천광역시', 'sigungu': '영종구'},
            '28275': {'sido': '인천광역시', 'sigungu': '서해구'},
        }, 'source': 'test', 'nationwide_codes': []}
        pid = '20250123005400110393'
        searcher = r.Phase2Neo4jSearcher(None, region_codebook=book)
        row = dict.fromkeys(r.base.POLICY_PREVIEW_FIELDS)
        row.update(id=pid, name='국민내일배움카드', area=2, application_period_code='0057001')
        detail = {**row, 'regions': ['28125'], 'institutions': [], 'evidence': [], 'benefits': []}

        for district in ('영종구', '서해구'):
            with self.subTest(district=district):
                req = {'domain': 'policy', 'objective': '직업훈련 지원', 'user_query': '',
                       'profile_view': {'basic_profile': {'region_sido': '인천', 'region_sigungu': district}},
                       'as_of': '2026-12-07', 'limit': 1, 'search_criteria': {},
                       'search_spec': normalize_spec('policy', {
                           'mode': 'recommendations',
                           'retrieval': {'strategy': 'graph', 'target_regions': ['인천 ' + district],
                                         'keywords': {'required': ['국민내일배움카드']}},
                       })}
                with patch.object(searcher, '_run', side_effect=[[{'scanned': 100, 'rows': [row]}], [detail]]) as run:
                    hits, _, _, _ = searcher._policy_lexical(req, 'graph')
                self.assertIn(pid, run.call_args_list[0].kwargs['national_policy_ids'])
                attrs = hits[0]['key_attributes']
                self.assertEqual(attrs['region_codes'], ['28125'])
                self.assertEqual(attrs['region_match']['status'], 'matched_area')
                self.assertEqual(attrs['region_match']['region_labels'], ['전국'])
                self.assertIn('work24.go.kr', attrs['region_match']['coverage_source_url'])
                self.assertEqual(attrs['retrieval_target_area'], 'graph_nationwide')

    def test_unmapped_region_keeps_vector_policy_for_review(self):
        searcher = r.Phase2Neo4jSearcher(None)
        row = {key: None for key in r.base.POLICY_PREVIEW_FIELDS}
        row.update(id='policy-1', name='청년 주거 지원', min_age=19, max_age=39,
                   age_limit_flag='Y', application_start_date='2026-01-01',
                   application_end_date='2026-12-31', score=0.9)
        detail = {**row, 'policy_description': '월세 지원', 'evidence': [],
                  'benefits': [], 'regions': ['region-1'], 'institutions': []}
        spec = normalize_spec('policy', {
            'mode': 'recommendations', 'semantic_query': '청년 주거 지원',
            'retrieval': {'strategy': 'hybrid', 'target_regions': ['서울특별시']},
        })
        req = {'domain': 'policy', 'objective': '주거 지원', 'user_query': '',
               'profile_view': {}, 'as_of': '2026-12-06', 'limit': 3,
               'search_spec': spec, 'search_criteria': {}}
        with patch.object(searcher, '_lexical_rows', return_value=([], False, [])), \
             patch.object(searcher, '_vector_rows', return_value=([row], False)), \
             patch.object(searcher, '_run', return_value=[detail]):
            hits, partial, _, warnings = searcher._policy_lexical(req, 'hybrid')
        self.assertEqual([hit['source_id'] for hit in hits], ['policy-1'])
        self.assertEqual(hits[0]['key_attributes']['retrieval_target_area'], 'unverified')
        self.assertTrue(partial)
        self.assertIn('POLICY_REGION_CODE_MAPPING_UNVERIFIED', warnings)

    def _hybrid_request(self, keywords=None):
        retrieval = {'strategy': 'hybrid', 'target_regions': ['인천 연수구']}
        if keywords: retrieval['keywords'] = {'required': keywords}
        spec = normalize_spec('policy', {'mode': 'recommendations', 'semantic_query': '연수구 청년 창업 지원', 'retrieval': retrieval})
        return {'domain': 'policy', 'objective': '창업 지원', 'user_query': '', 'profile_view': {},
                'as_of': '2026-12-06', 'limit': 3, 'search_spec': spec, 'search_criteria': {}}

    def _policy_rows(self, *items):
        rows, details = [], []
        for pid, regions in items:
            row = dict.fromkeys(r.base.POLICY_PREVIEW_FIELDS)
            row.update(id=pid, name=pid, score=0.9)
            rows.append(row)
            details.append({**row, 'evidence': [], 'benefits': [], 'regions': regions, 'institutions': []})
        return rows, details

    def test_region_only_hybrid_keeps_semantic_order_and_checks_region(self):
        # 지역만 있는 키워드 조회는 지역 정책을 ID 순으로 돌려줘 의미 검색 결과를 밀어냈다.
        book = {'regions': {'28185': {'sido': '인천광역시', 'sigungu': '연수구'},
                            '11440': {'sido': '서울특별시', 'sigungu': '마포구'}}, 'source': 'test', 'nationwide_codes': []}
        searcher = r.Phase2Neo4jSearcher(None, region_codebook=book)
        rows, details = self._policy_rows(('startup-yeonsu', ['28185']), ('mapo-only', ['11440']), ('startup-2', ['28185']))
        with patch.object(searcher, '_lexical_rows') as lexical, \
             patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_run', return_value=details):
            hits, _, _, warnings = searcher._policy_lexical(self._hybrid_request(), 'hybrid')
        lexical.assert_not_called()
        self.assertEqual([h['source_id'] for h in hits], ['startup-yeonsu', 'startup-2'])
        self.assertIn('POLICY_REGION_ONLY_KEYWORD_SKIPPED', warnings)

    def test_hybrid_with_real_keyword_still_runs_keyword_channel(self):
        searcher = r.Phase2Neo4jSearcher(None)
        rows, details = self._policy_rows(('startup-yeonsu', ['28185']))
        with patch.object(searcher, '_lexical_rows', return_value=([], False, [])) as lexical, \
             patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_run', return_value=details):
            _, _, _, warnings = searcher._policy_lexical(self._hybrid_request(['창업']), 'hybrid')
        lexical.assert_called_once()
        self.assertNotIn('POLICY_REGION_ONLY_KEYWORD_SKIPPED', warnings)

    def _yeonsu_searcher(self):
        book = {'regions': {'28185': {'sido': '인천광역시', 'sigungu': '연수구'},
                            '11440': {'sido': '서울특별시', 'sigungu': '마포구'}}, 'source': 'test', 'nationwide_codes': []}
        return r.Phase2Neo4jSearcher(None, region_codebook=book)

    def test_local_vector_channel_adds_regional_policy_missing_from_global_ann(self):
        # 전체 ANN 상위 후보에 지역 정책이 없어도 지역 정책 채널 후보가 앞쪽 후보로 들어온다.
        searcher = self._yeonsu_searcher()
        rows, _ = self._policy_rows(('nationwide-1', ['28185', '11440']))
        local_rows, _ = self._policy_rows(('incheon-startup', ['28185']))
        _, details = self._policy_rows(('nationwide-1', ['28185', '11440']), ('incheon-startup', ['28185']))
        with patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_local_vector_rows', return_value=(local_rows, False)) as local, \
             patch.object(searcher, '_run', return_value=details):
            hits, _, _, _ = searcher._policy_lexical(self._hybrid_request(), 'hybrid')
        local.assert_called_once_with(['28185'])
        self.assertEqual([h['source_id'] for h in hits], ['incheon-startup', 'nationwide-1'])
        self.assertEqual(hits[0]['key_attributes']['retrieval_target_area'], 'graph_local')

    def test_local_vector_candidate_is_not_pushed_behind_keyword_area_sort(self):
        # 키워드 채널 밖 후보는 지역 정렬에서 맨 뒤(area 3)로 밀렸다. 지역 채널 후보는 지역 일치로 본다.
        searcher = self._yeonsu_searcher()
        kw_rows, _ = self._policy_rows(('kw-nationwide', ['28185', '11440']))
        kw_rows[0]['area'] = 2
        local_rows, _ = self._policy_rows(('incheon-startup', ['28185']))
        _, details = self._policy_rows(('kw-nationwide', ['28185', '11440']), ('incheon-startup', ['28185']))
        # 필수 키워드는 키워드 채널 밖 후보를 원래대로 제외하므로 우선 키워드로 검사한다.
        spec = normalize_spec('policy', {'mode': 'recommendations', 'semantic_query': '연수구 청년 창업 지원',
                                         'retrieval': {'strategy': 'hybrid', 'target_regions': ['인천 연수구'],
                                                       'keywords': {'preferred': ['창업']}}})
        req = {**self._hybrid_request(), 'search_spec': spec}
        with patch.object(searcher, '_lexical_rows', return_value=(kw_rows, False, [])), \
             patch.object(searcher, '_vector_rows', return_value=([], False)), \
             patch.object(searcher, '_local_vector_rows', return_value=(local_rows, False)), \
             patch.object(searcher, '_run', return_value=details):
            hits, _, _, _ = searcher._policy_lexical(req, 'hybrid')
        self.assertEqual([h['source_id'] for h in hits], ['incheon-startup', 'kw-nationwide'])

    def test_local_vector_candidates_do_not_use_up_the_shared_detail_budget(self):
        # 지역 채널 후보는 앞에 정렬된다. 공용 상세 조회 상한을 쓰면 채널을 키울수록
        # 키워드·전국 벡터 후보가 상세 조회에서 통째로 밀려난다.
        searcher = self._yeonsu_searcher()
        local_items = [(f'local-{i:02d}', ['28185']) for i in range(r.LOCAL_VECTOR_POOL)]
        vector_items = [(f'vec-{i:02d}', ['28185', '11440']) for i in range(r.base.POLICY_DETAIL_MAX)]
        local_rows, _ = self._policy_rows(*local_items)
        vector_rows, _ = self._policy_rows(*vector_items)
        _, details = self._policy_rows(*local_items, *vector_items)
        with patch.object(searcher, '_vector_rows', return_value=(vector_rows, False)), \
             patch.object(searcher, '_local_vector_rows', return_value=(local_rows, False)), \
             patch.object(searcher, '_run', return_value=details) as run:
            searcher._policy_lexical(self._hybrid_request(), 'hybrid')
        read = run.call_args_list[-1].kwargs['ids']
        self.assertEqual(len(read), r.LOCAL_VECTOR_POOL + r.base.POLICY_DETAIL_MAX)
        self.assertEqual(sum(pid.startswith('vec-') for pid in read), r.base.POLICY_DETAIL_MAX)

    def test_hybrid_skips_local_policies_when_residence_is_unknown(self):
        # 사용자 지역도 계획의 대상 지역도 없으면 지역 한정 정책은 후보에서 빠진다(전국형은 200곳 이상).
        searcher = r.Phase2Neo4jSearcher(None)
        nationwide = [f'n{i:03d}' for i in range(200)]
        rows, details = self._policy_rows(('local-only', ['28185']), ('nationwide', nationwide))
        spec = normalize_spec('policy', {'mode': 'recommendations', 'semantic_query': '청년 지원',
                                         'retrieval': {'strategy': 'hybrid', 'keywords': {'preferred': ['청년']}}})
        request = {**self._hybrid_request(), 'search_spec': spec}
        with patch.object(searcher, '_lexical_rows', return_value=([], False, [])), \
             patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_run', return_value=details):
            hits, _, _, warnings = searcher._policy_lexical(request, 'hybrid')
        self.assertEqual([h['source_id'] for h in hits], ['nationwide'])
        self.assertIn('POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN', warnings)

    def test_local_vector_channel_failure_keeps_other_results(self):
        searcher = self._yeonsu_searcher()
        rows, details = self._policy_rows(('startup-yeonsu', ['28185']))
        with patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_local_vector_rows', side_effect=RuntimeError('neo4j')), \
             patch.object(searcher, '_run', return_value=details):
            hits, partial, _, warnings = searcher._policy_lexical(self._hybrid_request(), 'hybrid')
        self.assertEqual([h['source_id'] for h in hits], ['startup-yeonsu'])
        self.assertTrue(partial)
        self.assertIn('POLICY_LOCAL_VECTOR_CHANNEL_FAILED', warnings)

    def test_local_vector_channel_skipped_without_mapped_region(self):
        searcher = r.Phase2Neo4jSearcher(None)  # 지역 코드표가 없으면 지역 코드로 확인할 수 없다.
        rows, details = self._policy_rows(('startup-yeonsu', ['28185']))
        with patch.object(searcher, '_vector_rows', return_value=(rows, False)), \
             patch.object(searcher, '_local_vector_rows') as local, \
             patch.object(searcher, '_run', return_value=details):
            searcher._policy_lexical(self._hybrid_request(), 'hybrid')
        local.assert_not_called()

    def test_local_vector_rows_reuses_query_vector_and_excludes_nationwide(self):
        searcher = r.Phase2Neo4jSearcher(None)
        searcher._stats.query_vector = None
        with patch.object(searcher, '_run') as run:
            self.assertEqual(searcher._local_vector_rows(['28185']), ([], False))
        run.assert_not_called()  # 질의 임베딩이 없으면 이전 요청 값을 쓰지 않고 건너뛴다.
        searcher._stats.query_vector = [0.1] * r.base.DIMENSIONS
        rows, _ = self._policy_rows(('incheon-startup', ['28185']))
        with patch.object(searcher, '_run', return_value=rows) as run:
            got, _ = searcher._local_vector_rows(['28185'])
        self.assertEqual([row['id'] for row in got], ['incheon-startup'])
        query, params = run.call_args.args[0], run.call_args.kwargs
        self.assertIs(query, r.base.POLICY_LOCAL_VECTOR)
        self.assertEqual(params['codes'], ['28185'])
        self.assertEqual(params['nationwide_min'], r.POLICY_NATIONWIDE_REGION_MIN)
        self.assertEqual(params['pool'], r.LOCAL_VECTOR_POOL)

    # 카탈로그 원문(공백 제거)을 흉내 내는 키워드 조회: 필수 키워드가 모두 들어 있는 상품만 돌려준다.
    _CATALOG = {'acuon-first': '처음만난예금애큐온저축은행', 'kakao-term': '정기예금카카오뱅크',
                'kbank-codek': '코드k정기예금케이뱅크', 'other': '자유적금토스뱅크'}

    def _keyword_searcher(self, seen):
        searcher = r.Phase2Neo4jSearcher(None)
        def run(query, **params):
            seen.append(list(params['required']))
            rows = [{'id': pid, 'name': pid} for pid, txt in self._CATALOG.items()
                    if all(k in txt for k in params['required'])]
            return [{'scanned': len(self._CATALOG), 'rows': rows}]
        searcher._run = run
        return searcher

    def _product_keyword_request(self, *required):
        spec = normalize_spec('product', {'mode': 'recommendations', 'product_types': ['deposit'],
                                          'retrieval': {'strategy': 'keyword', 'keywords': {'required': list(required)}}})
        return {'domain': 'product', 'search_spec': spec}

    def test_required_phrase_matches_words_in_any_order(self):
        # "애큐온 처음만난예금"은 원문에 "처음만난예금…애큐온저축은행" 순서라 붙인 문구로는 맞지 않았다.
        seen = []
        rows, _, warnings = self._keyword_searcher(seen)._lexical_rows(self._product_keyword_request('애큐온 처음만난예금'))
        self.assertEqual([row['id'] for row in rows], ['acuon-first'])
        self.assertEqual(seen, [['애큐온처음만난예금'], ['애큐온', '처음만난예금']])
        self.assertIn('KEYWORD_REQUIRED_MATCHED_BY_WORDS', warnings)

    def test_compared_products_are_found_by_any_phrase(self):
        # 비교할 두 상품을 모두 필수(AND)로 넣으면 두 이름을 함께 가진 상품이 없어 항상 0건이었다.
        seen = []
        rows, _, warnings = self._keyword_searcher(seen)._lexical_rows(
            self._product_keyword_request('카카오뱅크 정기예금', '케이뱅크 코드K 정기예금'))
        self.assertEqual([row['id'] for row in rows], ['kakao-term', 'kbank-codek'])
        self.assertIn('KEYWORD_REQUIRED_ANY_PHRASE', warnings)

    def test_matching_phrase_does_not_trigger_word_retry(self):
        seen = []
        rows, _, warnings = self._keyword_searcher(seen)._lexical_rows(self._product_keyword_request('처음만난예금'))
        self.assertEqual([row['id'] for row in rows], ['acuon-first'])
        self.assertEqual(len(seen), 1)
        self.assertNotIn('KEYWORD_REQUIRED_MATCHED_BY_WORDS', warnings)

    def test_single_word_miss_is_not_retried_and_unknown_words_still_miss(self):
        seen = []
        rows, _, _ = self._keyword_searcher(seen)._lexical_rows(self._product_keyword_request('없는상품'))
        self.assertEqual((rows, len(seen)), ([], 1))  # 나눌 단어가 없으면 같은 조회를 반복하지 않는다.
        seen.clear()
        rows, _, _ = self._keyword_searcher(seen)._lexical_rows(self._product_keyword_request('애큐온 없는예금'))
        self.assertEqual(rows, [])  # 단어가 하나라도 없으면 여전히 맞지 않는다.

    def test_normalized_identity_single_match(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':30,'rows':[{'id':'p1','name':'푸른 적금'}]}]):
            candidates,status=s._identify('product',{'name':'푸른적금'})
        self.assertEqual(status,'matched');self.assertEqual(candidates[0]['id'],'p1')

    def test_ambiguous_name(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':30,'rows':[{'id':'p1','name':'푸른 적금'},{'id':'p2','name':'푸른적금'}]}]):
            self.assertEqual(s._identify('product',{'name':'푸른적금'})[1],'ambiguous')

    def test_capped_scan_no_auto_match(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':r.SCAN_CAP,'rows':[{'id':'p1','name':'푸른 적금'}]}]):
            self.assertEqual(s._identify('product',{'name':'푸른적금'})[1],'unavailable')

    def test_short_lookup_does_not_verify_contract(self):
        s=lambda req:{'hits':[],'facts':[fact()],'outcome':'found','warnings':[]}
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=s)
        self.assertEqual(out['status'],'matched');self.assertEqual(out['source_kind'],'public_catalog_only');self.assertEqual(out['entity_ref']['id'],'p1')
        with self.assertRaises(ValueError):r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},['annual_rate_pct'],searcher=s)

    def test_short_lookup_multiple_ids_not_linked(self):
        s=lambda req:{'hits':[],'facts':[fact(),fact('p2')],'outcome':'found','warnings':[]}
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=s)
        self.assertEqual(out['status'],'ambiguous');self.assertEqual(out['facts'],[])

    def test_short_lookup_error(self):
        def fail(req):raise RuntimeError('private error')
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=fail)
        self.assertEqual(out['status'],'unavailable');self.assertNotIn('private error',str(out))

    def test_public_cache_scope(self):
        a=request();b=deepcopy(a);b['search_spec']['retrieval']={'strategy':'auto','purpose':'identify_reported_contract','temporal_scope':'include_expired'}
        self.assertEqual(r._request_key(a),r._request_key(b))
        b['as_of']='2026-12-04';self.assertNotEqual(r._request_key(a),r._request_key(b))
        private=request({'kind':'holding_id','id':'h1'},['annual_rate_pct']);self.assertIsNone(r._request_key(private))

    def test_public_cache_isolated_by_budget(self):
        class Budget:pass
        a,b=Budget(),Budget();key=r._request_key(request());value={'facts':[fact()]}
        with patch.object(r,'_budget',return_value=a):
            r._cache_put(key,value);x=r._cache_get(key);x['facts'].clear();self.assertEqual(len(r._cache_get(key)['facts']),1)
        with patch.object(r,'_budget',return_value=b):self.assertIsNone(r._cache_get(key))

    def test_validated_public_source(self):
        s=request()['search_spec'];self.assertEqual(validate_facts([fact()],s,{},'product')[0]['entity_ref']['id'],'p1')
        forged={**fact(),'source_kind':'policy_record'}
        # A forged source is dropped (target stays missing), never accepted or repaired.
        self.assertEqual(validate_facts([forged],s,{},'product'),[])

    def test_discovery_does_not_exclude_expired(self):
        hit={'category':'youth_policy','source_id':'a','key_attributes':{'benefits':[]},'availability':'expired','eligibility':{'status':'ineligible'}}
        s=normalize_spec('policy',{'mode':'facts','fact_fields':['policy_name'],'retrieval':{'strategy':'keyword','keywords':{'required':['응시료']}}})
        self.assertEqual(len(filter_and_order([hit],s,'policy')[0]),1)
        s['retrieval']['temporal_scope']='current';self.assertEqual(filter_and_order([hit],s,'policy')[0],[])

    def test_target_region_rank_not_residence(self):
        def h(pid,rank,target,residence):return {'source_id':pid,'key_attributes':{'benefits':[],'retrieval_rank':rank,'retrieval_target_area':target,'region_match':{'status':residence}}}
        self.assertLess(policy_priority(h('local',2,'graph_local','different_area'),{}),policy_priority(h('national',0,'graph_nationwide','matched_area'),{}))

    def test_unknown_residence_puts_nationwide_policy_first(self):
        # Y-031/033/035: 사는 곳을 모르는데 평택시·부산 한정 정책이 전국 정책보다 앞에 왔다.
        nationwide=[f'r{i}' for i in range(r.POLICY_NATIONWIDE_REGION_MIN)]
        def h(pid,codes,rank,region=None):
            attrs={'benefits':[],'retrieval_rank':rank,'region_codes':codes}
            if region: attrs['region_match']={'status':region}
            return {'source_id':pid,'key_attributes':attrs}
        local,national=h('local',['pyeongtaek'],0),h('national',nationwide,5)
        self.assertLess(policy_priority(national,{}),policy_priority(local,{}))
        # 지역 판정이 있으면 지금처럼 판정을 따른다(사용자 지역의 지역 정책이 먼저).
        self.assertLess(policy_priority(h('local',['pyeongtaek'],0,'matched_area'),{}),
                        policy_priority(h('national',nationwide,5,'possible_area'),{}))
        # 지역 코드가 없으면 지역 한정과 같은 순위(의미 순서 유지).
        self.assertLess(policy_priority(h('no-codes',[],0),{}),policy_priority(h('local',['pyeongtaek'],1),{}))

    def test_unknown_residence_local_active_does_not_outrank_nationwide_rolling(self):
        # Y-035: 지역 정책은 신청 기간이 있어 '신청 중', 전국 정책은 상시라 신청 상태 미확인.
        # 사는 곳을 모르면 지역 정책도 해당 여부가 미확인이므로 전국 정책을 앞에 둔다.
        from agent.node_agents.search.retrieval_stability import order_policy_hits
        nationwide=[f'r{i}' for i in range(r.POLICY_NATIONWIDE_REGION_MIN)]
        def h(pid,codes,availability,region=None):
            attrs={'benefits':[],'region_codes':codes,'semantic_score':0.8 if pid=='local' else 0.7}
            if region: attrs['region_match']={'status':region}
            return {'source_id':pid,'name':pid,'availability':availability,'eligibility':{'status':'eligible'},'key_attributes':attrs}
        spec={'mode':'recommendations','semantic_query':'재무상담'}
        hits=[h('local',['gwangju'],'active'),h('national',nationwide,'unknown')]
        self.assertEqual([x['source_id'] for x in order_policy_hits(hits,spec)],['national','local'])
        # 사는 곳이 같은 지역이면 신청 중인 지역 정책이 앞이다(기존 규칙).
        hits=[h('local',['gwangju'],'active','matched_area'),h('national',nationwide,'unknown','matched_area')]
        self.assertEqual([x['source_id'] for x in order_policy_hits(hits,spec)],['local','national'])
        # 사는 곳을 알면 다른 지역 정책은 신청 중이어도 뒤로 간다. 지역을 직접 지정한 검색은 예외다.
        hits=[h('elsewhere',['ulsan'],'active','different_area'),h('mine',['gwangju'],'unknown','matched_area')]
        self.assertEqual([x['source_id'] for x in order_policy_hits(hits,spec)],['mine','elsewhere'])
        named={**spec,'retrieval':{'target_regions':['울산광역시']}}
        self.assertEqual([x['source_id'] for x in order_policy_hits(hits,named)],['elsewhere','mine'])

    def test_exact_id_no_name_fallback(self):
        s=r.Phase2Neo4jSearcher(None);req=request({'kind':'product_id','id':'p1'})
        with patch.object(r.base.Neo4jSearcher,'_facts',return_value=([fact()],False,[])) as base_facts,patch.object(s,'_identify') as identify:
            self.assertEqual(s._facts(req)[0],[fact()]);base_facts.assert_called_once();identify.assert_not_called()

    def test_name_fallback_revalidates_identity(self):
        s=r.Phase2Neo4jSearcher(None);req=request()
        with patch.object(r.base.Neo4jSearcher,'_facts',side_effect=[([],True,['FACT_TARGET_MISSING_OR_AMBIGUOUS']),([fact()],False,[])]) as base_facts,patch.object(s,'_identify',return_value=([{'id':'p1','name':'푸른 적금'}],'matched')):
            out=s._facts(req);self.assertEqual(out[0],[fact()]);self.assertIn('FACT_TARGET_NORMALIZED_MATCH',out[2]);self.assertEqual(base_facts.call_count,2)

    def test_product_default_no_extra_channel(self):
        s=r.Phase2Neo4jSearcher(None)
        req={'search_spec':{'mode':'recommendations','product_types':['savings']}}
        with patch.object(r.base.Neo4jSearcher,'_products',return_value=([],False,False,[])) as original,patch.object(s,'_lexical_rows') as lexical:
            s._products(req);original.assert_called_once_with(req);lexical.assert_not_called()


if __name__=='__main__':unittest.main()
