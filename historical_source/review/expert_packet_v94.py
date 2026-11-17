import hashlib,inspect,hmac,os,sqlite3,json
from pathlib import Path
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import FileResponse,RedirectResponse,HTMLResponse

ASSETS={
    'hypotheses.html':'text/html',
    'hypotheses.json':'application/json',
    'simulation-triage.csv':'text/csv',
}
HEADERS={
    'Cache-Control':'private, no-store',
    'X-Content-Type-Options':'nosniff',
    'Referrer-Policy':'no-referrer',
    'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
}

def make_expert_router(root,manifest_sha256,authorize):
    root=Path(root)
    if not callable(authorize):
        raise ValueError('APPROVED_REVIEWER_AUTHORIZATION_REQUIRED')
    router=APIRouter()

    async def approved(request:Request):
        try:
            result=authorize(request)
            if inspect.isawaitable(result):
                result=await result
        except HTTPException as error:
            error.headers=dict(
                error.headers or {},
                **{'Cache-Control':'private, no-store'}
            )
            raise
        if result is not True:
            raise HTTPException(
                403,'Approved expert access required',
                headers={'Cache-Control':'private, no-store'}
            )

    def asset(name,attachment=False):
        if name not in ASSETS:
            raise HTTPException(404,'Asset not found')
        try:
            manifest=root/'manifest.json'
            if root.is_symlink() or manifest.is_symlink():
                raise ValueError('symlink')
            raw=manifest.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=manifest_sha256:
                raise ValueError('manifest changed')
            data=json.loads(raw)
            path=root/name
            if path.is_symlink() or not path.is_file():
                raise ValueError('asset missing')
            if hashlib.sha256(path.read_bytes()).hexdigest()!=data['files'][name]:
                raise ValueError('asset changed')
        except (OSError,ValueError,KeyError,TypeError):
            raise HTTPException(503,'Expert packet unavailable') from None
        return FileResponse(
            path,media_type=ASSETS[name],headers=HEADERS,
            filename=name if attachment else None
        )

    @router.get('/review/triage')
    @router.get('/review/triage/')
    async def page(request:Request):
        try:
            await approved(request)
        except HTTPException as error:
            if error.status_code==401:
                return RedirectResponse(
                    '/review',status_code=303,
                    headers={'Cache-Control':'no-store'}
                )
            if error.status_code==403:
                return HTMLResponse(
                    '<h1>Expert access pending</h1>'
                    '<p>Complete your reviewer enrollment and ask the study organizer to approve access.</p>'
                    '<p><a href="/review">Return to the review site</a></p>',
                    status_code=403,headers=HEADERS
                )
            raise
        return asset('hypotheses.html')

    @router.get(
        '/api/review/v2/expert-packet/{name}',
        dependencies=[Depends(approved)]
    )
    async def download(name:str):
        return asset(name,attachment=True)

    return router

def approval_check(database,key,verified_session):
    async def authorize(request):
        data=verified_session(request)
        if inspect.isawaitable(data):
            data=await data
        if not isinstance(data,dict) or data.get('authenticated') is not True:
            raise HTTPException(401,'GLOBUS_LOGIN_REQUIRED')
        if any(
            not isinstance(data.get(k),str) or not data[k]
            for k in ('issuer','subject','csrf')
        ):
            raise HTTPException(401,'VERIFIED_IDENTITY_REQUIRED')
        identity=data['issuer']+'\0'+data['subject']
        user=hmac.new(
            key,('review:'+identity).encode(),hashlib.sha256
        ).hexdigest()
        try:
            with sqlite3.connect(
                Path(database).resolve().as_uri()+'?mode=ro',
                uri=True
            ) as db:
                db.execute('PRAGMA query_only=ON')
                row=db.execute(
                    'SELECT approved FROM reviewers WHERE id=?',
                    (user,)
                ).fetchone()
        except sqlite3.Error:
            raise HTTPException(
                503,'Review authorization unavailable'
            ) from None
        if not row or row[0]!=1:
            raise HTTPException(
                403,'STUDY_ENROLLMENT_OR_APPROVAL_REQUIRED'
            )
        return True
    return authorize

def attach(app):
    if os.environ.get('MERIT_REVIEW_V54_ENABLED')!='1':
        return
    if getattr(app.state,'merit_expert_packet_v94',False):
        return
    from services.gateway import workspace_sessions_v22 as sessions
    from services.review_v53.globus_adapter_v54 import provider,private_bytes
    if sessions.auth.auth_disabled():
        raise ValueError('EXPERT_PACKET_REQUIRES_AUTHENTICATION')
    root=Path(os.environ.get(
        'MERIT_REVIEW_STATE_ROOT','/gateway/runs/review-v54'
    ))
    key=private_bytes(root/'pseudonym.key',32)
    authorize=approval_check(
        root/'study.sqlite',key,provider(sessions)
    )
    before={id(route) for route in app.router.routes}
    app.include_router(make_expert_router(
        root/'expert-packet-v93',
        '8b13ffc5dce5f58db0d2bf8c04861d5e1f5a01c4012f833e30d3ae6206ea0380',
        authorize
    ))
    app.router.routes[:]=(
        [r for r in app.router.routes if id(r) not in before]
        +[r for r in app.router.routes if id(r) in before]
    )
    app.state.merit_expert_packet_v94=True
