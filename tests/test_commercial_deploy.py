"""Spin manifest regression checks. No cluster credentials required."""

from scripts.commercial_deploy import resources


def test_spin_identity_is_scoped_to_gemini_container():
    image = "registry.nersc.gov/m5216/domsoos/merit-gemini@sha256:" + "a" * 64
    _, deployment, _, _ = resources(
        image, "nginx", None, [{"name": "registry-nersc"}], "nfs-client-vast"
    )
    pod = deployment["spec"]["template"]["spec"]
    sandbox = pod["securityContext"]
    assert "runAsGroup" not in sandbox
    assert "runAsUser" not in sandbox
    assert sandbox["fsGroup"] == 112800
    assert sandbox["runAsNonRoot"] is True
    container, = pod["containers"]
    assert container["name"] == "merit-gemini"
    assert container["image"] == image
    security = container["securityContext"]
    assert security["runAsUser"] == 115007
    assert security["runAsGroup"] == 112800
    assert security["allowPrivilegeEscalation"] is False
    assert security["capabilities"]["drop"] == ["ALL"]


def test_spin_route_appends_only_after_server_check(tmp_path):
    import json
    import os
    import subprocess
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts" / "commercial_route.sh"
    cli = tmp_path / "kubectl"
    cli.write_text("""#!/bin/sh
set -eu
test "$1" = -n && test "$2" = merit-gateway || exit 9
shift 2
case "$*" in
  'get ingress ingress -o go-template='*) printf '%s' "$RULE";;
  'get ingress ingress -o jsonpath='*) printf '456 %s' "$PATHS";;
  'patch ingress ingress --type=json -p '*)
    echo "$6" >> "$LOG"
    if [ "${7:-}" = --dry-run=server ]; then exit "$DENY"; fi
    echo patched >> "$LOG";;
  'rollout status deployment/merit-gemini --timeout=120s'|'get service merit-gemini') ;;
  *) exit 10;;
esac
""")
    cli.chmod(0o700)
    log = tmp_path / "calls"

    def run(rule, paths="/", deny=0):
        log.write_text("")
        env = dict(os.environ, PATH=f"{tmp_path}:/usr/bin:/bin", RULE=rule, PATHS=paths,
                   LOG=str(log), DENY=str(deny), MERIT_RANCHER_CLI="0", MERIT_ROUTE_DRY_RUN="0")
        return subprocess.run(["sh", str(script)], env=env).returncode

    for i in (0, 1):
        assert run(f"{i} ") == 0
        dry, actual, status = log.read_text().splitlines()
        assert status == "patched" and actual == dry
        tests, host, add = json.loads(actual)
        assert tests == {"op": "test", "path": "/metadata/resourceVersion", "value": "456"}
        assert host == {"op": "test", "path": f"/spec/rules/{i}/host", "value": "merit-api.lbl.gov"}
        assert add["op"] == "add" and add["path"] == f"/spec/rules/{i}/http/paths/-"
        assert add["value"]["path"] == "/api/workspace/v1/gemini"
        assert add["value"]["backend"]["service"] == {"name": "merit-gemini", "port": {"number": 8765}}
    assert run("1 ", deny=4) == 4
    assert len(log.read_text().splitlines()) == 1
    assert run("1 ", "/ /api/workspace/v1/gemini") == 0 and not log.read_text()
    for invalid in ("", "1 2 "):
        assert run(invalid) != 0 and not log.read_text()
