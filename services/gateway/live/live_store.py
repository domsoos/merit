"""Private website research, conversation, and feedback records; no review DB."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def private(path):
    path=Path(path)
    if path.is_symlink():raise ValueError('Unsafe state directory')
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    info=path.stat()
    if info.st_uid!=os.geteuid() or info.st_mode&0o077:raise ValueError('Private owner-only directory required')
    return path


@contextmanager
def lock(path):
    path=private(path)
    fd=os.open(path/'.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:raise ValueError('Unsafe lock')
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:os.close(fd)


def read(path):
    path=Path(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as file:
        info=os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077 or info.st_size>8_000_000:
            raise ValueError('Unsafe state record')
        return json.load(file)


def write(path,value):
    path=Path(path);private(path.parent)
    fd,tmp=tempfile.mkstemp(prefix='.write-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as file:
            file.write(encoded(value));file.flush();os.fsync(file.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def directory(root,rid):
    if not re.fullmatch('[0-9a-f]{32}',rid):raise ValueError('Invalid run ID')
    return Path(root)/rid


def start(root,record,user,request_id,model):
    rid=record['id'];root=private(root);folder=directory(root,rid)
    if record.get('owner_id')!=user:raise ValueError('Run not found')
    req=record.get('request') or {}
    if req.get('profile')!='open_science' or req.get('human_enabled') is not True or not str(req.get('question') or '').strip():
        raise ValueError('A scientific question with human participation is required')
    if req.get('community_level') not in ('C0','C1','C2','C3','C4'):raise ValueError('Invalid community protocol')
    if req.get('execution_mode')!='warm_session':raise ValueError('Select interactive session for this pilot')
    with lock(root):
        if folder.exists():
            old=read(folder/'manifest.json')
            if old['owner_id']!=user:raise ValueError('Run not found')
            if old['request_sha256']!=digest(record):raise ValueError('Started question snapshot has changed')
            return old
        queued=0
        for candidate in root.iterdir():
            if not re.fullmatch('[0-9a-f]{32}',candidate.name) or candidate.is_symlink():continue
            status=read(candidate/'status.json')
            if status.get('state') not in ('STOPPED','EXPIRED','FAILED','IDLE_EXPIRED'):
                queued+=1
                if read(candidate/'manifest.json')['owner_id']==user:raise ValueError('You already have a research session queued or running')
        if queued>=4:raise ValueError('The pilot queue is full; existing work is retained')
        destination=folder
        folder=Path(tempfile.mkdtemp(prefix='.creating-',dir=root))
        manifest=dict(schema='merit-live-v113',run_id=rid,owner_id=user,request_id=request_id,
                      model=model,wall_seconds=7200,idle_seconds=600,request_sha256=digest(record),created=time.time())
        # Match the proven scientific worker's parent/request layout.
        write(folder/'workspace-request.json',record)
        private(folder/'exchange')
        write(folder/'manifest.json',manifest)
        write(folder/'queue.json',{'turns':[]})
        write(folder/'control.json',{'stop_requested':False})
        write(folder/'api-key.json',{'key':secrets.token_hex(32)})
        write(folder/'science.json',{'state':'QUEUED','all_four_native_outputs':False,'community_executed':False})
        write(folder/'status.json',{'state':'QUEUED','created':time.time()})
        os.rename(folder,destination)
        return manifest


class Exchange:
    def __init__(self,path):
        self.path=Path(path)
        self.folder=self.path.parent
        if self.path.name!='exchange' or not self.folder.is_dir() or not self.path.is_dir():
            raise ValueError('Research session has not been started')
        private(self.folder)
        private(self.path)

    def read(self,name):
        if not re.fullmatch('[a-z][a-z0-9-]{0,70}',name):raise ValueError('Invalid record')
        if name.startswith('request-'):
            sequence=int(name.split('-')[1])
            return next(t for t in read(self.folder/'queue.json')['turns'] if t['sequence']==sequence)
        return read(self.folder/(name+'.json'))

    def write(self,name,value):
        if (not re.fullmatch('[a-z][a-z0-9-]{0,70}',name) or name in ('manifest','queue','control','api-key')
            or name.startswith('request-')):raise ValueError('Unsupported worker record')
        with lock(self.folder):write(self.folder/(name+'.json'),value)

    def api_key(self):return getattr(self,'_pool_api_key',None) or self.read('api-key')['key']

    def claim_worker(self,job):
        # Caller holds the pool lock for the entire worker lifetime.
        with lock(self.folder):
            identity=secrets.token_hex(16)
            state=self.read('status');state.update(worker_instance=identity,slurm_job_id=job)
            write(self.folder/'status.json',state)
            queue=self.read('queue')
            for turn in queue['turns']:
                if turn['state']=='INFERENCE_STARTED':
                    turn.setdefault('previous_attempts',[]).append({k:turn.get(k) for k in ('answer','metrics','started','attempts')})
                    turn['state']='PENDING' if turn.get('attempts',0)<2 else 'FAILED'
                    turn['error']='Previous allocation ended; request retained'
            write(self.folder/'queue.json',queue)
            return identity

    def update_status(self,**fields):
        with lock(self.folder):
            value=self.read('status');value.update(fields);write(self.folder/'status.json',value)

    def enqueue(self,owner,request_id,text,*,mode=None):
        if self.read('manifest')['owner_id']!=owner:raise ValueError('Run not found')
        with lock(self.folder):
            queue=self.read('queue')
            for turn in queue['turns']:
                if turn['request_id']==request_id:
                    if turn['text']!=text or (mode is not None and turn.get('mode','discuss')!=mode):raise ValueError('Request ID reused with different text or mode')
                    return turn
            if len(queue['turns'])>=100 or any(t['state'] in ('PENDING','INFERENCE_STARTED') for t in queue['turns']):
                raise ValueError('Wait for the pending reply; all existing messages are retained')
            turn=dict(sequence=len(queue['turns'])+1,request_id=request_id,text=text,state='PENDING',
                      answer='',created=time.time(),attempts=0)
            if mode is not None:turn['mode']=mode
            queue['turns'].append(turn);write(self.folder/'queue.json',queue)
            return turn

    def next_turn(self):
        with lock(self.folder):
            queue=self.read('queue')
            turn=next((t for t in queue['turns'] if t['state']=='PENDING'),None)
            if turn is None:return None
            turn.update(state='INFERENCE_STARTED',started=time.time(),attempts=turn.get('attempts',0)+1)
            write(self.folder/'queue.json',queue)
            return dict(turn)

    def finish_turn(self,turn,**fields):
        with lock(self.folder):
            queue=self.read('queue');stored=queue['turns'][turn['sequence']-1]
            if stored['request_id']!=turn['request_id']:raise ValueError('Turn identity changed')
            if stored['state']=='ANSWERED':return
            stored.update(fields,finished=time.time())
            stored['elapsed_seconds']=stored['finished']-stored.get('started',stored['created'])
            write(self.folder/'queue.json',queue)

    def partial_turn(self,turn,answer,metrics):
        with lock(self.folder):
            queue=self.read('queue');stored=queue['turns'][turn['sequence']-1]
            if stored['request_id']!=turn['request_id'] or stored['state']!='INFERENCE_STARTED':
                raise ValueError('Turn is no longer active')
            stored.update(answer=answer,metrics=metrics)
            write(self.folder/'queue.json',queue)

    def transcript(self,owner):
        if self.read('manifest')['owner_id']!=owner:raise ValueError('Run not found')
        return self.read('queue')['turns']


def status(root,rid,user):
    folder=directory(root,rid)
    if not folder.is_dir():return {'started':False,'turns':[]}
    exchange=Exchange(folder/'exchange');manifest=exchange.read('manifest')
    if manifest['owner_id']!=user:raise ValueError('Run not found')
    science=exchange.read('science');worker=exchange.read('status')
    heartbeat=worker.get('heartbeat_at',0)
    online=0<=time.time()-heartbeat<20 and worker.get('state') not in ('FAILED','EXPIRED','STOPPED','IDLE_EXPIRED')
    keys=('state','papers','hypotheses','pause_accepts_turn',
          'scientific_revision_id',
          'scientific_revision_sequence',
          'current_hypothesis','all_four_native_outputs','community_executed','user_message',
          'progress','paper_count','native_completed','community_level','community_result','community_summary')
    public_science={key:science[key] for key in keys if key in science}
    return dict(started=True,run_id=rid,worker_online=online,state=worker.get('state'),science=public_science,
                turns=exchange.transcript(user),error=worker.get('reason'),model=manifest['model'])


def feedback(root,rid,user,request_id,comment,helpful):
    folder=directory(root,rid);ex=Exchange(folder/'exchange')
    if ex.read('manifest')['owner_id']!=user:raise ValueError('Run not found')
    value=dict(run_id=rid,owner_id=user,comment=comment,helpful=helpful,
               transcript_sha256=digest(ex.transcript(user)),schema='merit-custom-pilot-feedback-v113')
    key=digest([user,rid,request_id]);dest=private(folder/'feedback')/(key+'.json')
    with lock(folder):
        if dest.exists():
            old=read(dest)
            if any(old['payload'][k]!=value[k] for k in ('run_id','owner_id','comment','helpful')):
                raise ValueError('Feedback request ID reused')
            return key
        write(dest,dict(payload=value,at=time.time()))
    return key
