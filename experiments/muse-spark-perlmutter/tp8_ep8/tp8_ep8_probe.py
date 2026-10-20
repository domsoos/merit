import os
import socket
from datetime import timedelta

import torch
import torch.distributed as dist

from transformers import MuseSparkTextModel, DistributedConfig

rank = int(os.environ["SLURM_PROCID"])
local = int(os.environ["SLURM_LOCALID"])
world = int(os.environ["SLURM_NTASKS"])

assert world == 8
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
        timeout=timedelta(seconds=180),
    )

    model = MuseSparkTextModel.from_pretrained(
        os.environ["SPARK_TINY_CHECKPOINT"],
        distributed_config=DistributedConfig(
            tp_size=8,
            ep_size=8,
        ),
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
        f"PLANS rank={rank} "
        f"TP={tp_active} EP={ep_active} "
        f"BACKEND={backend}",
        flush=True,
    )

    assert tp_active and ep_active
    assert backend == "grouped_mm"

    ids = torch.arange(
        3, 35, dtype=torch.long, device=device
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
