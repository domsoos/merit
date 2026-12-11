"""Use the existing fresh science+community+conversation implementation."""
import argparse
import importlib.util
import os
from pathlib import Path
import socket
import stat
import sys
import time
import hashlib
import json

from live_store_v113 import Exchange, digest, directory, private, read, write


def owned_listener(pid,port):
    descendants=set();todo=[pid]
    while todo:
        current=todo.pop()
        if current in descendants:continue
        descendants.add(current)
        try:todo.extend(int(n) for n in (Path('/proc')/str(current)/'task'/str(current)/'children').read_text().split())
        except OSError:pass
    inodes=set()
    for name in ('tcp','tcp6'):
        for line in (Path('/proc/net')/name).read_text().splitlines()[1:]:
            fields=line.split()
            if len(fields)>9 and fields[3]=='0A' and int(fields[1].rsplit(':',1)[1],16)==port:
                inodes.add('socket:['+fields[9]+']')
    for child in descendants:
        try:
            for entry in (Path('/proc')/str(child)/'fd').iterdir():
                try:
                    if os.readlink(entry) in inodes:return True
                except OSError:pass
        except OSError:pass
    return False


def main():
    stage=Path(__file__).resolve().parent
    for name,pin in json.loads((stage/'payload-sha256.json').read_text()).items():
        if Path(name).name!=name or hashlib.sha256((stage/name).read_bytes()).hexdigest()!=pin:
            raise SystemExit('Staged worker source changed: '+name)
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--runtime',type=Path,required=True)
    parser.add_argument('--server-launch',type=Path,required=True)
    args=parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):raise SystemExit('Use a four-GPU Slurm allocation')
    devices=os.environ.get('CUDA_VISIBLE_DEVICES','').split(',')
    if len(devices)!=4 or not all(devices):raise SystemExit('Exactly four visible allocation GPUs are required')
    repo=Path.home()/'merit'
    for key in list(os.environ):
        if key.startswith(('MERIT_LEGACY_IMPORT','MERIT_NATIVE_REUSE','MERIT_SAKANA_PREFIX','MERIT_CURRENT_COVERAGE',
                           'MERIT_CONTEXT_MODEL_BINDING','MERIT_BENCH_','MERIT_STUDY_')) or key in (
            'MERIT_SAKANA_CHECKPOINT_V58','MERIT_SAKANA_WALL_V58','MERIT_COSCI_REQUEST_V62','MERIT_COSCI_REQUEST_SHA_V62'):
            os.environ.pop(key)
    integration_repo=Path(__file__).resolve().parents[3]
    sys.path[:0]=[
        str(args.runtime/'worker'),
        str(args.runtime),
        str(integration_repo/'src'),
        str(repo/'src'),
    ]
    from runtime_bindings import bind_research_package, native_session_environment
    canonical_session=bind_research_package(integration_repo)
    from merit.research.execution import validate_restored_revision
    if not Path(canonical_session.__file__).resolve().is_relative_to(integration_repo.resolve()):
        raise SystemExit('Canonical research package not loaded')
    ScientificSessionMixin=canonical_session.ScientificSessionMixin
    import workspace_warm_grounding_v29 as original
    original.verify_sources(args.runtime,repo,os.environ['MERIT_WARM_V29_MANIFEST_SHA256'])
    import fcntl
    root=private(args.root)
    fd=os.open(root/'.pool.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:raise SystemExit('Unsafe pool lock')
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    original_role=original.role_environments

    def roles(env,*,base_url,api_key):
        glimmer,science=original_role(dict(env,CUDA_VISIBLE_DEVICES=','.join(devices[:2])),base_url=base_url,api_key=api_key)
        glimmer.update(CUDA_VISIBLE_DEVICES=','.join(devices[:2]),MERIT_LIVE_API_KEY=api_key)
        science.update(CUDA_VISIBLE_DEVICES=','.join(devices[2:]))
        science=native_session_environment(science,api_key)
        return glimmer,science

    original.role_environments=roles
    original.Exchange=Exchange
    from live_dialogue_v113 import converse
    original.converse=converse
    base=original.ScienceSession

    class Session(ScientificSessionMixin,base):
        def run(self):
            # Persist scientific state beyond the model process/allocation.
            path=self.exchange.folder/'saved-context.json'
            manifest=self.exchange.read('manifest')
            if path.is_file():
                saved=read(path)
                if (saved['request_sha256']!=manifest['request_sha256'] or digest(saved['context'])!=saved['context_sha256']
                    or saved['runtime_sha256']!=os.environ['MERIT_WARM_V29_MANIFEST_SHA256']):
                    raise ValueError('Saved scientific context binding changed')
                if saved['context'].get('state',{}).get('community_executed') is True:
                    for key,value in saved['context'].items():setattr(self,key,value)
                    self.waiting=False;self.community_waiting=False
                    self.community_retry_exhausted=False;self.community_repairs=3
                    validate_restored_revision(self, initial_only=True)
                    from merit.research.investigations import refresh_view
                    refresh_view(self)
                    return
            super().run()
            if getattr(self,'community_result',{}).get('status')=='COMPLETED':
                self.publish(self.state['state'],community_result=self.community_result.get('result'))
            self.persist_initial_context()

        def publish(self, state, **fields):
            paused = state in {"NEEDS_CLARIFICATION", "NEEDS_RETRY", "BUDGET_EXHAUSTED"}
            has_handler = bool(
                getattr(self, "waiting", False) or getattr(self, "community_waiting", False)
            )
            fields["pause_accepts_turn"] = paused and has_handler
            return super().publish(state, **fields)

        def persist_initial_context(self):
            if (self.exchange.folder/'saved-context.json').is_file():
                validate_restored_revision(self, initial_only=True)
                return
            manifest=self.exchange.read('manifest')
            context={key:getattr(self,key) for key in ('pack','pack_text','pack_sha','hypotheses',
                     'community_result','level','state') if hasattr(self,key)}
            if context.get('state',{}).get('all_four_native_outputs') is True and context['state'].get('community_executed') is True:
                self.exchange.write('saved-context',dict(context=context,context_sha256=digest(context),
                    request_sha256=manifest['request_sha256'],runtime_sha256=os.environ['MERIT_WARM_V29_MANIFEST_SHA256']))


        def messages(self, turn, token_count, limit):
            from merit.research.investigations import (
                enrich_messages, history,
            )
            latest = history(self)[-1]

            def enriched(values):
                return enrich_messages(self, values, latest)

            base = super().messages(
                turn,
                lambda values: token_count(enriched(values)),
                limit,
            )
            return enriched(base)

        def reconcile_investigations(self):
            from merit.research.investigations import (
                reconcile_interrupted_investigations,
            )
            reconcile_interrupted_investigations(self)

        def handle_investigation(self, turn):
            from merit.research.investigations import (
                handle_investigation,
            )
            return handle_investigation(self, turn)


    original.ScienceSession=Session
    # Derive only the server-launch path; preserve all scientific operations.
    import inspect
    source=inspect.getsource(original.main)
    anchor="runtime = root / 'worker/two_gpu_runtime_v53.sh'"
    if source.count(anchor)!=1:raise SystemExit('Scientific worker launch contract changed')
    source=source.replace(anchor,'runtime = Path('+repr(str(args.server_launch))+')',1)
    ready='proof = client.ready(timeout=min(120, remaining))'
    if source.count(ready)!=1:raise SystemExit('Scientific worker readiness contract changed')
    source=source.replace(ready,"if not _live_owned_listener(process.pid,args.port): raise OSError('Waiting for owned model listener')\n                "+ready,1)
    namespace=dict(vars(original));namespace['ScienceSession']=Session
    namespace['_live_owned_listener']=owned_listener
    exec(compile(source,'fresh-worker-v113','exec'),namespace)
    stop_at=int(os.environ.get('SLURM_JOB_END_TIME') or int(time.time()+7000))-180
    print('FRESH_QUESTION_WORKER_WAITING',flush=True)
    while time.time()<stop_at:
        pending=[]
        for folder in root.iterdir():
            if len(folder.name)!=32 or folder.is_symlink() or not folder.is_dir():continue
            try:
                manifest=read(folder/'manifest.json');status=read(folder/'status.json')
            except (OSError,ValueError):continue
            if status.get('state')=='QUEUED':pending.append((manifest['created'],folder))
        if not pending:time.sleep(2);continue
        _,folder=min(pending)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        sys.argv=['fresh-worker-v113','--control',str(folder/'exchange'),'--port',str(port),'--science-root',str(args.runtime)]
        try:namespace['main']()
        except Exception as error:
            print('RUN_FAILED',folder.name,type(error).__name__,str(error)[:160],flush=True)
        # main installs a signal handler. Avoid carrying a stale exchange into a new run.
        break
    os.close(fd)


if __name__=='__main__':main()
