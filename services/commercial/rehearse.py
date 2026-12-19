"""Optional visible browser rehearsal. Runs in a separate process without API keys."""

import json
import os
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

QUESTIONS = [
    "Which two hypotheses disagree most about the expected measurement? Cite the underlying papers and identify one unresolved assumption.",
    "For the disagreement you just identified, what control would resolve that assumption? Cite the relevant evidence.",
]


def run(page, url, root):
    page.goto(url)
    page.locator("#level").select_option("C1")
    page.click("#reviewCost")
    page.wait_for_selector("#quote[open]")
    if page.inner_text("#model").startswith("TEST FIXTURE"):
        page.click("#confirmQuote")
    else:
        print("Review and confirm the estimated cost in your browser.", flush=True)
    page.wait_for_url("**/?run=*", timeout=600000)
    page.wait_for_selector("#state")
    run_url = page.url
    initial = page.evaluate("current.receipt")
    rid = initial["run_id"]
    print("Running", run_url, flush=True)
    page.reload()
    page.wait_for_function(
        """() => window.document.querySelector('#state').textContent &&
        !['QUEUED','CHECKING_MODEL','RETRIEVING','REVIEWING EVIDENCE','GENERATING','COMMUNITY'].includes(document.querySelector('#state').textContent)""",
        timeout=1300000,
    )
    for index, question in enumerate(QUESTIONS):
        if page.inner_text("#state") != "COMPLETED":
            break
        page.fill("#message", question)
        with page.expect_response(
            lambda r: r.url.endswith("/turns") and r.request.method == "POST"
        ) as event:
            page.click("#follow button")
        ack = event.value
        acknowledged = ack.json()
        if ack.status != 202 or acknowledged["state"] != "PENDING":
            raise RuntimeError("Missing durable acknowledgment")
        page.wait_for_function(
            """i => current.turns.length>i && ['ANSWERED','FAILED'].includes(current.turns[i].state)""",
            arg=index,
            timeout=500000,
        )
        page.reload()
        page.wait_for_selector("#state")
        turns = page.evaluate("current.receipt.turns")
        if (
            len(turns) != index + 1
            or turns[-1]["turn_id"] != acknowledged["request_id"]
        ):
            raise RuntimeError("Turn identity changed on reload")
        if turns[-1]["state"] != "ANSWERED" or not turns[-1]["sources"]:
            break
    with page.expect_download() as event:
        page.click("#download")
    target = root / f"merit-{rid}.json"
    event.value.save_as(target)
    receipt = json.loads(target.read_text())
    if page.url != run_url or any(
        receipt[k] != initial[k] for k in ("thread_id", "run_id", "commit", "model")
    ):
        raise RuntimeError("Investigation identity changed on reload")
    complete = (
        receipt["state"] == "COMPLETED"
        and len(receipt["native"]) == 4
        and all(
            r["exit_status"] == 0
            and r["validated"]
            and r["observed_evidence_sha256"] == receipt["evidence_sha256"]
            for r in receipt["native"].values()
        )
        and len(receipt["stages"]) == 5
        and receipt["community_executed"]
        and len(receipt["turns"]) == 2
        and all(t["state"] == "ANSWERED" and t["sources"] for t in receipt["turns"])
    )
    print(
        receipt["backend"],
        "Workflow checks passed" if complete else "Incomplete run",
        receipt["state"],
        "Receipt",
        target,
        flush=True,
    )
    return complete


def main():
    port = int(sys.argv[1])
    root = Path("runs").resolve()
    url = f"http://127.0.0.1:{port}/"
    for _ in range(60):
        try:
            with urlopen(url, timeout=1):
                break
        except OSError:
            time.sleep(0.5)
    with sync_playwright() as driver:
        browser = driver.chromium.launch_persistent_context(
            root / "demo-browser",
            headless=False,
            executable_path=os.environ.get("MERIT_CHROMIUM") or None,
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        try:
            run(page, url, root)
        finally:
            print(
                "The browser remains interactive. Close the demo window before stopping the server.",
                flush=True,
            )
            if not page.is_closed():
                page.wait_for_event("close", timeout=0)


if __name__ == "__main__":
    main()
