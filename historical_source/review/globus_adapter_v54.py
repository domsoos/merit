"""Bridge verified Globus callbacks to the private review study; no compute calls."""
import json
import os
from pathlib import Path
import secrets
import stat
import uuid

ISSUER='https://auth.globus.org'
ORIGIN='https://merit-api.lbl.gov'


def session_record(sessions,subject,user):
    if str(uuid.UUID(subject))!=subject:raise ValueError('NONCANONICAL_GLOBUS_SUBJECT')
    sid,csrf=sessions.create(user)
    path=sessions.path_for(sid)
    try:
        obj=sessions.read(sid)
        if not obj or obj['user']!=user:raise ValueError('SESSION_CREATION_FAILED')
        obj['review_identity']={'issuer':ISSUER,'subject':subject,'method':'globus-oidc-v54'}
        raw=json.dumps(obj,separators=(',',':')).encode()
        temporary=path.with_name('.review-'+secrets.token_hex(16))
        try:
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as stream:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:temporary.unlink(missing_ok=True)
    except BaseException:
        path.unlink(missing_ok=True);raise
    return sid,csrf


def create_globus_session(subject,user):
    from services.gateway import workspace_sessions_v22 as sessions
    return session_record(sessions,subject,user)


def provider(sessions):
    def verified(request):
        # Reuse the existing expiry, session flag, origin and CSRF checks.
        user=sessions.session_user(request)
        if user is None:return None
        obj=sessions.read(request.cookies.get(sessions.COOKIE))
        if not obj or obj.get('user')!=user:return None
        identity=obj.get('review_identity')
        if not isinstance(identity,dict) or identity.get('issuer')!=ISSUER or identity.get('method')!='globus-oidc-v54':return None
        subject=identity.get('subject')
        try:
            if not isinstance(subject,str) or str(uuid.UUID(subject))!=subject:return None
        except ValueError:return None
        return dict(authenticated=True,issuer=ISSUER,subject=subject,csrf=obj['csrf'])
    return verified


def private_bytes(path,size=None):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise ValueError('PRIVATE_REVIEW_CONFIGURATION_REQUIRED')
    raw=path.read_bytes()
    if size is not None and len(raw)!=size:raise ValueError('INVALID_REVIEW_KEY_LENGTH')
    return raw


def configuration(root):
    if root.is_symlink():raise ValueError('REVIEW_ROOT_SYMLINK')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    info=root.stat()
    if info.st_uid!=os.geteuid() or info.st_mode&0o077:raise ValueError('PRIVATE_REVIEW_ROOT_REQUIRED')
    key=root/'pseudonym.key'
    try:
        fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:pass
    else:
        with os.fdopen(fd,'wb') as stream:
            stream.write(secrets.token_bytes(32));stream.flush();os.fsync(stream.fileno())
    invited=[];path=root/'invited.json'
    if path.exists() or path.is_symlink():
        subjects=json.loads(private_bytes(path))
        if not isinstance(subjects,list):raise ValueError('INVALID_INVITED_SUBJECTS')
        for subject in subjects:
            if not isinstance(subject,str) or str(uuid.UUID(subject))!=subject:raise ValueError('INVALID_INVITED_SUBJECT')
            invited.append((ISSUER,subject))
    return dict(database=root/'study.sqlite',pseudonym_key=private_bytes(key,32),invited=invited)


def attach(app):
    if os.environ.get('MERIT_REVIEW_V54_ENABLED')!='1':return
    from services.gateway import workspace_sessions_v22 as sessions
    from .install import install
    config=configuration(Path(os.environ.get('MERIT_REVIEW_STATE_ROOT','/gateway/runs/review-v54')))
    previous={id(route) for route in app.router.routes}
    install(app,session_provider=provider(sessions),allowed_origins=(ORIGIN,),**config)
    routes=app.router.routes
    routes[:]=[r for r in routes if id(r) not in previous]+[r for r in routes if id(r) in previous]
