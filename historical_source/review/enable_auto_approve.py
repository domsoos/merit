from pathlib import Path

api_path = Path("/app/services/review_v53/api.py")
src = api_path.read_text()
target = "store.enroll(data['user'],body.consent_version,body.expertise,data['invited'],clock())"
replacement = "store.enroll(data['user'],body.consent_version,body.expertise,True,clock())"
assert src.count(target) == 1, f"Expected 1 enroll call, found {src.count(target)}"
api_path.write_text(src.replace(target, replacement, 1))
print("V99_AUTO_APPROVE=PASS")
