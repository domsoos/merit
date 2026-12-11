import asyncio
import hmac
import json
import os
from pathlib import Path
import re
from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from . import live_store_v113 as store


async def csrf(request,user):
    origin=os.environ.get('MERIT_PUBLIC_ORIGIN','https://merit-api.lbl.gov').rstrip('/')
    token=request.headers.get('x-merit-csrf','')
    if request.headers.get('origin')!=origin or not token or not request.headers.get('cookie'):
        raise HTTPException(403,'Same-origin signed-in session required')
    scope=dict(request.scope)
    for key in ('endpoint','route','path_params'):scope.pop(key,None)
    path='/api/workspace/v1/auth/session'
    scope.update(method='GET',path=path,raw_path=path.encode(),query_string=b'',state={})
    scope['headers']=[(k,v) for k,v in scope['headers'] if k.lower() not in (b'content-length',b'content-type')]
    sent=False;complete=asyncio.Event();status=0;chunks=[]
    async def receive():
        nonlocal sent
        if not sent:sent=True;return {'type':'http.request','body':b'','more_body':False}
        await complete.wait();return {'type':'http.disconnect'}
    async def send(message):
        nonlocal status
        if message['type']=='http.response.start':status=message['status']
        elif message['type']=='http.response.body':
            chunks.append(message.get('body',b''))
            if sum(map(len,chunks))>8192:raise ValueError('Session response too large')
            if not message.get('more_body'):complete.set()
    try:
        await asyncio.wait_for(request.app(scope,receive,send),timeout=4)
        session=json.loads(b''.join(chunks))
        ok=(status==200 and session.get('authenticated') is True and session.get('user')==user
            and isinstance(session.get('csrf'),str) and hmac.compare_digest(session['csrf'],token))
    except Exception:ok=False
    if not ok:raise HTTPException(403,'Invalid session or CSRF token')


async def body(request,user):
    await csrf(request,user)
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>40000:raise HTTPException(413,'Request too large')
    try:value=json.loads(raw)
    except (ValueError,UnicodeError):raise HTTPException(422,'Invalid JSON') from None
    if not isinstance(value,dict) or not isinstance(value.get('request_id'),str) or not re.fullmatch('[A-Za-z0-9_-]{8,80}',value['request_id']):
        raise HTTPException(422,'A stable request ID is required')
    return value


def attach(router,*,principal,locked,read):
    root=Path(os.environ.get('MERIT_LIVE_ROOT') or Path(os.environ.get('MERIT_RUN_ROOT','/gateway/runs'))/'live-v113')
    assets=Path(__file__).parent
    def owner(rid,user):
        with locked():return read(rid,user)
    def response(value):return JSONResponse(value,headers={'Cache-Control':'no-store'})
    def operation(fn):
        try:return response(fn())
        except (OSError,ValueError,KeyError):raise HTTPException(409,'Research session unavailable; your existing records are retained') from None

    @router.get('/live-v113/ui',response_class=HTMLResponse)
    def page(user:str=Depends(principal)):
        return HTMLResponse((assets/'ui.html').read_text(),headers={'Cache-Control':'no-store'})

    @router.get('/live-v113/ui.js')
    def javascript(user:str=Depends(principal)):
        return Response((assets/'ui.js').read_text(),media_type='application/javascript',headers={'Cache-Control':'no-store'})

    @router.get('/live-v113/style.css')
    def stylesheet(user:str=Depends(principal)):
        return Response((assets/'style.css').read_text(),media_type='text/css')

    @router.get('/live-v113/runs')
    def sessions(user:str=Depends(principal)):
        results=[]
        if root.is_dir():
            for folder in root.iterdir():
                if not re.fullmatch('[0-9a-f]{32}',folder.name) or folder.is_symlink():continue
                try:
                    manifest=store.read(folder/'manifest.json')
                    if manifest['owner_id']!=user:continue
                    record=owner(folder.name,user)
                    results.append(dict(id=folder.name,question=record['request']['question'],created=manifest['created']))
                except (OSError,ValueError,KeyError):continue
        return response({'runs':sorted(results,key=lambda r:r['created'],reverse=True)[:25]})

    @router.post('/runs/{rid}/live-v113')
    async def start(rid:str,request:Request,user:str=Depends(principal)):
        payload=await body(request,user)
        if set(payload)!={'request_id'}:raise HTTPException(422,'Unexpected request fields')
        record=owner(rid,user)
        def create():
            config=store.read(root/'runtime-config.json')
            store.start(root,record,user,payload['request_id'],config['model'])
            return store.status(root,rid,user)
        return operation(create)

    @router.get('/runs/{rid}/live-v113')
    def status(rid:str,user:str=Depends(principal)):
        owner(rid,user)
        return operation(lambda:store.status(root,rid,user))

    @router.post('/runs/{rid}/live-v113/turns')
    async def turn(rid:str,request:Request,user:str=Depends(principal)):
        payload=await body(request,user);owner(rid,user)
        if set(payload)!={'request_id','content'} or not isinstance(payload.get('content'),str) or not 1<=len(payload['content'].strip())<=8000:
            raise HTTPException(422,'A message of 1–8,000 characters is required')
        def enqueue():
            exchange=store.Exchange(store.directory(root,rid)/'exchange')
            science=exchange.read('science')
            if (science.get('all_four_native_outputs') is not True or science.get('community_executed') is not True) and science.get('pause_accepts_turn') is not True:
                raise ValueError('Wait for the co-scientist results before starting the conversation')
            exchange.enqueue(user,payload['request_id'],payload['content'].strip())
            current=store.status(root,rid,user)
            if not current['worker_online']:exchange.update_status(state='QUEUED',heartbeat_at=0)
            return store.status(root,rid,user)
        return operation(enqueue)

    @router.post('/runs/{rid}/live-v113/feedback')
    async def feedback(rid:str,request:Request,user:str=Depends(principal)):
        payload=await body(request,user);owner(rid,user)
        if (set(payload)!={'request_id','comment','helpful','consent'} or payload.get('consent') is not True
            or not isinstance(payload.get('comment'),str) or len(payload['comment'])>4000
            or payload.get('helpful') not in ('yes','no','unsure')):
            raise HTTPException(422,'Please complete the feedback fields and consent checkbox')
        return operation(lambda:{'receipt':store.feedback(root,rid,user,payload['request_id'],payload['comment'],payload['helpful'])})
