import os
import socket
from datetime import timedelta

import torch
import torch.distributed as dist

from transformers import (
    MuseSparkTextModel,
    DistributedConfig,
)

rank = int(os.environ["SLURM_PROCID"])
local = int(os.environ["SLURM_LOCALID"])
world = int(os.environ["SLURM_NTASKS"])

assert world == 32, f"Expected 32 ranks, got {world}"
assert torch.cuda.device_count() == 4

torch.cuda.set_device(local)
device = torch.device(f"cuda:{local}")

os.environ["RANK"] = str(rank)
os.environ["WORLD_SIZE"] = str(world)
os.environ["LOCAL_RANK"] = str(local)

print(
    f"RANK_START rank={rank} "
    f"node={socket.gethostname()} "
    f"device={device}",
    flush=True,
)

try:
    dist.init_process_group(
        backend="nccl",
        init_method="env://",
        rank=rank,
        world_size=world,
        device_id=device,
        timeout=timedelta(seconds=360),
    )

    print(
        f"NCCL_INITIALIZED rank={rank}",
        flush=True,
    )

    config = DistributedConfig(
        tp_size=32,
        ep_size=32,
    )

    model = MuseSparkTextModel.from_pretrained(
        os.environ["SPARK_TINY_CHECKPOINT"],
        distributed_config=config,
        dtype=torch.bfloat16,
        experts_implementation="grouped_mm",
        local_files_only=True,
    ).eval()

    tp_active = bool(getattr(model, "tp_plan", None))
    ep_active = bool(getattr(model, "ep_plan", None))
    backend = getattr(
        model.config,
        "_experts_implementation",
        None,
    )

    print(
        f"MODEL_LOADED rank={rank} "
        f"TP={tp_active} "
        f"EP={ep_active} "
        f"BACKEND={backend}",
        flush=True,
    )

    assert tp_active and ep_active
    assert backend == "grouped_mm"

    # Identical input on every rank.
    input_ids = torch.arange(
        3, 67,
        dtype=torch.long,
        device=device,
    ).reshape(2, 32)

    with torch.inference_mode():
        output = model(
            input_ids=input_ids,
            use_cache=False,
        )

    hidden = output.last_hidden_state
    torch.cuda.synchronize(device)

    assert hidden.shape == (2, 32, 1024)
    assert torch.isfinite(hidden).all().item()

    print(
        f"DISTRIBUTED_FORWARD_PASS rank={rank} "
        f"shape={tuple(hidden.shape)} "
        f"dtype={hidden.dtype}",
        flush=True,
    )

    # Verify replicated outputs agree across ranks.
    reference = torch.zeros_like(
        hidden,
        dtype=torch.float32,
    )

    if rank == 0:
        reference.copy_(hidden.float())

    dist.broadcast(reference, src=0)

    max_diff = (
        hidden.float() - reference
    ).abs().max()

    dist.all_reduce(
        max_diff,
        op=dist.ReduceOp.MAX,
    )

    difference = max_diff.item()

    if rank == 0:
        print(
            f"REPLICA_MAX_ABS_DIFF={difference:.8f}",
            flush=True,
        )

    if difference > 0.1:
        raise RuntimeError(
            f"REPLICA_OUTPUT_MISMATCH={difference}"
        )

    print(
        f"REPLICA_CHECK_PASS rank={rank}",
        flush=True,
    )

    dist.barrier()

    if rank == 0:
        print(
            "TP32_EP32_DISTRIBUTED_EXECUTION=PASS",
            flush=True,
        )

finally:
    if dist.is_initialized():
        dist.destroy_process_group()
