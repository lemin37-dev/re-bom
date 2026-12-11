<#
.SYNOPSIS
  운영 EKS 의 관리 화면(Argo CD 등)과 웹을 내 PC 에서 연다. kubectl port-forward: Traefik 80 -> 내 PC 8080.

.DESCRIPTION
  dev-tunnel.ps1(k3s) 과 주소가 같다. 켜 둔 동안 브라우저에서:
    http://argocd.localhost:8080    Argo CD
    http://airflow.localhost:8080   Airflow (T3 뒤)
    http://localhost:8080           웹 화면 (/api/... 는 검색 API)
  처음에 aws eks update-kubeconfig 로 context rebom-eks 를 만든다(이미 있으면 갱신). Ctrl+C 로 끝낸다.
  관리 화면은 밖에 열지 않는다 (docs/eks_migration_task_20261210.md 1절).

.EXAMPLE
  .\scripts\infra\eks-tunnel.ps1
  .\scripts\infra\eks-tunnel.ps1 -LocalPort 18080
#>
[CmdletBinding()]
param(
  [int]$LocalPort = 8080,
  [string]$Profile = "rebom",
  [string]$Region = "ap-northeast-2",
  [string]$Cluster = "rebom-eks"
)

$ErrorActionPreference = "Stop"

$out = (& aws eks update-kubeconfig --profile $Profile --region $Region --name $Cluster --alias $Cluster 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { throw "kubeconfig 를 만들지 못했습니다: $out (AWS 로그인 확인: aws login --profile rebom-login)" }

Write-Host "$Cluster traefik 80 -> localhost:$LocalPort"
Write-Host "  Argo CD : http://argocd.localhost:$LocalPort"
Write-Host "  Airflow : http://airflow.localhost:$LocalPort"
Write-Host "  웹      : http://localhost:$LocalPort"
Write-Host "Ctrl+C 로 끝냅니다."

& kubectl --context $Cluster -n traefik port-forward svc/traefik "${LocalPort}:80"
