"""Qwen GPU retrieval across the complete topic catalog, with per-job vector reuse."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
import numpy as np

INSTRUCTION = ('Given a scientific research objective, retrieve topic descriptions that provide '
               'appropriate literature-search routes for its subject and physical or biological question.')


def document(topic):
    return '\n'.join([
        'Topic: '+str(topic.get('topic_name') or ''),
        'Description: '+str(topic.get('description') or ''),
        'Keywords: '+', '.join(map(str,topic.get('keywords') or [])),
        'Subfield: '+str(topic.get('subfield_name') or ''),
        'Field: '+str(topic.get('field_name') or ''),
        'Domain: '+str(topic.get('domain_name') or '')])


def unit_vectors(values,rows,dimensions):
    array = np.asarray(values,dtype=np.float32)
    if array.shape != (rows,dimensions) or not np.isfinite(array).all():
        raise ValueError('INVALID_TOPIC_EMBEDDING_ARRAY')
    norms = np.linalg.norm(array,axis=1,keepdims=True)
    if np.any(norms <= 1e-12):
        raise ValueError('ZERO_TOPIC_EMBEDDING')
    return array/norms


def embeddings(backend,texts,cache,identity):
    key = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    folder = Path(cache)/key
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    if folder.is_symlink():
        raise ValueError('TOPIC_CACHE_DIRECTORY_IS_SYMLINK')
    vectors, meta = folder/'vectors.npy', folder/'metadata.json'
    if vectors.is_file() and meta.is_file() and not vectors.is_symlink() and not meta.is_symlink():
        try:
            info = json.loads(meta.read_text())
            if info['identity'] == identity and info['sha256'] == hashlib.sha256(vectors.read_bytes()).hexdigest():
                return unit_vectors(np.load(vectors,allow_pickle=False),len(texts),backend.dimensions),True
        except (ValueError,KeyError,TypeError,OSError):
            pass
    if vectors.exists() or meta.exists() or vectors.is_symlink() or meta.is_symlink():
        # A damaged or incomplete derived cache is rebuilt and preserved for diagnosis.
        folder.rename(folder.with_name(key+'.invalid-'+str(time.time_ns())))
        folder.mkdir(mode=0o700)
    values = backend._encode_documents(texts)
    values = unit_vectors(values,len(texts),backend.dimensions)
    with vectors.open('xb') as stream:
        np.save(stream,values,allow_pickle=False)
    with meta.open('x') as stream:
        json.dump({'identity':identity,'sha256':hashlib.sha256(vectors.read_bytes()).hexdigest()},stream,sort_keys=True)
    return values,False


def candidates(backend,topics,goal,queries,cache,identity):
    vectors, cached = embeddings(backend,[document(topic) for topic in topics],cache,identity)
    texts = [goal]+[goal+'\nFocused literature-search query: '+query for query in queries]
    rankings, scores = [], []
    for text in texts:
        vector = backend._encode_query(instruction=INSTRUCTION,query_text=text)
        vector = unit_vectors(np.asarray(vector)[None,:],1,backend.dimensions)[0]
        similarity = np.clip(vectors@vector,-1,1)
        scores.append(similarity)
        rankings.append(np.argsort(-similarity,kind='stable').tolist())
    # Reserve room for the full objective and for LLM-proposed search refinements.
    chosen = rankings[0][:20]
    seen = set(chosen)
    for rank in range(len(topics)):
        for order in rankings[1:] or rankings[:1]:
            index = order[rank]
            if index not in seen:
                chosen.append(index)
                seen.add(index)
            if len(chosen) >= min(40,len(topics)):
                break
        if len(chosen) >= min(40,len(topics)):
            break
    chosen.sort(key=lambda index:(-float(scores[0][index]),int(topics[index]['topic_id'])))
    result = []
    for index in chosen:
        topic = dict(topics[index])
        topic['semantic_score'] = (float(scores[0][index])+1)/2
        topic['retrieval_backend'] = 'QWEN_FULL_CATALOG_SEMANTIC'
        result.append(topic)
    return result,cached


def main():
    p = argparse.ArgumentParser()
    for name in ('catalog','request','output','cache','model'):
        p.add_argument('--'+name,required=True)
    args = p.parse_args()
    import torch
    from gpu_environment import verify_science_cuda
    from merit.tools.qwen_embedding_backend_v37 import SentenceTransformerSemanticBackend
    proof = verify_science_cuda(torch,os.environ)
    raw = Path(args.catalog).read_bytes()
    topics = json.loads(raw)['topics']
    request = json.loads(Path(args.request).read_text())
    backend = SentenceTransformerSemanticBackend(model_name=args.model,device='cuda:0',batch_size=8,
                                                  max_seq_length=2048,dimensions=1024)
    model_config = Path(args.model)/'config.json'
    identity = {'catalog_sha256':hashlib.sha256(raw).hexdigest(), 'model_path':str(Path(args.model).resolve()),
                'model_config_sha256':hashlib.sha256(model_config.read_bytes()).hexdigest(),
                'backend_sha256':hashlib.sha256(Path(__import__('merit.tools.qwen_embedding_backend_v37',fromlist=['x']).__file__).read_bytes()).hexdigest(),
                'slurm_job_id':os.environ['SLURM_JOB_ID'],'dimensions':1024,'max_seq_length':2048}
    while True:
        try:
            result,cached = candidates(backend,topics,request['goal'],request['queries'],args.cache,identity)
            break
        except torch.cuda.OutOfMemoryError:
            if backend.batch_size == 1:
                raise
            backend.batch_size = max(1,backend.batch_size//2)
            torch.cuda.empty_cache()
    torch.cuda.synchronize()
    proof['model_cuda_memory_bytes'] = torch.cuda.memory_allocated(0)
    if proof['model_cuda_memory_bytes'] < 256*1024*1024:
        raise RuntimeError('QWEN_MODEL_NOT_RESIDENT_ON_GPU')
    with Path(args.output).open('x') as stream:
        json.dump({'schema':'merit-semantic-topics-v37','candidates':result,
            'provenance':{'catalog_size':len(topics),'catalog_sha256':identity['catalog_sha256'],
                          'complete_catalog_searched':True,'vectors_reused':cached,
                          'backend':backend.metadata(),'cuda_execution':proof}},stream,ensure_ascii=False)
    print('QWEN_SEMANTIC_TOPIC_RETRIEVAL=COMPLETE; CATALOG_SIZE='+str(len(topics)))


if __name__ == '__main__':
    main()
