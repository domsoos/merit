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
