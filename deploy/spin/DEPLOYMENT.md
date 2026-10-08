# MERIT Science Gateway — Spin deployment

## Environment

Spin cluster: development
NERSC project: m5216
Namespace: merit-gateway
Workload type: Deployment
Workload name: merit-gateway
Container name: container-0

## Image

registry.nersc.gov/m5216/domsoos/merit-gateway:f6de6b72c1f3

Image pull secret:
registry-nersc

## Container

Port:
8000

Run as UID:
115007

Filesystem group:
112800

Drop capabilities:
ALL

## CFS

Node path:
/global/cfs/cdirs/m5216/merit-gateway

Container path:
/gateway

## Gateway token secret

Source file:
$HOME/.config/merit/gateway-tokens.json

Mount inside container:
/run/secrets/merit-tokens.json

## SFAPI secret

NERSC_SFAPI_CLIENT_ID:
Spin secret/environment variable

SFAPI private key mount:
/run/secrets/sfapi-private-key.pem

## Service

Type:
ClusterIP

Port:
8000

Target port:
8000

## Ingress

Path:
/

Path type:
Prefix

Backend:
merit-gateway:8000
