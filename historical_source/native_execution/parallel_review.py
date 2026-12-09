"""Bounded parallel waves of independent reviews, with immutable checkpoints.

The integration supplies the existing reviewer, validators, and EvidencePack
builder. This scheduler makes no scientific acceptance decisions.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import hashlib
import json
import os
from pathlib import Path
import time


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def checkpoint(path, record):
    # Exclusive creation: changed or concurrent records are never overwritten.
    import tempfile
    raw=canonical(record)
    fd,temporary=tempfile.mkstemp(prefix='.checkpoint-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),0o600); f.write(raw); f.flush(); os.fsync(f.fileno())
        try:
            os.link(temporary,path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes()!=raw:
                raise ValueError('REVIEW_CHECKPOINT_CONFLICT')
        parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally:os.unlink(temporary)



class ReviewPaused(RuntimeError): pass


def review_wave(*, jobs, identity, review, validate, cache, workers=4, server_capacity=4,
                deadline, stopped=lambda:False, now=time.monotonic):
    """Return complete results in input order; never publish a partial wave.

    jobs are independent, frozen request dictionaries, including their existing
    seeds. identity must pin model/tokenizer, prompt/schema and normalizer code.
    review(job, audit_directory, deadline) must enforce its own I/O timeout.
    The outer science-process supervisor remains the hard cancellation boundary.
    """
    if type(workers) is not int or type(server_capacity) is not int or not 1<=workers<=server_capacity<=16:
        raise ValueError('INVALID_CONCURRENCY_OR_SERVER_CAPACITY')
    if len(jobs)>workers:raise ValueError('WAVE_EXCEEDS_CONCURRENCY')
    required={'model','tokenizer','prompt','schema','normalizer'}
    if set(identity)!=required or any(not isinstance(v,str) or not v for v in identity.values()):
        raise ValueError('IMMUTABLE_REVIEW_IDENTITY_REQUIRED')
    # Freeze caller-owned objects before concurrent execution.
    jobs=json.loads(canonical(jobs));identity=json.loads(canonical(identity))
    for job in jobs:
        if not {'claim','papers','seed','min_confidence'}.issubset(job):
            raise ValueError('COMPLETE_REVIEW_REQUEST_REQUIRED')
        if not isinstance(job['claim'],str) or not job['claim'].strip() or not isinstance(job['papers'],list) or not job['papers'] or type(job['seed']) is not int:
            raise ValueError('INVALID_REVIEW_REQUEST')
    keys=[hashlib.sha256(canonical(dict(identity=identity,job=job))).hexdigest() for job in jobs]
    if len(set(keys))!=len(keys):raise ValueError('DUPLICATE_REVIEW_JOB')
    root=Path(cache)
    if root.is_symlink():raise ValueError('CACHE_SYMLINK_REFUSED')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    results=[None]*len(jobs);pending={}; pool=ThreadPoolExecutor(max_workers=workers)
    try:
        for index,job in enumerate(jobs):
            if stopped() or now()>=deadline:raise ReviewPaused('REVIEW_DEADLINE_OR_STOP')
            key=hashlib.sha256(canonical(dict(identity=identity,job=job))).hexdigest()
            directory=root/key
            if directory.is_symlink():raise ValueError('CACHE_SYMLINK_REFUSED')
            directory.mkdir(mode=0o700,exist_ok=True)
            path=directory/'completed.json'
            if path.is_symlink():raise ValueError('CACHE_SYMLINK_REFUSED')
            if path.exists():
                saved=json.loads(path.read_bytes())
                if set(saved)!={'key','result','result_sha256'} or saved['key']!=key:
                    raise ValueError('REVIEW_CHECKPOINT_BINDING_FAILED')
                if hashlib.sha256(canonical(saved['result'])).hexdigest()!=saved['result_sha256']:
                    raise ValueError('REVIEW_CHECKPOINT_HASH_FAILED')
                validate(job,saved['result']);results[index]=saved['result']
                continue
            # Every attempt gets an independent audit directory and HTTP client.
            import tempfile
            audit=Path(tempfile.mkdtemp(prefix='attempt-',dir=directory))
            future=pool.submit(review,job,audit,deadline)
            pending[future]=(index,job,key,path)
        while pending:
            if stopped() or now()>=deadline:raise ReviewPaused('REVIEW_DEADLINE_OR_STOP')
            done,_=wait(pending,timeout=min(.05,max(0,deadline-now())),return_when=FIRST_COMPLETED)
            for future in done:
                index,job,key,path=pending.pop(future)
                result=future.result()
                validate(job,result)
                record=dict(key=key,result=result,result_sha256=hashlib.sha256(canonical(result)).hexdigest())
                checkpoint(path,record)
                results[index]=result
        if stopped() or now()>=deadline:raise ReviewPaused('REVIEW_DEADLINE_OR_STOP')
        return results
    finally:
        for future in pending:future.cancel()
        # Running requests are not claimed cancelled. They must respect deadline.
        pool.shutdown(wait=False,cancel_futures=True)
