import os
from datetime import timedelta

import torch
import torch.distributed as dist

from transformers import (
    MuseSparkTextModel,
    DistributedConfig,
)

rank = int(os.environ["SLURM_PROCID"])
local_rank = int(os.environ["SLURM_LOCALID"])
world = int(os.environ["SLURM_NTASKS"])

assert world == 4
assert torch.cuda.device_count() == 4

torch.cuda.set_device(local_rank)
device = torch.device(f"cuda:{local_rank}")

os.environ["RANK"] = str(rank)
os.environ["WORLD_SIZE"] = str(world)
os.environ["LOCAL_RANK"] = str(local_rank)

print(
    f"RANK_START rank={rank} "
    f"device={device} "
    f"gpu={torch.cuda.get_device_name(device)}",
    flush=True,
)

try:
    dist.init_process_group(
        backend="nccl",
        init_method="env://",
        rank=rank,
        world_size=world,
        timeout=timedelta(seconds=180),
        device_id=device,
    )

    cfg = DistributedConfig(
        tp_size=4,
        ep_size=4,
    )

    model = MuseSparkTextModel.from_pretrained(
        os.environ["SPARK_TINY_CHECKPOINT"],
        distributed_config=cfg,
        dtype=torch.bfloat16,
        experts_implementation="grouped_mm",
        local_files_only=True,
    )
    model.eval()

    tp_plan = getattr(model, "tp_plan", None)
    ep_plan = getattr(model, "ep_plan", None)
    backend = getattr(
        model.config,
        "_experts_implementation",
        None,
    )

    print(
        f"PLANS rank={rank} "
        f"TP={bool(tp_plan)} "
        f"EP={bool(ep_plan)} "
        f"EXPERT_BACKEND={backend}",
        flush=True,
    )

    if not tp_plan or not ep_plan:
        raise RuntimeError(
            "Expected both TP and EP plans to be active"
        )

    if backend != "grouped_mm":
        raise RuntimeError(
            f"Unexpected experts backend: {backend}"
        )

    ids = torch.arange(
        3, 35,
        dtype=torch.long,
        device=device,
    ).reshape(2, 16)

    with torch.inference_mode():
        output = model(
            input_ids=ids,
            use_cache=False,
        )

    hidden = output.last_hidden_state
    torch.cuda.synchronize(device)

    assert tuple(hidden.shape) == (2, 16, 128)
    assert torch.isfinite(hidden).all().item()

    print(
        f"DISTRIBUTED_FORWARD_PASS rank={rank} "
        f"shape={tuple(hidden.shape)} "
        f"dtype={hidden.dtype}",
        flush=True,
    )

    dist.barrier()

finally:
    if dist.is_initialized():
        dist.destroy_process_group()
