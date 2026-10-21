import json
import os
from pathlib import Path

import torch
from safetensors.torch import save_file

from transformers import MuseSparkTextModel

checkpoint = Path(os.environ["SPARK_TINY_CHECKPOINT"])
out = Path(os.environ["SPARK_REFERENCE_DIR"])

assert (checkpoint / "config.json").is_file()
assert list(checkpoint.glob("*.safetensors"))

torch.cuda.set_device(0)
device = torch.device("cuda:0")

print("REFERENCE_GPU=", torch.cuda.get_device_name(0), flush=True)

model = MuseSparkTextModel.from_pretrained(
    checkpoint,
    dtype=torch.bfloat16,
    experts_implementation="grouped_mm",
    local_files_only=True,
).to(device).eval()

backend = getattr(
    model.config,
    "_experts_implementation",
    None,
)

assert backend == "grouped_mm", backend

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
torch.cuda.synchronize()

assert tuple(hidden.shape) == (2, 32, 1024)
assert torch.isfinite(hidden).all().item()

reference = hidden.float().cpu().contiguous()

# Never silently overwrite a prior reference.
target = out / "reference_hidden.safetensors"
assert not target.exists(), (
    f"REFERENCE_ALREADY_EXISTS={target}"
)

temporary = out / "reference_hidden.partial.safetensors"
save_file({"hidden": reference}, str(temporary))
os.replace(temporary, target)

metadata = {
    "architecture": "MuseSparkTextModel",
    "dtype": str(hidden.dtype),
    "experts_backend": backend,
    "input_ids": input_ids.cpu().tolist(),
    "shape": list(reference.shape),
    "reference_mean": float(reference.mean()),
    "reference_std": float(reference.std()),
    "reference_max_abs": float(reference.abs().max()),
}

(out / "reference_metadata.json").write_text(
    json.dumps(metadata, indent=2)
)

print("REFERENCE_SHAPE=", tuple(reference.shape))
print("REFERENCE_MEAN=", metadata["reference_mean"])
print("REFERENCE_STD=", metadata["reference_std"])
print("REFERENCE_MAX_ABS=", metadata["reference_max_abs"])
print("REFERENCE_SAVED=", target)

print("SINGLE_GPU_REFERENCE=PASS")
