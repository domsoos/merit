import torch
import torch.nn.functional as F
import transformers

from transformers import (
    MuseSparkTextConfig,
    MuseSparkTextModel,
)

torch.manual_seed(42)

assert torch.cuda.is_available()
device = torch.device("cuda:0")
torch.cuda.set_device(device)

print("TORCH=", torch.__version__, flush=True)
print("TRANSFORMERS=", transformers.__version__, flush=True)
print("GPU=", torch.cuda.get_device_name(0), flush=True)
print("SM=", torch.cuda.get_device_capability(0), flush=True)

assert torch.cuda.get_device_capability(0) == (8, 0)

# ---------------------------------------------
# TEST A: Actual BF16 grouped GEMM on A100
# ---------------------------------------------

a = torch.randn(
    4, 16, 64,
    device=device,
    dtype=torch.bfloat16
)

b = torch.randn(
    4, 64, 64,
    device=device,
    dtype=torch.bfloat16
)

grouped = F.grouped_mm(a, b)

reference = torch.stack([
    a[i] @ b[i] for i in range(4)
])

torch.cuda.synchronize()

torch.testing.assert_close(
    grouped,
    reference,
    rtol=0.05,
    atol=0.2
)

print(
    "BF16_GROUPED_MM_A100=PASS",
    flush=True
)

# ---------------------------------------------
# TEST B: Tiny Muse Spark text architecture
# Random weights, not pretrained Spark
# ---------------------------------------------

cfg = MuseSparkTextConfig(
    vocab_size=256,
    hidden_size=128,
    intermediate_size=256,
    num_hidden_layers=2,
    num_attention_heads=4,
    num_key_value_heads=2,
    head_dim=32,
    max_position_embeddings=256,
    sliding_window=64,
    num_local_experts=4,
    num_experts_per_tok=2,
    moe_hidden_size=64,
    moe_intermediate_size=64,
    use_cache=False,
    pad_token_id=0,
    bos_token_id=1,
    eos_token_id=2,
)

model = MuseSparkTextModel(cfg)
model = model.to(
    device=device,
    dtype=torch.bfloat16
).eval()

input_ids = torch.randint(
    3, 255,
    (2, 16),
    device=device
)

with torch.inference_mode():
    output = model(
        input_ids=input_ids,
        use_cache=False
    )

hidden = output.last_hidden_state
torch.cuda.synchronize()

assert hidden.shape == (2, 16, 128)
assert torch.isfinite(hidden).all().item()

print(
    "TINY_MUSE_SPARK_TEXT_FORWARD=PASS",
    flush=True
)
print("OUTPUT_SHAPE=", tuple(hidden.shape))
print("OUTPUT_DTYPE=", hidden.dtype)
print(
    "PEAK_GPU_MEMORY_GB=",
    round(torch.cuda.max_memory_allocated() / 1e9, 3)
)

print("NO_PRETRAINED_WEIGHTS_DOWNLOADED=YES")
print("SPARK_SM80_SMOKE=PASS")
