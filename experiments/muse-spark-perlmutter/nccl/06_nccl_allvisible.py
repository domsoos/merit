#!/usr/bin/env python3

import os
import socket
import torch
import torch.distributed as dist
from datetime import timedelta

rank = int(os.environ["SLURM_PROCID"])
local_rank = int(os.environ["SLURM_LOCALID"])
world = int(os.environ["SLURM_NTASKS"])

visible = os.environ.get(
    "CUDA_VISIBLE_DEVICES", "<unset>"
)
count = torch.cuda.device_count()

print(
    f"BINDING rank={rank} local={local_rank} "
    f"host={socket.gethostname()} "
    f"CUDA_VISIBLE_DEVICES={visible} "
    f"CUDA_COUNT={count} "
    f"STEP_GPUS={os.environ.get('SLURM_STEP_GPUS')}",
    flush=True
)

# Four A100s should be visible to EVERY rank.
if count != 4:
    raise RuntimeError(
        f"EXPECTED_4_VISIBLE_GPUS rank={rank} got={count}"
    )

if not 0 <= local_rank < 4:
    raise RuntimeError(
        f"INVALID_LOCAL_RANK={local_rank}"
    )

# Each of four local ranks selects a different GPU.
device = torch.device(f"cuda:{local_rank}")
torch.cuda.set_device(device)

props = torch.cuda.get_device_properties(device)

print(
    f"GPU_ASSIGNMENT rank={rank} "
    f"local={local_rank} "
    f"selected={device} "
    f"name={props.name} "
    f"bytes={props.total_memory}",
    flush=True
)

if (
    "A100" not in props.name
    or props.total_memory < 78_000_000_000
):
    raise RuntimeError(
        f"UNEXPECTED_GPU rank={rank}"
    )

x = torch.ones(1, device=device)
torch.cuda.synchronize(device)

print(
    f"CUDA_PRECHECK_PASS rank={rank}",
    flush=True
)

os.environ["RANK"] = str(rank)
os.environ["WORLD_SIZE"] = str(world)

try:
    dist.init_process_group(
        backend="nccl",
        init_method="env://",
        rank=rank,
        world_size=world,
        timeout=timedelta(seconds=180),
        device_id=device
    )

    dist.all_reduce(
        x,
        op=dist.ReduceOp.SUM
    )

    torch.cuda.synchronize(device)
    result = float(x.item())

    if abs(result - world) > 1e-5:
        raise RuntimeError(
            f"ALLREDUCE_MISMATCH "
            f"rank={rank} result={result}"
        )

    print(
        f"COLLECTIVE_PASS rank={rank} "
        f"ALL_REDUCE={result}",
        flush=True
    )

finally:
    if dist.is_initialized():
        dist.destroy_process_group()
