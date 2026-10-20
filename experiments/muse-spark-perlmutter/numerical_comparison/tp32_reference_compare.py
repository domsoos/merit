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


    # -----------------------------------------
    # Independent single-GPU reference
    # -----------------------------------------
    import json
    from pathlib import Path
    from safetensors.torch import load_file

    ref_dir = Path(os.environ["SPARK_REFERENCE_DIR"])

    metadata = json.loads(
        (ref_dir / "reference_metadata.json").read_text()
    )

    if metadata["input_ids"] != input_ids.cpu().tolist():
        raise RuntimeError("REFERENCE_INPUT_MISMATCH")

    if metadata["experts_backend"] != "grouped_mm":
        raise RuntimeError("REFERENCE_BACKEND_MISMATCH")

    reference = load_file(
        str(ref_dir / "reference_hidden.safetensors")
    )["hidden"].to(device=device, dtype=torch.float32)

    prediction = hidden.detach().float()

    assert tuple(reference.shape) == tuple(prediction.shape)
    assert torch.isfinite(reference).all().item()
    assert torch.isfinite(prediction).all().item()

    error = prediction - reference

    # Metrics ordered as:
    # max abs, mean abs, RMSE, relative L2.
    metrics = torch.stack([
        error.abs().max(),
        error.abs().mean(),
        torch.sqrt(error.square().mean()),
        torch.linalg.vector_norm(error)
        / torch.linalg.vector_norm(reference).clamp_min(1e-12),
    ])

    # Report the range across all 32 ranks.
    minimum = metrics.clone()
    maximum = metrics.clone()

    dist.all_reduce(minimum, op=dist.ReduceOp.MIN)
    dist.all_reduce(maximum, op=dist.ReduceOp.MAX)

    # Preselected engineering tolerances for BF16.
    # These are exploratory, not a formal error bound.
    limits = torch.tensor(
        [0.15, 0.02, 0.05, 0.05],
        device=device,
        dtype=torch.float32,
    )

    names = (
        "MAX_ABS_ERROR",
        "MEAN_ABS_ERROR",
        "RMSE",
        "RELATIVE_L2_ERROR",
    )

    if rank == 0:
        print("=== NUMERICAL REFERENCE COMPARISON ===",
              flush=True)

        for i, name in enumerate(names):
            print(
                f"{name}_MIN={minimum[i].item():.9f}",
                flush=True,
            )
            print(
                f"{name}_MAX={maximum[i].item():.9f}",
                flush=True,
            )
            print(
                f"{name}_LIMIT={limits[i].item():.9f}",
                flush=True,
            )

    passed = bool(torch.all(maximum <= limits).item())

    if not passed:
        if rank == 0:
            print(
                "REFERENCE_NUMERICAL_COMPARISON=FAIL",
                flush=True,
            )
        raise RuntimeError(
            "Distributed output differs beyond "
            "preselected BF16 tolerances"
        )

    print(
        f"REFERENCE_NUMERICAL_PASS rank={rank}",
        flush=True,
    )

    if rank == 0:
        print(
            "REFERENCE_NUMERICAL_COMPARISON=PASS",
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
