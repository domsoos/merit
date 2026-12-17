"""First install only. Create a separate workload and a single MERIT prefix, without editing the gateway."""

import argparse
import getpass
import json
import os
import re
import subprocess
from pathlib import Path

NS = "merit-gateway"
NAME = "merit-gemini"
HOST = "merit-api.lbl.gov"
PATH = "/api/workspace/v1/gemini"
LABEL = {"app.kubernetes.io/name": NAME}
SECRET = NAME + "-provider"
KUBECTL = ["kubectl"]


def kubectl(*args, value=None):
    return subprocess.run(
        [*KUBECTL, "-n", NS, *args],
        input=json.dumps(value) if value else None,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout.strip()


def resource(kind, spec, version="v1"):
    return {
        "apiVersion": version,
        "kind": kind,
        "metadata": {"namespace": NS, "name": NAME, "labels": LABEL},
        "spec": spec,
    }


def resources(image, ingress_class, tls, pulls, storage_class):
    if not re.fullmatch(
        r"registry\.nersc\.gov/m5216/domsoos/merit-gemini@sha256:[0-9a-f]{64}", image
    ):
        raise SystemExit(
            "Expected the published digest of the separate merit-gemini image"
        )
    pvc = {
        "accessModes": ["ReadWriteOnce"],
        "resources": {"requests": {"storage": "2Gi"}},
    }
    if storage_class:
        pvc["storageClassName"] = storage_class
    probe = {
        "httpGet": {
            "path": "/healthz",
            "port": 8765,
            "httpHeaders": [{"name": "Host", "value": HOST}],
        },
        "periodSeconds": 10,
        "timeoutSeconds": 5,
    }
    pod = {
        "automountServiceAccountToken": False,
        "imagePullSecrets": pulls,
        "securityContext": {
            "runAsNonRoot": True,
            "fsGroup": 112800,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": [
            {
                "name": NAME,
                "image": image,
                "ports": [{"containerPort": 8765}],
                "securityContext": {
                    # Keep the UID/GID pair off the Spin pod sandbox. Only the
                    # shared volume group belongs in the pod security context.
                    "runAsUser": 115007,
                    "runAsGroup": 112800,
                    "allowPrivilegeEscalation": False,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": {
                    "requests": {"cpu": "500m", "memory": "1Gi"},
                    "limits": {"cpu": "3", "memory": "5Gi"},
                },
                "env": [
                    {
                        "name": "GEMINI_API_KEY",
                        "valueFrom": {
                            "secretKeyRef": {"name": SECRET, "key": "GEMINI_API_KEY"}
                        },
                    }
                ],
                "readinessProbe": probe,
                "volumeMounts": [{"name": "state", "mountPath": "/data"}],
            }
        ],
        "volumes": [{"name": "state", "persistentVolumeClaim": {"claimName": NAME}}],
    }
    deployment = resource(
        "Deployment",
        {
            "replicas": 1,
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": LABEL},
            "template": {"metadata": {"labels": LABEL}, "spec": pod},
        },
        "apps/v1",
    )
    service = resource(
        "Service", {"selector": LABEL, "ports": [{"port": 8765, "targetPort": 8765}]}
    )
    ingress = resource(
        "Ingress",
        {
            "rules": [
                {
                    "host": HOST,
                    "http": {
                        "paths": [
                            {
                                "path": PATH,
                                "pathType": "Prefix",
                                "backend": {
                                    "service": {"name": NAME, "port": {"number": 8765}}
                                },
                            }
                        ]
                    },
                }
            ]
        },
        "networking.k8s.io/v1",
    )
    if ingress_class:
        ingress["spec"]["ingressClassName"] = ingress_class
    if tls:
        ingress["spec"]["tls"] = [{"hosts": [HOST], "secretName": tls}]
    return [resource("PersistentVolumeClaim", pvc), deployment, service, ingress]


def discover():
    candidates = []
    for item in json.loads(kubectl("get", "ingress", "-o", "json"))["items"]:
        for rule in item["spec"].get("rules", []):
            if rule.get("host") != HOST:
                continue
            for entry in rule["http"]["paths"]:
                path = entry.get("path", "/").rstrip("/")
                if path == PATH or path.startswith(PATH + "/"):
                    raise SystemExit("Gemini prefix already in use. No changes made.")
                if PATH.startswith(path + "/"):
                    candidates.append((len(path), item))
    if not candidates:
        raise SystemExit("No matching ingress in this cluster. No changes made.")
    ing = max(candidates, key=lambda pair: pair[0])[1]
    spec = ing["spec"]
    cls = spec.get("ingressClassName") or ing["metadata"].get("annotations", {}).get(
        "kubernetes.io/ingress.class"
    )
    tls = next(
        (
            t.get("secretName")
            for t in spec.get("tls", [])
            if HOST in t.get("hosts", [])
        ),
        None,
    )
    gateway = json.loads(kubectl("get", "deployment", "merit-gateway", "-o", "json"))
    return cls, tls, gateway["spec"]["template"]["spec"].get("imagePullSecrets", [])


def spin_route(script, *, dry_run):
    subprocess.run(
        ["sh", str(script)], check=True,
        env={**os.environ, "MERIT_RANCHER_CLI": "1", "MERIT_ROUTE_DRY_RUN": str(int(dry_run))},
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--image")
    p.add_argument(
        "--rancher", action="store_true", help="Use rancher kubectl on NERSC Spin"
    )
    p.add_argument("--storage-class")
    p.add_argument("--ingress-class")
    p.add_argument("--tls-secret")
    p.add_argument("--pull-secret")
    p.add_argument(
        "--offline", action="store_true", help="Write Rancher import files only"
    )
    p.add_argument(
        "--install",
        action="store_true",
        help="Create the new resources in the active kubectl context",
    )
    args = p.parse_args()
    if args.rancher:
        KUBECTL[:] = ["rancher", "kubectl"]
    if args.offline and args.install:
        p.error("Use a single deployment mode")
    root = Path(__file__).resolve().parents[1] / "runs"
    root.mkdir(exist_ok=True)
    image = args.image or (root / "commercial-image.txt").read_text().strip()
    cls, tls, pulls = (None, None, []) if args.offline else discover()
    if args.rancher and not pulls:
        pulls = [{"name": "registry-nersc"}]
    resources_list = resources(
        image,
        args.ingress_class or cls,
        args.tls_secret or tls,
        [{"name": args.pull_secret}] if args.pull_secret else pulls,
        args.storage_class,
    )
    files = [("workload", resources_list[:-1])]
    if args.rancher:
        # Spin already owns the public hostname. A separate, public-only
        # ingress is rejected by the cluster's ING-002 admission policy.
        route = Path(__file__).with_name("commercial_route.sh")
        print("After readiness, paste this file in the Rancher cluster shell:", route)
    else:
        files.append(("ingress", resources_list[-1:]))
    for name, items in files:
        dest = root / f"gemini-{name}.yaml"
        dest.write_text("\n---\n".join(json.dumps(r, indent=2) for r in items) + "\n")
        print(dest)
    if not args.install:
        return
    if args.rancher:
        spin_route(route, dry_run=True)
    for r in (resources_list[:-1] if args.rancher else resources_list):
        print(kubectl("create", "--dry-run=server", "-f", "-", value=r))
    if not kubectl("get", "secret", SECRET, "--ignore-not-found", "-o", "name"):
        key = getpass.getpass("Gemini API key (hidden): ").strip()
        if not key:
            raise SystemExit("Missing key")
        # Never put credentials in argv, persistent YAML or last-applied annotations.
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": SECRET, "namespace": NS},
            "stringData": {"GEMINI_API_KEY": key},
        }
        print(kubectl("create", "-f", "-", value=secret))
    for r in resources_list[:-1]:
        print(kubectl("create", "-f", "-", value=r))
    print(kubectl("rollout", "status", "deployment/" + NAME, "--timeout=8m"))
    if args.rancher:
        spin_route(route, dry_run=False)
    else:
        print(kubectl("create", "-f", "-", value=resources_list[-1]))
    print("Verify https://" + HOST + PATH + "/")


if __name__ == "__main__":
    main()
