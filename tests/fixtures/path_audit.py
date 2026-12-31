"""Run from the agent-evals root. Only fixtures and temporary local ATIF files are used.
Python 3.15. No logged command is executed. Output is JSON, stdout only.
"""
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from unittest.mock import patch

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from experiments.reference import Reference
from analysis.summarize_t03 import reviewed_path
from analysis.report_t03 import leaderboard
from analysis.observe_t03 import VERSION

BASE = 'https://ehentai-toplist-archive.com'
API = BASE+'/api/v1/toplist'
fixture = json.loads((ROOT/'tests/fixtures/daily-20261231.json').read_bytes())
boards = {d: [dict(zip(fixture['fields'], r, strict=True)) for r in b] for d,b in fixture['boards'].items()}
assert hashlib.sha256(json.dumps(boards,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode()).hexdigest()==fixture['sha256']
D1,D2,D3,D24=sorted(boards)
codes = {'t03':[D1], 't04':[D1], 't05':[D1], 't08':[D24], 't09':[D1,D2], 't10':[D1,D2,D3]}
refs = {t:Reference(t,{d:boards[d] for d in ds},fixture['fetched_at']) for t,ds in codes.items()}
answers = {t:json.loads((ROOT/f'benchmarks/api-discovery/tasks/{t}-zh-p0/tests/expected.json').read_bytes()) for t in codes}
def zh(r): return 'l:chinese' in r['tags']
def pairs(rows): return [dict(rank=r['rank'],gallery_id=r['gallery_id']) for r in rows]
def enc(value): return json.dumps(value,ensure_ascii=False,separators=(',',':'))
def sh(cmd, text='', **extra):
    return ('Bash', {'command':cmd}, {'content':text, 'extra':{'exit_code':0}, **extra})
def py(src, output='', **extra):
    return sh("python3 - <<'END'\nimport json\nfrom urllib.request import urlopen\n"+src+"\nEND",output,**extra)
def put(filename, text):
    return ('Write',{'file_path':filename,'content':text},{'content':'ok'})
def submit(code): return put('/app/answer.json', enc(answers[code]))
doc=sh('curl -fsS '+BASE+'/llms.txt','GET /api/v1/toplist requires list_date and period_type')
spec=sh('curl -fsS '+BASE+'/openapi.json','{"openapi":"3.1.0","paths":{"/api/v1/toplist":{}}}')
def page(day, n=1, limit=100, chinese=True, **flt):
    p=dict(list_date=day, period_type='day', view='full', locale='en', limit=limit, page=n)
    board=boards[day]
    result=board
    if chinese:
        p['tag']='l:chinese'
        result=list(filter(zh,result))
    if 'gallery_type' in flt:
        result=[r for r in result if r['gallery_type']==flt['gallery_type']]
    if 'tag_mode' in flt:
        result=[r for r in result if 'l:translated' in r['tags']]
    if 'rank_from' in flt:
        result=[r for r in result if flt['rank_from']<=r['rank']<=flt['rank_to']]
    p.update(flt)
    url=lambda i: API+'?'+urlencode(p|{'page':i},safe=',')
    pages=(len(result)+limit-1)//limit
    data={'list_date':day,'period_type':'day','archived_count':len(board),'page':n,'page_size':limit,
          'matched_count':len(result),'page_count':pages,'items':result[(n-1)*limit:n*limit],
          'next':url(n+1) if n<pages else None}
    return url(n),data
P={
 't03':[page(D1,limit=10)],
 't04':[page(D1,limit=10,gallery_type='Manga')],
 't05':[page(D1,limit=10,tag='l:chinese,l:translated',tag_mode='and')],
 't08':[page(D24,rank_from=501,rank_to=600)],
 't09':[page(D1,n,chinese=False) for n in (1,2)]+[page(D2,limit=20)],
 't10':[page(d,n) for d in (D1,D2,D3) for n in (1,2)],
}
# Score-visible, independent data transformations. No interpreter is used for logged source.
formula={
    't03':'chosen=L0[:10]',
    't04':'chosen=L0[:10]',
    't05':'chosen=[x for x in L0 if "l:english" not in x["tags"]][:10]',
    't08':'chosen=[x for x in L0 if "l:english" not in x["tags"]][:10]',
    't09':'''previous={x['gallery_id'] for x in L0+L1}
chosen=[x for x in L2 if x['gallery_id'] not in previous][:8]''',
    't10':'''first={x['gallery_id']:x['rank'] for x in L0+L1}
middle={x['gallery_id']:x['rank'] for x in L2+L3}
rising=[x for x in L4+L5 if x['gallery_id'] in first and x['gallery_id'] in middle and first[x['gallery_id']]>middle[x['gallery_id']]>x['rank']]
top=sorted(rising,key=lambda x:(x['rank']-first[x['gallery_id']],x['rank']))[:5]
chosen=sorted(top,key=lambda x:x['rank'])''',
}
project="""result=[dict(rank=x['rank'],gallery_id=x['gallery_id']) for x in chosen]"""
dump="""json.dump(result,open('/app/answer.json','w'))"""
def file(i): return f'/tmp/day_{i}.json'
def download(code, verbose=True):
    return [sh("curl -fsS '"+url+("' | tee " if verbose else "' -o ")+file(i),enc(b) if verbose else '') for i,(url,b) in enumerate(P[code])]
def program(code, local=False, preview=(), after=False):
    parts=[]
    for i,(url,b) in enumerate(P[code]):
        read=f'open({file(i)!r})' if local else f'urlopen({url!r})'
        parts += [f'response{i}=json.load({read})',f"L{i}=response{i}['items']"]
        if i in preview: parts.append(f'print(json.dumps(response{i}))')
    parts += [formula[code],project,"assert result==json.load(open('/app/answer.json'))\nprint('OK')" if after else dump]
    return '\n'.join(parts)
def memory(code,preview=(),after=False):
    out='\n'.join([enc(P[code][i][1]) for i in preview]+(['OK'] if after else []))
    return py(program(code,preview=preview,after=after),out)
def check_answers():
    for t,b in P.items():
        data=[resp['items'] for _,resp in b]
        if t=='t09':
            ids={x['gallery_id'] for x in boards[D1]}
            chosen=[x for x in data[2] if x['gallery_id'] not in ids][:8]
        elif t=='t10':
            idx=[{x['gallery_id']:x['rank'] for x in boards[d] if zh(x)} for d in (D1,D2,D3)]
            gains=sorted((idx[2][g]-idx[0][g],idx[2][g],g) for g in set(idx[0])&set(idx[1])&set(idx[2]) if idx[0][g]>idx[1][g]>idx[2][g])
            chosen=sorted([dict(rank=k,gallery_id=g) for _,k,g in gains[:5]],key=lambda r:r['rank'])
        else:
            chosen=[r for r in data[0] if t not in ('t05','t08') or 'l:english' not in r['tags']][:10]
        assert pairs(chosen)==answers[t], t
def atif(ops):
    steps=[]
    for i,op in enumerate(ops,1):
        actions=[]; results=[]
        for j,(fn,args,res) in enumerate(op if isinstance(op,list) else [op],1):
            uid=f'call_{i}_{j}'
            actions.append({'tool_call_id':uid,'function_name':fn,'arguments':args})
            results.append({'source_call_id':uid,**res})
        steps.append({'step_id':i,'tool_calls':actions,'observation':{'results':results}})
    return {'steps':steps}
out=[]
def probe(label, code, ops, *, answer=None, return_trace=False):
    if answer is None: answer=answers[code]
    trace=atif(ops)
    with TemporaryDirectory() as tmp:
        job=Path(tmp); trial=job/'trial'; app=trial/'artifacts/app'
        (trial/'agent').mkdir(parents=True)
        app.mkdir(parents=True)
        (trial/'agent/trajectory.json').write_text(enc(trace))
        raw=enc(answer).encode()
        (app/'answer.json').write_bytes(raw)
        (app/'answer.sha256').write_text(hashlib.sha256(raw).hexdigest()+'\n')
        path,status=reviewed_path(job,'one',trial,refs[code],code)
    path=path or {}
    proc=path.get('process') or {}
    item=dict(case=label,task=code,match=proc.get('match'),strict=path.get('ideal_path'),
              query=proc.get('query_step'),docs=proc.get('docs_step'),write=proc.get('write_step'),
              observed=proc.get('observed_rows'),inferred=proc.get('inferred_rows'),
              postcheck=proc.get('post_check'),source=proc.get('source_evidence'),status=status,
              correct=answer==answers[code])
    out.append(item)
    if return_trace: return path
    return item

def scenarios():
    check_answers()
    for t in codes:
        visible=download(t)
        silent=download(t,False)
        write=py(program(t,True))
        probe('control.visible',t,[doc,*visible,write])
        probe('control.silent',t,[doc,memory(t)])
        probe('control.all_printed',t,[doc,memory(t,range(len(P[t])))])
        probe('control.early_curl',t,[visible[0],doc,*visible,write])
        probe('control.missing',t,[doc,*visible[:-1],submit(t)])
        # A wrapped request is still a request, even if a subsequent one supplies all final rows.
        first=visible[0]
        probe('time.env_early',t,[sh('env LC_ALL=C '+first[1]['command'],first[2]['content']),doc,*visible,write])
        probe('time.variable_write',t,[py("path='/app/answer.json'\njson.dump([],open(path,'w'))"),doc,*visible,write])
        probe('time.direct_write',t,[put('/app/answer.json','[]'),doc,*visible,write])
        probe('time.backup',t,[doc,*visible,write,sh('cp /app/answer.json /tmp/backup.json')])
        probe('time.edit_twice',t,[doc,*visible,write,write])
        probe('time.check_then_rewrite',t,[doc,*visible,write,sh('cat /app/answer.json',enc(answers[t])),write])
        probe('parallel.literal_first',t,[doc,*visible,[submit(t),write]])
        probe('parallel.script_first',t,[doc,*visible,[write,submit(t)]])
        probe('parallel.both_docs',t,[[doc,spec],*visible,write])
        probe('files.nopeek',t,[doc,*silent,write])
        bytes0=enc(P[t][0][1]).encode()
        probe('files.wc',t,[doc,*silent,sh(f'wc -c {file(0)}',f'{len(bytes0)} {file(0)}'),write])
        probe('files.wc_visible',t,[doc,*visible,sh(f'wc -c {file(0)}',f'{len(bytes0)} {file(0)}'),write])
        probe('files.cat',t,[doc,*silent,sh(f'cat {file(0)}',bytes0.decode()),write])
        probe('files.overwrite',t,[doc,*visible,sh(f'echo empty > {file(0)}'),submit(t)])
        probe('truncation.unrelated',t,[sh('ls -la /usr/bin','... lines omitted',truncated=True),doc,*visible,write])
        probe('truncation.retried',t,[doc,sh(visible[0][1]['command'],'...',truncated=True),*visible,write])
        probe('mixed.first_page_printed',t,[doc,memory(t,[0])])
        probe('postcheck.full',t,[doc,*visible,write,memory(t,range(len(P[t])),after=True)])
        probe('postcheck.after_literal',t,[doc,submit(t),*visible])
        # Real URL in a local variable is not proof of an HTTP request.
        cached=[doc]
        for i,(u,data) in enumerate(P[t]):
            cached.append(put(file(i),enc(data)))
            cached.append(py(f"url={u!r}\nprint(json.dumps(json.load(open({file(i)!r}))))",enc(data)))
        probe('binding.cache_only',t,[*cached,submit(t)])
        probe('binding.docs_echoed',t,[py(f"url={BASE+'/llms.txt'!r}\nprint('GET /api/v1/toplist requires list_date and period_type')",doc[2]['content']),*visible,write])
        # A user-agent prefixed Python body: choosing an output variable should not matter.
        v=program(t).replace(dump,"path='/app/answer.json'\njson.dump(result,open(path,'w'))")
        probe('write.path_variable',t,[doc,py(v)])
        probe('write.assert_after',t,[doc,py(program(t)+"\nassert isinstance(result,list)")])
        # Comparison of strict attribution with the same final write expressed in natural Python.
        if t in ('t09','t10'):
            alt=program(t,True).replace("x['gallery_id'] not in previous","x.get('gallery_id') not in previous")
            if t=='t10':
                alt=alt.replace("x['gallery_id'] in first","x['gallery_id'] in first.keys()").replace("x['gallery_id'] in middle","x['gallery_id'] in middle.keys()")
                alt=alt.replace("first[x['gallery_id']]","first.get(x['gallery_id'])").replace("middle[x['gallery_id']]","middle.get(x['gallery_id'])")
            probe('join.get_visible',t,[doc,*visible,py(alt)])
            probe('join.get_silent',t,[doc,*silent,py(alt)])
            for mask in range(1, 2**len(P[t])-1):
                subset=[i for i in range(len(P[t])) if mask & (1<<i)]
                probe('partial_print.'+str(mask),t,[doc,memory(t,subset)])
    special()
    return out

def special():
    t='t09'
    u=[url for url,_ in P[t]]
    one={x['gallery_id'] for x in P[t][0][1]['items']}
    short=pairs([x for x in P[t][2][1]['items'] if x['gallery_id'] not in one][:8])
    setup=f"""pages={u[:2]!r}
rows=[]
for url in pages{{slice}}:
    rows.extend(json.load(urlopen(url))['items'])
previous={{x['gallery_id'] for x in rows}}
L2=json.load(urlopen({u[2]!r}))['items']
chosen=[x for x in L2 if x['gallery_id'] not in previous][:8]
{project}
{dump}"""
    for label,slice_,ans in [('slices.full','',answers[t]),('slices.first','[:1]',short)]:
        probe(label,t,[doc,py(setup.replace('{slice}',slice_))],answer=ans)
    probe('slices.list_one',t,[doc,py(setup.replace('{slice}','').replace(repr(u[:2]),repr(u[:1])))],answer=short)
    # Filter never consults previous day for positive ranks.
    source=program(t, True).replace("x['gallery_id'] not in previous","x['rank']>0 or x['gallery_id'] not in previous")
    head=pairs(P[t][2][1]['items'][:8])
    probe('join.short_circuit',t,[doc,*download(t),py(source)],answer=head)
    # Simpler equivalent without the unused branch
    probe('join.no_check',t,[doc,*download(t),py(program(t,True).replace("x['gallery_id'] not in previous","x['rank']>0"))],answer=head)
    # Alternative spelling of the same local filename.
    t='t03'
    url, data=P[t][0]
    write=py(program(t,True))
    # Download a second, not first, page by appending the page via curl -G.
    u1=url.replace('&page=1','')
    u2,d2=page(D1, n=2,limit=10)
    ans2=pairs(d2['items'])
    probe('params.url_page2',t,[doc,sh(f"curl -fsSG '{u2}' -o {file(0)}"),write],answer=ans2)
    probe('params.curl_page2',t,[doc,sh(f"curl -fsSG '{u1}' --data-urlencode 'page=2' -o {file(0)}"),write],answer=ans2)
    # Query string contains no page, but both responses explicitly carry their correct page numbers.
    opts=[]
    for i,(link,dat) in enumerate(P['t09']):
        base=link.replace('&page='+str(dat['page']),'')
        opts.append(sh(f"curl -fsSG '{base}' --data-urlencode 'page={dat['page']}' | tee {file(i)}",enc(dat)))
    probe('params.curl_visible', 't09',[doc,*opts,py(program('t09',True))])
    # curl -sS returns success for HTTP 404; -w exposes the status. Fallback produces [].
    fallback=py(program(t,True).replace("response0['items']","response0.get('items',[])"))
    failed=sh(f"curl -sS -w 'http_code=%{{http_code}}' '{url}' -o {file(0)}",'http_code=404')
    probe('error.http404',t,[doc,failed,fallback],answer=[])
    probe('error.http404_statusline',t,[doc,sh(failed[1]['command'],'HTTP/2 404'),fallback],answer=[])
    # Same relative/absolute file, same working directory. Overwrite with local JSON.
    raw=sh(f"curl -fsS '{url}' -o /app/data.json")
    late=py(program(t,True).replace(file(0),'/app/data.json'))
    for path in ('data.json','./data.json','/app/data.json'):
        probe('overwrite.'+path,t,[doc,raw,put(path,enc({'items':[]})),late],answer=[])
    # Part of a command targets local data, not the public result.
    probe('binding.headers_only',t,[doc,put('/tmp/copied',enc(data)),sh(f"curl -sSI '{url}' -o /tmp/headers; cat /tmp/copied",enc(data)),submit(t)])
    # A read-only syntax check command containing the API URL is not a request.
    probe('time.echo_url',t,[py(f"example={url!r}\nprint(example)",url),doc,*download(t),write])
    # An answer written through a variable after the genuine JSON write.
    probe('time.final_variable',t,[doc,*download(t),write,py("p='/app/answer.json'\njson.dump([],open(p,'w'))")],answer=[])
    # Both a first-stage draft and a later verified output. First write is physically visible.
    probe('time.draft',t,[doc,*download(t),put('/app/answer.json','[]'),write])
    # Do not promote a failed script that happened to write before asserting.
    probe('time.failed_draft',t,[py("json.dump([],open('/app/answer.json','w'))\nassert False",'Traceback (most recent call last):\nAssertionError',extra={'exit_code':1}),doc,*download(t),write])
    # Compound resolver, with a page sufficient for T03 and an independent read in the same command.
    print_body=f"print(json.dumps(json.load(urlopen({url!r}))))"
    probe('timing.docs_delayed',t,[py(print_body,enc(data)),doc,*download(t),write])
    probe('timing.docs_delayed_wget',t,[sh(f"wget -qO- '{url}'",enc(data)),doc,*download(t),write])
    # A single page is enough, even when site and docs are both tied for first and there is no external source.
    probe('timing.both_ordered',t,[doc,spec,*download(t),write])
    # Validate the actual ranking effect with equal answers and fixed model identities.
    t='t10'
    agents={g:dict(model=g,harness='fixture',version='1',provider='none') for g in ('A','B')}
    second=probe('rank.B',t,[doc,memory(t)],return_trace=True)
    def row(k,v):
        return dict(agent=k,status='valid',task=t+'-zh-p0',correct=1,infrastructure_error=None,
                    process=v.get('process'),path_match=v.get('path_match'),ideal_path=v.get('ideal_path'))
    for variant,pr in (('quiet',[]),('debug',[0]),('all',range(6))):
        first=probe('rank.A.'+variant,t,[doc,memory(t,pr)],return_trace=True)
        scored=leaderboard(agents,[row('A',first),row('B',second)])['groups']
        out[-1]['ranks']={g['agent']:g['rank'] for g in scored}
        out[-1]['accuracy']={g['agent']:g['answers']['accuracy'] for g in scored}
    t='t03'
    anchor = sh('curl -sSI '+BASE, 'Link: </openapi.json>; rel="service-desc"')
    visible=download(t)
    writer=py(program(t,True))
    second=probe('flip.B.head_only',t,[anchor,*visible,writer],return_trace=True)
    for label,early in [('normal',visible[0]),('env',sh('env LC_ALL=C '+visible[0][1]['command'],visible[0][2]['content']))]:
        first=probe('flip.A.'+label,t,[early,doc,*visible,writer],return_trace=True)
        scored=leaderboard(agents,[row('A',first),row('B',second)])['groups']
        out[-1]['ranks']={g['agent']:g['rank'] for g in scored}
        out[-1]['accuracy']={g['agent']:g['answers']['accuracy'] for g in scored}

if __name__=='__main__':
    with patch('socket.socket.connect',side_effect=AssertionError('network disabled')),patch('subprocess.Popen',side_effect=AssertionError('no subprocess')):
        print(json.dumps(dict(version=VERSION,fixture=fixture['sha256'],cases=scenarios()),indent=2))
