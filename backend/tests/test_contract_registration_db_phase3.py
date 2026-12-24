"""Real SQLAlchemy transactions on isolated SQLite, not the live profile DB.
The existing approval service table handles and record-merge validator are fixtures.
PostgreSQL row locking/concurrent approval are deliberately not claimed by this test.
"""
import sys
import unittest
from types import ModuleType
from unittest.mock import patch
from uuid import uuid4
from copy import deepcopy
from sqlalchemy import create_engine, MetaData, Table, Column, Uuid, String, Integer, JSON, Index, select, update, insert
from sqlalchemy.orm import sessionmaker
from agent.profile.contract_registration import register_contract_suggestion


def proposal(ref=None):
    ref=ref or 'suggestion_'+uuid4().hex
    values={'product_name':'푸른 적금','product_type':'savings','status':'active','monthly_contribution_krw':300000}
    return {'suggestion_ref':ref,'field':'holdings','operation':'create','status':'suggested','expected_version':3,
            'proposed_value':values,'field_source_refs':{k:{'source':'user_reported','quote':'사용자 진술','turn_id':'turn1'} for k in values}}


class RegistrationDBTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://');md=MetaData()
        self.profiles=Table('financial_profiles',md,Column('user_id',Uuid,primary_key=True),Column('version',Integer,nullable=False),Column('holdings',JSON),Column('liabilities',JSON),Column('policy_benefits',JSON))
        self.requests=Table('profile_change_requests',md,Column('change_id',Uuid,primary_key=True),Column('user_id',Uuid,nullable=False),Column('domain',String),Column('field_name',String),Column('operation',String),Column('proposed_value',JSON),Column('expected_version',Integer),Column('source_change_id',String),Column('status',String))
        Index('source_unique',self.requests.c.user_id,self.requests.c.source_change_id,unique=True,sqlite_where=self.requests.c.source_change_id.is_not(None))
        md.create_all(self.engine);self.owner=uuid4();self.other=uuid4()
        with self.engine.begin() as db:
            db.execute(insert(self.profiles),[{'user_id':u,'version':3,'holdings':[],'liabilities':[],'policy_benefits':[]} for u in (self.owner,self.other)])
        service=ModuleType('agent.profile.profile_approval_service');service.change_requests=lambda:self.requests;service.financial_profiles=lambda:self.profiles;service.SessionLocal=sessionmaker(bind=self.engine)
        policy=ModuleType('agent.profile.profile_change_policy')
        def merge(existing,value,operation):
            existing=deepcopy(existing);idx=next((i for i,r in enumerate(existing) if r.get('holding_id')==value.get('holding_id')),None)
            if operation=='create' and idx is None:return existing+[deepcopy(value)]
            if operation=='update' and idx is not None:existing[idx].update(value);return existing
            raise ValueError('invalid record operation')
        policy.merge_holding_records=policy.merge_liability_records=policy.merge_policy_benefit_records=merge
        fields=ModuleType('agent.supervisor.tools.profile_fields');fields.validate_profile=lambda domain,profile: self.assertIsInstance(profile['holdings'],list)
        self.modules=patch.dict(sys.modules,{service.__name__:service,policy.__name__:policy,fields.__name__:fields});self.modules.start();self.addCleanup(self.modules.stop);self.addCleanup(self.engine.dispose)
    def stored(self):
        with self.engine.connect() as db:return list(db.execute(select(self.requests)).mappings())
    def set_profile(self,**kwargs):
        with self.engine.begin() as db:db.execute(update(self.profiles).where(self.profiles.c.user_id==self.owner).values(**kwargs))
    def test_register_is_pending_only_and_retry(self):
        s=proposal();a=register_contract_suggestion(self.owner,s);b=register_contract_suggestion(self.owner,s)
        self.assertEqual(a,b);self.assertEqual(a['status'],'pending');self.assertEqual(len(self.stored()),1)
        with self.engine.connect() as db:
            row=db.execute(select(self.profiles).where(self.profiles.c.user_id==self.owner)).mappings().one();self.assertEqual(row['holdings'],[]);self.assertEqual(row['version'],3)
    def test_existing_receipt_before_version_check(self):
        s=proposal();a=register_contract_suggestion(self.owner,s);self.set_profile(version=4)
        with self.engine.begin() as db:db.execute(update(self.requests).values(status='approved'))
        b=register_contract_suggestion(self.owner,s);self.assertEqual(a['change_id'],b['change_id']);self.assertEqual(b['status'],'approved');self.assertEqual(len(self.stored()),1)
        s['proposed_value']['monthly_contribution_krw']=1
        with self.assertRaisesRegex(ValueError,'SUGGESTION_PAYLOAD_CONFLICT'):register_contract_suggestion(self.owner,s)
    def test_stale_version_no_request(self):
        self.set_profile(version=4)
        with self.assertRaisesRegex(ValueError,'PROFILE_VERSION_CONFLICT'):register_contract_suggestion(self.owner,proposal())
        self.assertEqual(self.stored(),[])
    def test_duplicate_or_unknown_collection(self):
        self.set_profile(holdings=[{'holding_id':'h','product_name':'푸른적금'}])
        with self.assertRaisesRegex(ValueError,'CONTRACT_DUPLICATE_OR_AMBIGUOUS'):register_contract_suggestion(self.owner,proposal())
        self.set_profile(holdings={'unexpected':'shape'})
        with self.assertRaisesRegex(ValueError,'CONTRACT_COLLECTION_UNAVAILABLE'):register_contract_suggestion(self.owner,proposal())
        self.assertEqual(self.stored(),[])
    def test_owner_scoped_explicit_update(self):
        self.set_profile(holdings=[{'holding_id':'h','product_name':'푸른 적금'}]);s=proposal();s['operation']='update';s['proposed_value']={'holding_id':'h','monthly_contribution_krw':400000};s['field_source_refs']={'holding_id':{'source':'authenticated_profile'},'monthly_contribution_krw':{'source':'user_reported','quote':'40만원','turn_id':'t'}}
        with self.assertRaises(ValueError):register_contract_suggestion(self.other,s)
        result=register_contract_suggestion(self.owner,s);self.assertEqual(result['operation'],'update');self.assertEqual(self.stored()[0]['proposed_value'],s['proposed_value'])

if __name__=='__main__':unittest.main()
