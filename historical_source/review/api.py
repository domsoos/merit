"""Globus-session adapter API. A verified session provider is mandatory."""
import hashlib
import hmac
import inspect
from pathlib import Path
import sqlite3
import time
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field
from .queueing import Reviews
from .storage import VERSION

class Body(BaseModel):model_config=ConfigDict(extra='forbid')
class Enroll(Body):
    consent_version:str
    expertise:list[str]=Field(min_length=1,max_length=5)
class Claim(Body):
    request_id:str=Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    problem_id:str|None=None
class Draft(Body):
    ratings:dict
    cannot_assess:dict
    comment:str=Field(max_length=1500)
class Final(Draft):
    artifact_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    rubric_version:str


def make_api(*,database,session_provider,pseudonym_key,invited=(),
             allowed_origins=('https://merit-api.lbl.gov',),clock=time.time):
    if not callable(session_provider) or not isinstance(pseudonym_key,bytes) or len(pseudonym_key)<32:
        raise ValueError('VERIFIED_SESSION_PROVIDER_AND_PRIVATE_KEY_REQUIRED')
    # provider(request) must validate the existing server session and return
    # authenticated, issuer, subject, csrf. Do not use browser-supplied identities.
    invited=frozenset(invited);router=APIRouter(prefix='/api/review/v2')
    def result(data):return JSONResponse(data,headers={'Cache-Control':'no-store'})
    def fail(code,text):raise HTTPException(code,text,headers={'Cache-Control':'no-store'})
    async def principal(request:Request):
        data=session_provider(request)
        if inspect.isawaitable(data):data=await data
        if not isinstance(data,dict) or data.get('authenticated') is not True:return None
        if any(not isinstance(data.get(k),str) or not data[k] for k in ('issuer','subject','csrf')):
            fail(401,'VERIFIED_IDENTITY_REQUIRED')
        identity=data['issuer']+'\0'+data['subject']
        user=hmac.new(pseudonym_key,('review:'+identity).encode(),hashlib.sha256).hexdigest()
        return dict(user=user,csrf=data['csrf'],invited=(data['issuer'],data['subject']) in invited)
    def require(data):
        if data is None:fail(401,'GLOBUS_LOGIN_REQUIRED')
        return data
    def mutate(request,data):
        require(data)
        origin=request.headers.get('origin')
        if origin and origin not in allowed_origins:fail(403,'ORIGIN_NOT_ALLOWED')
        supplied=request.headers.get('X-MERIT-CSRF','')
        if not supplied or not hmac.compare_digest(supplied.encode(),data['csrf'].encode()):fail(403,'CSRF_REQUIRED')
    def run(data,operation,approved=True):
        require(data);store=Reviews(database)
        try:
            if approved:
                profile=store.reviewer(data['user'])
                if not profile or not profile['approved']:fail(403,'STUDY_ENROLLMENT_OR_APPROVAL_REQUIRED')
            return result(operation(store))
        except PermissionError:fail(404,'REVIEW_NOT_AVAILABLE')
        except ValueError as exc:fail(409 if any(s in str(exc) for s in ('CONFLICT','EXPIRED','FINISHED','LIMIT','CHANGED')) else 422,str(exc))
        except sqlite3.OperationalError:fail(503,'REVIEW_STORAGE_BUSY_RETRY_SAME_REQUEST')
        finally:store.close()
    @router.get('/session')
    def session(data=Depends(principal)):
        if data is None:return result(dict(authenticated=False))
        store=Reviews(database)
        try:
            profile=store.reviewer(data['user'])
            return result(dict(authenticated=True,user=data['user'],csrf=data['csrf'],
                enrolled=profile is not None,approved=bool(profile and profile['approved']),
                consent_version=profile['consent_version'] if profile else None,
                expertise=profile['expertise'] if profile else []))
        finally:store.close()
    @router.post('/enroll')
    def enroll(body:Enroll,request:Request,data=Depends(principal)):
        mutate(request,data)
        def action(store):
            store.enroll(data['user'],body.consent_version,body.expertise,data['invited'],clock())
            return dict(enrolled=True,**store.reviewer(data['user']))
        return run(data,action,approved=False)
    @router.get('/catalog')
    def catalog(data=Depends(principal)):
        return run(data,lambda s:s.catalog(data['user'],clock()))
    @router.post('/claim')
    def claim(body:Claim,request:Request,data=Depends(principal)):
        mutate(request,data)
        return run(data,lambda s:s.claim(data['user'],body.request_id,body.problem_id,clock()))
    @router.get('/claims/{claim_id}')
    def read(claim_id:str,data=Depends(principal)):
        return run(data,lambda s:s.claim_view(data['user'],claim_id,clock()))
    @router.put('/claims/{claim_id}/draft')
    def draft(claim_id:str,body:Draft,request:Request,data=Depends(principal)):
        mutate(request,data)
        return run(data,lambda s:s.change(data['user'],claim_id,'draft',body.model_dump(),clock()))
    @router.post('/claims/{claim_id}/submit')
    def submit(claim_id:str,body:Final,request:Request,data=Depends(principal)):
        mutate(request,data)
        payload=body.model_dump(exclude={'artifact_sha256','rubric_version'})
        return run(data,lambda s:s.change(data['user'],claim_id,'submit',payload,clock(),body.artifact_sha256,body.rubric_version))
    @router.post('/claims/{claim_id}/release')
    def release(claim_id:str,request:Request,data=Depends(principal)):
        mutate(request,data)
        return run(data,lambda s:s.change(data['user'],claim_id,'release',{},clock()))
    return router
