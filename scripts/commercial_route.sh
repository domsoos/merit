# Paste this entire block in the Spin Rancher cluster shell once merit-gemini is Ready.
(
set -eu
merit_kube() {
    if [ "${MERIT_RANCHER_CLI:-0}" = 1 ]; then
        rancher kubectl -n merit-gateway "$@"
    else
        kubectl -n merit-gateway "$@"
    fi
}
# Spin ING-002 requires a generated hostname. Reuse the existing ingress and its TLS.
idx=$(merit_kube get ingress ingress -o go-template='{{range $i, $r := .spec.rules}}{{if eq $r.host "merit-api.lbl.gov"}}{{$i}} {{end}}{{end}}')
idx=${idx% }
case "$idx" in ''|*[!0-9]*) echo 'Expected one merit-api.lbl.gov rule. No changes made.' >&2; exit 1;; esac
snapshot=$(merit_kube get ingress ingress -o "jsonpath={.metadata.resourceVersion}{' '}{.spec.rules[$idx].http.paths[*].path}")
version=${snapshot%% *}
case "$version" in ''|*[!0-9]*) echo 'Invalid ingress version.' >&2; exit 1;; esac
case "$snapshot" in
    *'/api/workspace/v1/gemini'*) echo 'Gemini path already present. Verify the existing route.'; exit 0;;
esac
patch=$(printf '[{"op":"test","path":"/metadata/resourceVersion","value":"%s"},{"op":"test","path":"/spec/rules/%s/host","value":"merit-api.lbl.gov"},{"op":"add","path":"/spec/rules/%s/http/paths/-","value":{"path":"/api/workspace/v1/gemini","pathType":"Prefix","backend":{"service":{"name":"merit-gemini","port":{"number":8765}}}}}]' "$version" "$idx" "$idx")
merit_kube patch ingress ingress --type=json -p "$patch" --dry-run=server
if [ "${MERIT_ROUTE_DRY_RUN:-0}" != 1 ]; then
    merit_kube rollout status deployment/merit-gemini --timeout=120s
    merit_kube get service merit-gemini
    merit_kube patch ingress ingress --type=json -p "$patch"
fi
)
