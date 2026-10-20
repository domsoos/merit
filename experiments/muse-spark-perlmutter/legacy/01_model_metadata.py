#!/usr/bin/env python3
"""Read-only Hugging Face metadata; downloads *only* config.json (~KB)."""
import json
import os
from pathlib import Path
from huggingface_hub import HfApi, hf_hub_download

model = 'meta-models/Muse-Spark-Open-816B-A42B'  # BF16, NOT NVFP4
api = HfApi()
try:
    info = api.model_info(model, files_metadata=True, token=os.environ.get('HF_TOKEN'))
    shards = [s for s in info.siblings if s.rfilename.endswith('.safetensors')]
    sizes = [s.size for s in shards if s.size is not None]
    print('MODEL=', model)
    print('HF_REVISION=', info.sha)
    print('SAFETENSORS_SHARDS=', len(shards))
    print('SHARD_SIZES_KNOWN=', len(sizes), '/', len(shards))
    print('TOTAL_SAFETENSORS_BYTES=', sum(sizes) if len(sizes)==len(shards) else 'UNKNOWN')
    cfg = json.loads(Path(hf_hub_download(model, 'config.json', token=os.environ.get('HF_TOKEN'))).read_text())
    print('MODEL_TYPE=', cfg.get('model_type'))
    print('ARCHITECTURES=', cfg.get('architectures'))
    print('AUTO_MAP=', cfg.get('auto_map'))
    print('TORCH_DTYPE=', cfg.get('torch_dtype') or cfg.get('dtype'))
    print('MAX_POSITION_EMBEDDINGS=', cfg.get('max_position_embeddings'))
    print('METADATA_ONLY=PASS')
except Exception as exc:
    print('MODEL_METADATA_FAILED=', type(exc).__name__, str(exc)[:700])
    raise
