"""Verify the frozen retrieval table and print its published precision."""
import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path

folder = Path(__file__).resolve().parent
root = folder.parents[2]
artifact = folder / "retrieval.csv"
manifest = root / "config/provenance/researchbench-retrieval-artifacts.json"
expected = json.loads(manifest.read_bytes())["artifacts"]["figure_input"]
data = artifact.read_bytes()
if len(data) != expected["bytes"] or hashlib.sha256(data).hexdigest() != expected["sha256"]:
    raise SystemExit("Frozen retrieval CSV does not match its provenance record")

with artifact.open(newline="") as source:
    rows = list(csv.DictReader(source))
print("Method | Questions | HR@15 (%) | HR@3 (%)")
for row in rows:
    hr15 = Decimal(row["hr15"]) * 100
    hr3 = Decimal(row["hr3"]) * 100
    print(f"{row['method']} | {row['n']} | {hr15:.2f} | {hr3:.2f}")
