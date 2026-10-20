#!/usr/bin/env python3
"""Slurm 32-rank GPU/NCCL communication test. Does NOT load Spark."""
import os
import sys
from datetime import timedelta
import torch
import torch.distributed as dist

rank = int(os.environ['SLURM_PROCID'])
local = int(os.environ['SLURM_LOCALID'])
world = int(os.environ['SLURM_NTASKS'])
assert world == 32, f'Expected exactly 32 ranks; got {world}'
assert torch.cuda.is_available(), f'No GPU at rank {rank}'
assert torch.cuda.device_count() >= 1
# Under --gpus-per-task=1, rank sees one CUDA device; select device 0.
torch.cuda.set_device(0)
mem = torch.cuda.get_device_properties(0).total_memory
if mem < 78_000_000_000:
    raise RuntimeError(f'Rank {rank}: this is not an 80GB A100 (bytes={mem})')
print(f'GPU_RANK={rank} LOCAL={local} GPU={torch.cuda.get_device_name(0)} MEM_BYTES={mem}',flush=True)
os.environ['RANK'] = str(rank)
os.environ['WORLD_SIZE'] = str(world)
dist.init_process_group('nccl', init_method='env://', rank=rank, world_size=world, timeout=timedelta(seconds=180))
x = torch.ones(1, device='cuda')
dist.all_reduce(x)
torch.cuda.synchronize()
if float(x.item()) != world:
    raise RuntimeError(f'Rank {rank}: NCCL reduction invalid: {x.item()}')
print(f'COLLECTIVE_PASS RANK={rank} ALL_REDUCE={x.item()}',flush=True)
dist.destroy_process_group()
