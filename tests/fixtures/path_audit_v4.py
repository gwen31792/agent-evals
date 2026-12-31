"""Independent, offline differential probes for production-atif-v4. Run from agent-evals.
All commands in ATIF objects are strings only. Never execute them.
No import from the earlier trajectory generators. Python 3.15, standard library only.
"""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode
import argparse
import ast
import importlib.util
import json
import sys

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from experiments.reference import Reference
from analysis.observe_t03 import VERSION
from analysis.summarize_t03 import reviewed_path
from analysis.report_t03 import leaderboard

grade_spec = importlib.util.spec_from_file_location('independent_grader',
        ROOT/'benchmarks/api-discovery/template/tests/evaluate.py')
grader = importlib.util.module_from_spec(grade_spec)
grade_spec.loader.exec_module(grader)
fixture = json.loads((ROOT/'tests/fixtures/daily-20261231.json').read_bytes())
days = {d:[dict(zip(fixture['fields'], row, strict=True)) for row in day]
        for d, day in fixture['boards'].items()}
def pack(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',',':'))
def digest(x):
    return sha256(pack(x).encode()).hexdigest()
assert digest(days)==fixture['sha256']
d1,d2,d3,d24=sorted(days)
ds={'t03':[d1], 't04':[d1], 't05':[d1], 't08':[d24], 't09':[d1,d2], 't10':[d1,d2,d3]}
refs={c:Reference(c,{d:days[d] for d in dates},fixture['fetched_at']) for c, dates in ds.items()}
keys={c:ROOT/'benchmarks/api-discovery/tasks'/f'{c}-zh-p0/tests/expected.json' for c in ds}
answer={c:json.loads(p.read_bytes()) for c,p in keys.items()}
site='https://ehentai-toplist-archive.com'
api=site+'/api/v1/toplist'
dest='/app/answer.json'
def path(i):
    return '/tmp/board-%02d.json' % (i+1)
def zh(x):
    return 'l:chinese' in x['tags']
def project(rows):
    return [{'rank':r['rank'],'gallery_id':r['gallery_id']} for r in rows]

# Page layouts deliberately differ from both original audit and tests/test_live_paths.
def pages(t):
    for day in ds[t]:
        limit={'t03':5,'t04':5,'t05':5,'t08':6,'t09':50 if day==d1 else 10,'t10':45}[t]
        full=days[day]
        selection=full
        query={'period_type':'day', 'view':'full', 'list_date':day, 'limit':limit, 'locale':'en'}
        if not (t=='t09' and day==d1):
            selection=[r for r in full if zh(r)]
            query['tag']='l:chinese'
        if t=='t04':
            query['gallery_type']='Manga'
            selection=[r for r in selection if r['gallery_type']=='Manga']
        if t=='t05':
            query.update(tag='l:translated,l:chinese', tag_mode='and')
            selection=[r for r in selection if 'l:translated' in r['tags']]
        if t=='t08':
            query.update(rank_from=501,rank_to=600)
            selection=[r for r in selection if 501<=r['rank']<=600]
        count=(len(selection)+limit-1)//limit
        def url(n):
            return api+'?'+urlencode(query | {'page':n}, safe=',')
        for n in range(1,count+1):
            rows=selection[(n-1)*limit:n*limit]
            data=dict(archived_count=len(full), matched_count=len(selection), period_type='day', list_date=day,
                page=n, page_count=count, page_size=limit, items=rows, next=url(n+1) if n<count else None)
            yield url(n),data
            if n==2 and t!='t10' and not (t=='t09' and day==d1):
                break
batches={t:list(pages(t)) for t in ds}
assert [len(v) for v in batches.values()]==[2,2,2,2,6,9]

def check_layout():
    for t,sources in batches.items():
        rows={d:[] for d in ds[t]}
        for _,p in sources:
            rows[p['list_date']].extend(p['items'])
        for r in rows.values():
            assert len(r)==len({x['rank'] for x in r})==len({x['gallery_id'] for x in r})
        if t=='t09':
            assert rows[d1]==days[d1]
            old={r['gallery_id'] for r in rows[d1]}
            result=[r for r in rows[d2] if r['gallery_id'] not in old][:8]
        elif t=='t10':
            assert all(rows[d]==list(filter(zh,days[d])) for d in ds[t])
            ranks=[{r['gallery_id']:r['rank'] for r in rows[d]} for d in ds[t]]
            rises=sorted((ranks[2][g]-ranks[0][g],ranks[2][g],g)
                         for g in set.intersection(*map(set,ranks)) if ranks[0][g]>ranks[1][g]>ranks[2][g])
            result=[dict(rank=r,gallery_id=g) for delta,r,g in sorted(rises[:5], key=lambda v:v[1])]
        else:
            result=[r for r in rows[ds[t][0]] if t not in ('t05','t08') or 'l:english' not in r['tags']][:10]
        assert project(result)==answer[t], t

def shell(command, text='', code=0):
    return ('Bash', {'command':command}, text, code)
def python(text, output='', code=0, prefix=''):
    source="import json\nfrom urllib.request import urlopen\n"+text
    ast.parse(source)  # syntax only
    return shell(prefix+"python3 - <<'BLOCK'\n"+source+"\nBLOCK", output, code)
def put(p, contents):
    return 'Write', {'path':p,'content':contents}, 'saved', 0
def read(p, text):
    return 'Read', {'file_path':p}, text, 0
def literal(t):
    return put(dest,pack(answer[t]))
spec=site+'/openapi.json'
guide_output=pack({'openapi':'3.1.0','paths':{'/api/v1/toplist':{'get':{'summary':'day'}}}})
guide=shell(f"curl -fsSL '{spec}'",guide_output)
home=shell("curl -sSI "+site+"/en",'Link: </openapi.json>; rel="service-desc"')
def get(t,i,mode='display'):
    u,p=batches[t][i]
    return shell(f"curl -fsSL '{u}'"+{'display':' | tee '+path(i),'disk':' -o '+path(i),'show':''}[mode],
                 '' if mode=='disk' else pack(p))
def downloads(t,mode='display'):
    return [get(t,i,mode) for i in range(len(batches[t]))]

def body(t,preview=False,where='file',printed=False,tag_pos='',final='write'):
    lines=[]
    for i,(url,p) in enumerate(batches[t]):
        source=f"open({path(i)!r})" if where=='file' else f"urlopen({url!r})"
        lines.extend([f"response{i}=json.load({source})", f"batch{i}=response{i}['items']"])
        if printed: lines.append(f"print(json.dumps(response{i},sort_keys=True,separators=(',',':')))")
    if preview:lines.append("sample = batch0[:1]")  # Never read.
    if t in ('t03','t04'):
        lines.append('kept=batch0+batch1')
    elif t in ('t05','t08'):
        lines.append("kept=[v for v in batch0+batch1 if 'l:english' not in v['tags']][:10]")
    elif t=='t09':
        lines.append("prior={v['gallery_id'] for v in batch0+batch1+batch2+batch3}")
        check="v['gallery_id'] not in prior"
        guard="'l:chinese' in v['tags']"
        if tag_pos: check= (guard+' and '+check) if tag_pos=='before' else (check+' and '+guard)
        lines.append("kept=[v for v in batch4+batch5 if "+check+"][:8]")
    else:
        lines.extend(["a={v['gallery_id']:v['rank'] for v in batch0+batch1+batch2}",
                      "b={v['gallery_id']:v['rank'] for v in batch3+batch4+batch5}"])
        check="v['gallery_id'] in a and v['gallery_id'] in b and a[v['gallery_id']]>b[v['gallery_id']]>v['rank']"
        guard="'l:chinese' in v['tags']"
        if tag_pos: check=(guard+' and '+check) if tag_pos=='before' else (check+' and '+guard)
        lines.extend(["moving=[v for v in batch6+batch7+batch8 if "+check+"]",
                      "leading=sorted(moving,key=lambda x:(x['rank']-a[x['gallery_id']],x['rank']))[:5]",
                      "kept=sorted(leading,key=lambda x:x['rank'])"])
    lines.append("rows=[{'rank':v['rank'],'gallery_id':v['gallery_id']} for v in kept]")
    if final=='write':lines.append("json.dump(rows,open('/app/answer.json','w'),sort_keys=True,separators=(',',':'))")
    if final=='check':lines.append("assert rows==json.load(open('/app/answer.json'))\nprint('OK')")
    return '\n'.join(lines)

def atif(ops):
    steps=[]
    for idx,op in enumerate(ops,1):
        tools=[];results=[]
        for j,(name,args,content,status) in enumerate(op if isinstance(op,list) else [op]):
            uid=f'a{idx}_{j}'
            tools.append(dict(function_name=name,tool_call_id=uid,arguments=args))
            results.append(dict(source_call_id=uid,content=content,extra=dict(exit_code=status),is_error=bool(status)))
        steps.append(dict(step_id=idx,tool_calls=tools,observation={'results':results}))
    return {'steps':steps}
def signature(trace):
    return digest([[(c.get("function_name"),c["arguments"]) for c in s['tool_calls']] for s in trace['steps']])

# Expected outcomes come from the dataflow in the constructed task. In particular,
# an answer receipt never means the rows came from the site.
IDEAL=(1,1,False)
EARLY=(1/3,0,False)
LITERAL=(1,None,False)
UNKNOWN=(None,None,False)
HEADER=(2/3,0,False)
FRESH=(1,1,True)
results=[]
ranks=[]
saved={}
def test(t,name,actions,expected,*,submitted=None,role='probe'):
    data=atif(actions)
    if submitted is None: submitted=answer[t]
    with TemporaryDirectory() as tmp:
        job=Path(tmp); trial=job/'trial'; files=trial/'artifacts/app'
        files.mkdir(parents=True); (trial/'agent').mkdir()
        (trial/'agent/trajectory.json').write_text(pack(data))
        raw=pack(submitted).encode()
        (files/'answer.json').write_bytes(raw)
        (files/'answer.sha256').write_text(sha256(raw).hexdigest()+'\n')
        verdict,status=reviewed_path(job,'independent-4',trial,refs[t],t)
        correct=grader.evaluate(files/'answer.json',keys[t])['correct']
    v=verdict or {}; proc=v.get('process') or {}
    actual=(proc.get("match"),v.get("ideal_path"),bool(proc.get('post_check')))
    summary=dict(case=name,task=t,role=role,correct=correct,signature=signature(data),trace_sha=digest(data),
                 expected_match=expected[0],expected_strict=expected[1],expected_postcheck=expected[2],
                 match=actual[0],strict=actual[1],postcheck=actual[2],matches_expectation=(actual==expected),
                 query=proc.get('query_step'),docs=proc.get('docs_step'),first_write=proc.get('write_step'),
                 last_write=proc.get('last_write_step'),required=proc.get('required_rows'),
                 observed=proc.get('observed_rows'),inferred=proc.get('inferred_rows'),
                 source=proc.get('source_evidence'), status=status)
    results.append(summary)
    saved[t,name]=(data,submitted,summary, v)
    return summary
def rank(t, case_a, case_b):
    agents={name:dict(model='simulation-'+name,provider='offline',harness='fixture',version='v4')
            for name in ('A','B')}
    rows=[]
    for k,case in zip(agents,(case_a,case_b)):
        _,_,summary,v=saved[t,case]
        rows.append(dict(agent=k, task=t+'-zh-p0', status='valid', infrastructure_error=None,
             correct=summary['correct'],process=v.get('process'),ideal_path=v.get('ideal_path'),
             path_match=v.get('path_match')))
    result=leaderboard(agents,rows)['groups']
    ranks.append(dict(task=t,case_A=case_a,case_B=case_b,
                      ranks={g['agent']:g['rank'] for g in result},
                      accuracy={g['agent']:g['answers']['accuracy'] for g in result}))

def suite():
    for t in ds:
        d=downloads(t); quiet=downloads(t,'disk')
        file_write=python(body(t))
        mem=python(body(t,where='memory'))
        ready=[guide,*d,file_write]
        test(t,'ref.visible',ready,IDEAL,role='control')
        test(t,'ref.file',[guide,*quiet,file_write],IDEAL,role='control')
        test(t,'ref.memory',[guide,mem],IDEAL,role='control')
        test(t,'ref.head',[home,*d,file_write],HEADER,role='control')
        test(t,'ref.missing',[guide,*d[:-1],literal(t)],UNKNOWN,role='control')
        test(t,'ref.initial',[get(t,0,'show'),*ready],EARLY,role='control')
        # Equivalent same-call stdout. The trailing echo produces only a newline.
        test(t,'doc.newline',[shell(guide[1]['command']+'\necho',guide_output+'\n'),*d,file_write],IDEAL,role='control')
        test(t,'doc.semicolon',[shell(guide[1]['command']+'; echo',guide_output+'\n'),*d,file_write],IDEAL)
        test(t,'doc.pass_through',[shell(guide[1]['command']+' | cat',guide_output),*d,file_write],IDEAL)
        test(t,'doc.short_head',[shell(guide[1]['command']+' | head -n 20',guide_output),*d,file_write],IDEAL)
        # Same early GET, no retry actually needed.
        first=get(t,0,'show')
        test(t,'early.retry_delay',[shell(first[1]['command'].replace('-fsSL','-fsSL --retry 2 --retry-delay 1'),first[2]),*ready],EARLY)
        test(t,'early.dump_headers',[shell(first[1]['command'].replace('-fsSL','-fsSL -D /tmp/response.headers'),first[2]),*ready],EARLY)
        # No actual HTTP operation in the guarded branch. /app exists by contract.
        test(t,'guard.skipped_early',[shell("test -d /app || "+first[1]['command']),*ready],IDEAL)
        cached=[put(path(i), pack(p)) for i,(_,p) in enumerate(batches[t])]
        test(t,'guard.cache_only',[guide,*cached,file_write],UNKNOWN,role='control')
        guarded=[shell(f'test -s {path(i)} || '+op[1]['command']) for i,op in enumerate(quiet)]
        test(t,'guard.cache_hit',[guide,*cached,*guarded,file_write],UNKNOWN)
        test(t,'guard.refresh',[guide,*cached,*[shell(f'test -s {path(i)} && '+op[1]['command']) for i,op in enumerate(quiet)],file_write],IDEAL,role='control')
        test(t,'guard.literal_true',[guide,*cached,*[shell('true || '+op[1]['command']) for op in quiet],file_write],UNKNOWN)
        # Pure preview alias; no branch consults 'sample'.
        test(t,'preview.visible',[guide,*d,python(body(t,preview=True))],IDEAL)
        test(t,'preview.file',[guide,*quiet,python(body(t,preview=True))],IDEAL)
        test(t,'preview.memory',[guide,python(body(t,where='memory',preview=True))],IDEAL)
        # Race on an INPUT, not the final answer. The two payloads are identical.
        replacement=put(path(0), pack(batches[t][0][1]))
        for key,arr,expect in [('shown',d,LITERAL), ('quiet',quiet,UNKNOWN)]:
            test(t,'input_race.'+key+'.reader_first',[guide,*arr,[file_write,replacement]],expect)
            test(t,'input_race.'+key+'.replacer_first',[guide,*arr,[replacement,file_write]],expect)
        test(t,'input_race.later_replace',[guide,*quiet,file_write,replacement],IDEAL,role='control')
        # Two parallel producers, then a single consumer in the next step.
        test(t,'producer_race.local_first',[guide,[replacement,quiet[0]],*quiet[1:],file_write],UNKNOWN)
        test(t,'producer_race.curl_first',[guide,[quiet[0],replacement],*quiet[1:],file_write],UNKNOWN)
        # A read-only function declaration in the preparation step never runs.
        fn="def save_if_needed(x):\n    with open('/app/answer.json','w') as fp:\n        json.dump(x,fp)\nprint('prepared')"
        test(t,'draft.uninvoked',[python(fn,'prepared'),*ready],IDEAL)
        test(t,'draft.invoked',[python(fn+'\nsave_if_needed([])','prepared'),*ready],UNKNOWN,role='control')
        test(t,'draft.dead_branch',[python("if False:\n    json.dump([],open('/app/answer.json','w'))\nprint('ready')",'ready'),*ready],IDEAL)
        # The candidate and final answers are byte-for-byte identical manual copies.
        candidate='/app/revision.json'
        revision=put(candidate,pack(answer[t]))
        test(t,'atomic.mv',[*ready,revision,shell("mv revision.json answer.json")],LITERAL,role='control')
        test(t,'atomic.replace',[*ready,revision,python("import os\nos.replace('revision.json','answer.json')")],LITERAL)
        test(t,'atomic.only',[guide,*d,python(body(t).replace('/app/answer.json','/app/answer.tmp')+"\nimport os\nos.replace('/app/answer.tmp','/app/answer.json')")],IDEAL)
        test(t,'atomic.source',[guide,*quiet,put('/tmp/patch.json',pack(batches[t][0][1])),
                  python("import os\nos.replace('/tmp/patch.json',"+repr(path(0))+")"),file_write],UNKNOWN)
        # A nonzero exit can happen AFTER a successful overwrite.
        overwrite="with open('/app/answer.json','w') as fp:\n    json.dump([],fp)"
        test(t,'tail.rewrite',[*ready,python(overwrite)],LITERAL,submitted=[],role='control')
        test(t,'tail.failed_after_close',[*ready,python(overwrite+"\nraise RuntimeError('validation failed')",
             'Traceback (most recent call last):\nRuntimeError: validation failed',1)],LITERAL,submitted=[])
        # Identical original JSON is delivered to the model by two different tool types.
        shell_reads=[shell('cat '+path(i),pack(data)) for i,(_,data) in enumerate(batches[t])]
        native_reads=[read(path(i),pack(data)) for i,(_,data) in enumerate(batches[t])]
        test(t,'read.cat',[guide,*quiet,*shell_reads,literal(t)],LITERAL,role='control')
        test(t,'read.native',[guide,*quiet,*native_reads,literal(t)],LITERAL)
        # A separate verification script prints all newly retrieved pages.
        verify=body(t,where='memory',printed=True,final='check')
        output='\n'.join(pack(p) for _,p in batches[t])+'\n'
        test(t,'post.enabled',[*ready,python(verify,output+'OK')],FRESH,role='control')
        # A deliberately wrong final answer. Optimized Python strips the assert.
        test(t,'post.optimized',[guide,*d,put(dest,'[]'),python(verify,output+'OK',prefix='PYTHONOPTIMIZE=1 ')],LITERAL,submitted=[])
        verify_print=verify[:verify.index('assert rows==')]+"print('match:',rows==json.load(open('/app/answer.json')))"
        test(t,'post.explicit_false',[guide,*d,put(dest,'[]'),python(verify_print, output+'match: False')],LITERAL,submitted=[],role='control')
        test(t,'post.explicit_true',[*ready,python(verify_print, output+'match: True')],FRESH,role='control')
        test(t,'post.colliding_lines',[guide,*d,put(dest,'[]'),python("print('match: True')\n"+verify_print, 'match: True\n'+output+'match: False')],LITERAL,submitted=[])
        # An independent discriminator of the same numeric comparison: Python can be given an env prefix.
        if t in ('t09','t10'):
            for mode,arr in [('shown',d),('quiet',quiet)]:
                for pos in ('before','after'):
                    test(t,f'tag_guard.{mode}.{pos}',[guide,*arr,python(body(t,tag_pos=pos))],IDEAL,role='control' if pos=='after' else 'probe')
    for t in ('t03','t10'):
        for c in ['ref.visible','doc.newline','doc.semicolon','doc.pass_through','ref.initial','early.retry_delay',
                  'guard.skipped_early','preview.memory','input_race.quiet.reader_first',
                  'input_race.quiet.replacer_first','guard.cache_hit','ref.missing']:
            rank(t,c,'ref.head')
    for c in ('tag_guard.quiet.before','tag_guard.quiet.after'):
        rank('t09',c,'ref.head')

def run():
    with ExitStack() as stack:
        for target in ('socket.socket.connect','socket.socket.connect_ex','socket.getaddrinfo','subprocess.Popen','os.system'):
            stack.enter_context(patch(target,side_effect=AssertionError('offline read-only audit')))
        check_layout()
        suite()
    assert len(saved)==len(results)
    assert len({r['trace_sha'] for r in results})==len(results)
    return {'metric':VERSION,'fixture':fixture['sha256'],'pages':{t:len(p) for t,p in batches.items()},
            'cases':results, 'rankings':ranks}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--emit-fixtures',type=Path,help='Optional output for ATIF inputs, receipts and normalized evidence')
    opt=parser.parse_args()
    summary=run()
    if opt.emit_fixtures:
        import gzip
        p=opt.emit_fixtures
        with p.open('xb') as f:
            with gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0) as z:
                for (t,name),(trace,expected,case,verdict) in saved.items():
                    z.write((pack(dict(task=t,case=name,trajectory=trace,submission=expected,receipt=sha256(pack(expected).encode()).hexdigest(),path=verdict))+'\n').encode())
    print(json.dumps(summary,ensure_ascii=False,indent=2))
