#!/usr/bin/env bash
# 운영 EKS 의 관리 화면(Argo CD 등)과 웹을 내 PC 에서 연다. eks-tunnel.ps1 과 같은 동작 (macOS·Linux·Git Bash 용).
#   scripts/infra/eks-tunnel.sh [--port 8080] [--profile rebom] [--region ap-northeast-2] [--cluster rebom-eks]
# kubectl port-forward: Traefik 80 -> 내 PC 8080. dev-tunnel.sh(k3s) 와 주소가 같다.
#   http://argocd.localhost:8080  Argo CD / http://airflow.localhost:8080  Airflow / http://localhost:8080  웹
set -euo pipefail

PORT=8080; PROFILE=rebom; REGION=ap-northeast-2; CLUSTER=rebom-eks
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --cluster) CLUSTER="$2"; shift 2 ;;
    *) echo "모르는 옵션: $1" >&2; exit 2 ;;
  esac
done

aws eks update-kubeconfig --profile "$PROFILE" --region "$REGION" --name "$CLUSTER" --alias "$CLUSTER" >/dev/null

echo "$CLUSTER traefik 80 -> localhost:$PORT"
echo "  Argo CD : http://argocd.localhost:$PORT"
echo "  Airflow : http://airflow.localhost:$PORT"
echo "  웹      : http://localhost:$PORT"
echo "Ctrl+C 로 끝냅니다."
exec kubectl --context "$CLUSTER" -n traefik port-forward svc/traefik "$PORT:80"
