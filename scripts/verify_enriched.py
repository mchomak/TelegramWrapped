import hashlib, json, sqlite3, sys
from pathlib import Path
from telegram_wrapped.discovery import _media_path
root=Path.cwd()
original=(root/sys.argv[1]/'result.json')
copy=(root/'output/enriched'/sys.argv[1]/'result.with-transcripts.json')
a=json.loads(original.read_text(encoding='utf-8-sig'))
b=json.loads(copy.read_text(encoding='utf-8-sig'))
def chats(d):
    return [d] if isinstance(d.get('messages'),list) else d['chats']['list']
db=sqlite3.connect((root/'data_local/progress.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
count=0
for old,new in zip(chats(a),chats(b),strict=True):
    for x,y in zip(old['messages'],new['messages'],strict=True):
        if not isinstance(y,dict) or 'local_asr' not in y: continue
        extra=y.pop('local_asr')
        assert x==y
        path,sha,err=_media_path(original.parent,x.get('file'))
        assert path and not err and sha==extra['media_sha256']
        job=extra['result_job_id']
        row=db.execute("select result_hash from jobs where id=? and status='completed'",(job,)).fetchone()
        assert row
        raw=(root/'output'/f'{job}.{row[0]}.json').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==row[0]
        asr=json.loads(raw)
        assert asr['text']==extra['text'] and asr['source_sha256']==sha
        assert asr['source']['message_id']==str(x['id'])
        assert asr['source']['file']==x['file']
        count+=1
assert a==b
print(json.dumps({'verified_insertions':count,'unchanged_original_structure':True}))
