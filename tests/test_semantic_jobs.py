import os
import unittest
import uuid
from datetime import datetime, timezone

DSN = os.environ.get('TW_TEST_DATABASE_URL')

@unittest.skipUnless(DSN, 'requires isolated synthetic PostgreSQL')
class SemanticJobsTest(unittest.TestCase):
    def setUp(self):
        from telegram_wrapped.core.postgres import Repository
        from psycopg import sql
        import psycopg
        from psycopg.conninfo import make_conninfo
        schema = 'semantic_' + uuid.uuid4().hex
        with psycopg.connect(DSN, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        self.repo = Repository(make_conninfo(DSN, options='-c search_path=' + schema))
        self.repo.migrate()
        self.source = self.repo.save_import(account_namespace='synthetic', chat_id='synthetic', fingerprint=uuid.uuid4().hex, source={}, messages=[])
        job = self.repo.enqueue(uuid.uuid4().hex, {'chat_id':'synthetic'})
        claimed = self.repo.claim('synthetic')
        self.run_id = uuid.uuid4().hex
        config = {'schema_version':1,'timezone':'UTC','period_start':'2026-01-01T00:00:00+00:00','period_end':'2026-02-01T00:00:00+00:00','gap_seconds':1800,'long_gap_seconds':86400,'owner_id':'synthetic','mode':'written','chat_coverage':[]}
        self.repo.complete(job['id'], 'synthetic', self.source, {'run_id':self.run_id,'chat_id':'synthetic','analysis_config':config,'metrics':{'a1':{'status':'computed'}}}, {}, lease_token=claimed['lease_token'])

    def test_no_worker_and_revision_control(self):
        from telegram_wrapped.core import semantic_jobs as jobs
        self.assertFalse(jobs.readiness(self.repo)['ready'])
        with self.assertRaises(ValueError):
            jobs.enqueue(self.repo, self.run_id)
        jobs.publish_readiness(self.repo, {'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'abc','revision':'1','quant':'q','runtime':'test','context':4096,'max_tokens':128}}})
        revision = jobs.enqueue(self.repo, self.run_id)
        self.assertEqual(jobs.get(self.repo, revision)['status'], 'queued')
        self.assertEqual(jobs.enqueue(self.repo, self.run_id), revision)
        jobs.control(self.repo, revision, 'pause')
        self.assertEqual(jobs.get(self.repo, revision)['status'], 'paused')
        jobs.control(self.repo, revision, 'resume')
        jobs.control(self.repo, revision, 'cancel')
        self.assertEqual(jobs.get(self.repo, revision)['status'], 'cancelled')
        self.assertEqual(jobs.history(self.repo, self.run_id)[0]['id'], revision)


    def test_crash_resume_and_selective_model_reuse(self):
        import subprocess
        import sys
        import time
        from unittest.mock import patch
        from telegram_wrapped.core import semantic, semantic_jobs as jobs
        profiles = {'default':'a','overrides':{},'models':{
            name:{'id':name,'sha256':name,'revision':'1','quant':'q','runtime_version':'1','context':4096,'max_tokens':128,'gpu_layers':1}
            for name in ('a','b')}}
        jobs.publish_readiness(self.repo, profiles)
        revision = jobs.enqueue(self.repo, self.run_id)
        child = r"""
import os, time
from telegram_wrapped.core.postgres import Repository
from telegram_wrapped.core import semantic, semantic_jobs as jobs
repo=Repository(os.environ['SYNTHETIC_DSN'])
profiles={'default':'a','overrides':{},'models':{name:{'id':name,'sha256':name,'revision':'1','quant':'q','runtime_version':'1','context':4096,'max_tokens':128,'gpu_layers':1} for name in ('a','b')}}
semantic.prepare=lambda messages,config,stage,profile,count:[{'stage':stage,'prompt':stage+str(i),'schema':{},'message_ids':[]} for i in range(2)]
semantic.validate=lambda unit,data:data
semantic.aggregate=lambda messages,config,completed,totals:{'count':len(completed)}
class Runtime:
    count=lambda self,profile,text:1
    def __init__(self): self.calls=0
    def __call__(self,profile,prompt,schema):
        self.calls+=1
        if self.calls==2: time.sleep(120)
        return {'data':{'value':prompt},'input_tokens':1,'output_tokens':1}
jobs.process_revision(repo,jobs._claim(repo,'child'),profiles,Runtime())
"""
        env = {**os.environ, 'SYNTHETIC_DSN':self.repo.dsn}
        proc = subprocess.Popen([sys.executable,'-c',child], env=env)
        try:
            deadline = time.monotonic()+30
            while time.monotonic() < deadline:
                with self.repo._connect() as db:
                    count = db.execute("SELECT count(*) AS n FROM semantic_units WHERE revision_id=%s AND status='completed'", (revision,)).fetchone()['n']
                if count == 1:
                    break
                if proc.poll() is not None:
                    self.fail('worker exited before checkpoint')
                time.sleep(.1)
            self.assertEqual(count, 1)
        finally:
            proc.kill()
            proc.wait(timeout=10)
        with self.repo._connect() as db:
            db.execute("UPDATE semantic_revisions SET lease_until=now()-interval '1 second' WHERE id=%s", (revision,))
        class Runtime:
            def __init__(self): self.calls=[]
            def count(self,profile,text): return 1
            def __call__(self,profile,prompt,schema):
                self.calls.append(prompt)
                return {'data':{'value':prompt},'input_tokens':1,'output_tokens':1}
        def prepare(messages,config,stage,profile,count):
            return [{'stage':stage,'prompt':stage+str(i),'schema':{},'message_ids':[]} for i in range(2)]
        with patch.object(semantic,'prepare',prepare), patch.object(semantic,'validate',lambda unit,data:data), patch.object(semantic,'aggregate',lambda messages,config,completed,totals:{'count':len(completed)}):
            runtime = Runtime()
            with patch.object(semantic,'prepare',side_effect=AssertionError('must use persisted plan')):
                jobs.process_revision(self.repo,jobs._claim(self.repo,'resumed'),profiles,runtime)
            self.assertEqual([x.split('\n')[0] for x in runtime.calls],['themes1','events0','events1'])
            self.assertEqual(jobs.get(self.repo,revision)['status'],'completed')
            self.assertEqual(jobs.get(self.repo,revision)['done'],4)
            changed = jobs.enqueue(self.repo,self.run_id,assignments={'events':'b'})
            runtime = Runtime()
            jobs.process_revision(self.repo,jobs._claim(self.repo,'changed'),profiles,runtime)
            self.assertEqual(runtime.calls,['events0','events1'])
            with self.repo._connect() as db:
                reused = db.execute("SELECT stage,count(*) AS n FROM semantic_units WHERE revision_id=%s AND reused_from=%s GROUP BY stage", (changed,revision)).fetchall()
            self.assertEqual(reused,[{'stage':'themes','n':2}])
            self.assertEqual(jobs.get(self.repo,changed)['metrics']['count'],4)
            self.assertEqual(len(jobs.history(self.repo,self.run_id)),2)


    def test_attachment_freezes_profile_before_run(self):
        from telegram_wrapped.core import semantic_jobs as jobs
        profiles = {'default':'a','overrides':{},'models':{name:{'id':name,'sha256':name,'revision':'1','context':4096} for name in ('a','b')}}
        jobs.publish_readiness(self.repo,profiles)
        ordinary = self.repo.enqueue(uuid.uuid4().hex, {'chat_id':'synthetic'})
        jobs.attach(self.repo, ordinary['id'])
        profiles['default'] = 'b'
        jobs.publish_readiness(self.repo,profiles)
        claimed = self.repo.claim('ordinary')
        run = self.repo.get_run(self.run_id)
        new_id = uuid.uuid4().hex
        run['run_id'] = new_id
        self.repo.complete(ordinary['id'],'ordinary',self.source,run,{},lease_token=claimed['lease_token'])
        jobs._attachments(self.repo)
        revision = jobs.history(self.repo,new_id)[0]
        self.assertEqual(revision['snapshot']['assignments'],{'themes':'a','events':'a'})

    def test_failed_unit_does_not_block_independent_stage(self):
        from unittest.mock import patch
        from telegram_wrapped.core import semantic, semantic_jobs as jobs
        profiles = {'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'a','revision':'1','context':4096}}}
        jobs.publish_readiness(self.repo,profiles)
        revision = jobs.enqueue(self.repo,self.run_id)
        class Runtime:
            def __init__(self): self.calls=[]
            def count(self,profile,text): return 1
            def __call__(self,profile,prompt,schema):
                self.calls.append(prompt)
                if prompt.startswith('themes'): raise ValueError('bad output')
                return {'data':{'value':prompt}}
        runtime = Runtime()
        prepare = lambda messages,config,stage,profile,count:[{'stage':stage,'prompt':stage,'schema':{},'message_ids':[]}]
        aggregate = lambda messages,config,completed,totals:{'count':len(completed)}
        with patch.object(semantic,'prepare',prepare),patch.object(semantic,'validate',lambda unit,data:data),patch.object(semantic,'aggregate',aggregate):
            jobs.process_revision(self.repo,jobs._claim(self.repo,'worker'),profiles,runtime)
        self.assertEqual([x.split('\n')[0] for x in runtime.calls],['themes','themes','themes','events'])
        result=jobs.get(self.repo,revision)
        self.assertEqual((result['status'],result['done'],result['total'],result['metrics']['count']),('failed',1,2,1))
        jobs.control(self.repo,revision,'retry')
        self.assertEqual(jobs.get(self.repo,revision)['status'],'queued')


    def test_real_semantic_contract_with_synthetic_message(self):
        from telegram_wrapped.analytics.models import Message, MessageKey
        from telegram_wrapped.core import semantic_jobs as jobs
        key = MessageKey('synthetic', 'synthetic', 1)
        msg = Message(key, actor_id='synthetic', timestamp=datetime(2026,1,2,tzinfo=timezone.utc), timestamp_precision='second', written_text='Synthetic sentence.')
        source = self.repo.save_import(account_namespace='synthetic',chat_id='synthetic',fingerprint=uuid.uuid4().hex,source={},messages=[msg])
        ordinary = self.repo.enqueue(uuid.uuid4().hex,{'chat_id':'synthetic'})
        claimed = self.repo.claim('ordinary')
        run = self.repo.get_run(self.run_id)
        run['run_id']=uuid.uuid4().hex
        self.repo.complete(ordinary['id'],'ordinary',source,run,{},lease_token=claimed['lease_token'])
        profiles={'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'a','revision':'1','runtime':'test','context':4096,'max_tokens':128}}}
        jobs.publish_readiness(self.repo,profiles)
        revision=jobs.enqueue(self.repo,run['run_id'])
        class Runtime:
            def count(self,profile,text): return len(text)//10
            def __call__(self,profile,prompt,schema): return {'data':{'items':[]},'input_tokens':10,'output_tokens':2}
        jobs.process_revision(self.repo,jobs._claim(self.repo,'worker'),profiles,Runtime())
        result=jobs.get(self.repo,revision)
        self.assertEqual((result['status'],result['done'],result['total']),('completed',2,2))
        self.assertIn('i1',result['metrics'])


    def test_changed_preparation_does_not_duplicate_existing_units(self):
        from unittest.mock import patch
        from psycopg.types.json import Jsonb
        from telegram_wrapped.core import semantic, semantic_jobs as jobs
        profiles={'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'a','runtime_sha256':'runtime-a','revision':'1','context':4096}}}
        jobs.publish_readiness(self.repo,profiles)
        revision=jobs.enqueue(self.repo,self.run_id)
        with self.repo._connect() as db:
            db.execute("INSERT INTO semantic_units(revision_id,unit_key,stage,position,unit,status,result) VALUES(%s,'old-key','themes',0,%s,'completed',%s)", (revision,Jsonb({}),Jsonb({})))
        class Runtime:
            def count(self,profile,text): return 1
        with patch.object(semantic,'prepare',lambda messages,config,stage,profile,count:[{'stage':stage,'prompt':'changed','schema':{}}]):
            jobs.process_revision(self.repo,jobs._claim(self.repo,'worker'),profiles,Runtime())
        result=jobs.get(self.repo,revision)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['total'],1)
        self.assertEqual(result['snapshot']['profiles']['a']['runtime_sha256'],'runtime-a')


    def test_retry_uses_stricter_prompt_without_mutating_unit(self):
        from unittest.mock import patch
        from telegram_wrapped.core import semantic, semantic_jobs as jobs
        profiles={'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'a','context':4096}}}
        jobs.publish_readiness(self.repo,profiles)
        revision=jobs.enqueue(self.repo,self.run_id,stages=['themes'])
        class Runtime:
            def __init__(self): self.prompts=[]
            def count(self,profile,text): return 1
            def __call__(self,profile,prompt,schema):
                self.prompts.append(prompt)
                if len(self.prompts)==1: raise ValueError('invalid')
                return {'data':{}}
        runtime=Runtime()
        with patch.object(semantic,'prepare',lambda *args:[{'stage':'themes','prompt':'base','schema':{}}]), patch.object(semantic,'validate',lambda unit,data:data), patch.object(semantic,'aggregate',lambda *args:{}), patch.object(semantic,'retry_prompt',lambda unit,attempt:unit['prompt']+str(attempt)):
            jobs.process_revision(self.repo,jobs._claim(self.repo,'worker'),profiles,runtime)
        self.assertEqual(runtime.prompts,['base0','base1'])
        with self.repo._connect() as db:
            unit=db.execute('SELECT unit,attempts FROM semantic_units WHERE revision_id=%s',(revision,)).fetchone()
        self.assertEqual(unit['unit']['prompt'],'base')
        self.assertEqual(unit['attempts'],2)


    def test_pause_during_preparation_stops_before_inference(self):
        from unittest.mock import patch
        from telegram_wrapped.core import semantic, semantic_jobs as jobs
        profiles={'default':'a','overrides':{},'models':{'a':{'id':'a','sha256':'a','context':4096}}}
        jobs.publish_readiness(self.repo,profiles)
        revision=jobs.enqueue(self.repo,self.run_id)
        class Runtime:
            def count(self,profile,text): raise AssertionError('should pause before tokenization')
        def prepare(messages,config,stage,profile,count):
            jobs.control(self.repo,revision,'pause')
            count('text')
            return []
        with patch.object(semantic,'prepare',prepare):
            jobs.process_revision(self.repo,jobs._claim(self.repo,'worker'),profiles,Runtime())
        self.assertEqual(jobs.get(self.repo,revision)['status'],'paused')


    def test_only_lock_owner_runs_and_lock_is_not_in_transaction(self):
        import subprocess, sys, time
        env = {**os.environ,'TW_DATABASE_URL':self.repo.dsn}
        cmd = [sys.executable,'-m','telegram_wrapped.core.semantic_jobs']
        owner = subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        other = None
        try:
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                with self.repo._connect() as db:
                    row=db.execute("SELECT a.state,a.xact_start FROM pg_locks l JOIN pg_stat_activity a ON a.pid=l.pid WHERE l.locktype='advisory' AND l.objid=74212605 AND l.granted").fetchone()
                if row: break
                time.sleep(.1)
            self.assertIsNotNone(row)
            self.assertEqual((row['state'],row['xact_start']),('idle',None))
            other=subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.assertNotEqual(other.wait(timeout=5),0)
        finally:
            if other and other.poll() is None: other.kill(); other.wait()
            owner.kill(); owner.wait()


    def test_idle_worker_closes_runtime(self):
        import subprocess, sys, time, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'closed'
            env = {**os.environ,'TW_DATABASE_URL':self.repo.dsn,'SYNTHETIC_MARKER':str(marker)}
            code = """import os
from pathlib import Path
from telegram_wrapped.core import semantic_runtime, semantic_jobs
class FakeRuntime:
 def close(self): Path(os.environ['SYNTHETIC_MARKER']).write_text('closed')
semantic_runtime.Runtime=FakeRuntime
semantic_jobs.main()
"""
            proc = subprocess.Popen([sys.executable,'-c',code],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                deadline=time.monotonic()+20
                while time.monotonic()<deadline and not marker.exists() and proc.poll() is None: time.sleep(.1)
                self.assertTrue(marker.exists())
            finally:
                if proc.poll() is None: proc.kill()
                proc.wait()

if __name__ == '__main__':
    unittest.main()
