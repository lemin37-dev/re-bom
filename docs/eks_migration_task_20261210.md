# 작업 지시서: EKS 운영 클러스터 추가 (k3s 는 개발용으로 유지)

작성 2026-12-10. 이 레포의 규칙은 `AGENTS.md` 를 따른다. 이 문서와 다르면 `AGENTS.md` 가 우선이고, 차이를 사용자에게 알린다.
인프라 적용(`terraform apply`, `helm install`, `kubectl apply` 등)은 사람이 한다. AI 도구는 `fmt`·`validate`·`plan` 까지만 하고 적용 명령문을 적어 넘긴다.

## 0. 한 줄 요약

지금의 k3s(EC2 한 대)는 개발용으로 그대로 두고, 운영용 **EKS 클러스터**를 같은 VPC 에 새로 만든다.
노드는 **관리형 노드 그룹**을 **NAT 없는 public 서브넷**에 두고, 진입점은 k3s 와 같은 **Traefik** 을 **내부 NLB** 뒤에 둔다.
CloudFront 는 전환 단계(T4)에서 origin 을 k3s EC2 → 내부 NLB 로 바꾼다.

## 1. 결정 (2026-12-10, lemin)

| 항목 | 결정 | 이유 |
|---|---|---|
| k3s | 개발용으로 유지. 지우지 않는다 | 개발·실험은 싸게, 운영만 EKS |
| 노드 방식 | 관리형 노드 그룹 (AL2023) | 추가 요금 없음, 노드 수 0↔N 으로 켜고 끄기 쉬움, SSM 접속 유지 |
| 노드 크기 | t3.large × 2: 온디맨드 1 + 스팟 1 | VPC CNI 노드당 파드 35개. Airflow·Argo CD·앱을 나눠 싣는다 |
| 나가는 길 | NAT 없음. 노드 전용 public 서브넷 + 공인 IP | NAT Gateway 월 약 $43 절약. 지금 k3s 와 같은 방식 |
| 진입점 | Traefik (Helm) + 내부 NLB (AWS Load Balancer Controller) | k3s 와 Ingress·관리 화면 호스트 규칙을 똑같이 쓴다. 코드 변경 없음 |
| 파드 AWS 권한 | EKS Pod Identity (파드별 역할) | 노드 역할을 모든 파드가 같이 쓰지 않게 한다 |
| 클러스터 이름·버전 | `rebom-eks`, `Stage = prod`, Kubernetes 1.36 (표준 지원 2027-08-02 까지) | 6절 답 |
| kubectl 권한 | `rebom-admin` 클러스터 관리자, `rebom-developer` 클러스터 전체 쓰기(Edit, RBAC·네임스페이스·CRD 제외) | 6절 답 |
| Airflow DAG 실행 위치 | **k3s 가 우선**. k3s 서버가 꺼져 있을 때만 EKS 에서 돈다(대기 방식) | 6절 답. 같은 S3·RDS 에 두 번 쓰지 않게 |
| RDS 전원 | 24시간 켜 둔다(운영 서비스 시간) | 6절 답 |
| 관리 화면 | 공개하지 않음. `kubectl port-forward svc/traefik 8080:80` 후 `*.localhost:8080` | k3s 의 SSM 터널 방식과 주소가 같다. ALB·CloudFront 로 열지 않는다 |

예상 고정비(월): EKS 제어 영역 약 $73 + 내부 NLB 약 $18 + 공인 IP 2개 약 $7 ≈ **$100 + 노드 요금**.
제어 영역은 노드를 0대로 내려도 요금이 나간다. 표준 지원(Standard) 버전만 쓴다(연장 지원은 시간당 $0.60 추가).

### 지켜야 할 기존 원칙

- 관리 화면(Argo CD, Airflow)은 밖에 열지 않는다 (CloudFront origin request policy `AllViewerExceptHostHeader` 유지).
- 비밀값은 Secrets Manager `rebom/*` 에서만 읽는다.
- Helm 차트·컨트롤러 버전은 나온 지 2주 지난 것을 쓴다(기존 `apps/airflow.yaml` 원칙). 2026-12-10 기준:
  - AWS Load Balancer Controller **v3.6.3** (2026-11-13) — IAM 정책도 이 태그의 `docs/install/iam_policy.json`
  - Traefik 차트 **v42.4.1** (2026-11-17)
- k3s 와 EKS 가 같은 매니페스트(`infra/k8s/*`)를 쓴다. 환경 차이는 values·kustomize overlay 로만 나눈다.

## 2. 보안 조건 (A안: public 노드)

노드에 공인 IP 가 있으므로, 설정 실수 하나가 곧 인터넷 노출이다. 아래를 Terraform·매니페스트로 강제한다.

| # | 위험 | 막는 방법 | 넣는 곳 |
|---|---|---|---|
| 1 | LB Controller 가 노드 보안그룹에 인바운드를 자동 추가 (internet-facing·instance 타깃이면 NodePort 가 인터넷에 열림) | Traefik Service 하나만 `LoadBalancer`: `internal` + `target-type: ip` + `allocateLoadBalancerNodePorts: false`. NLB 보안그룹은 CloudFront VPC origin 보안그룹에서만 받음. 다른 Service 는 `ClusterIP` | T2 Traefik values, T4 |
| 2 | 노드 그룹 `remote_access` 에 SSH 키만 주면 22 가 0.0.0.0/0 으로 열림 | `remote_access` 를 쓰지 않는다. 런치 템플릿에 키 없음. 접속은 SSM | T1 |
| 3 | 공인 IP 자동 할당 서브넷에 다른 리소스가 생기면 공인 IP 를 받음 | 기존 public a·c 는 그대로(자동 할당 끔). **EKS 노드 전용 public 서브넷** a·c(10.0.3.0/24, 10.0.4.0/24)를 새로 만들어 거기서만 켠다. ELB 태그를 달지 않는다 | T1 network |
| 4 | 보안그룹 한 겹뿐 | 노드 서브넷 NACL: VPC 안은 허용, 인터넷에서 오는 TCP 22·10250·30000~32767, UDP 30000~32767 거부, 나머지 TCP 1024~65535(응답)·ICMP 허용 | T1 network |
| 4-1 | 위 NACL 이 파드 SNAT 응답을 막을 수 있음 (VPC CNI 기본 `--random-fully` 는 1024~65535 아무 포트나 씀) | VPC CNI `AWS_VPC_K8S_CNI_RANDOMIZESNAT=none`. 원래 포트(32768~60999)를 유지하므로 거부 범위와 겹치지 않는다 | T1 addons |
| 5 | 파드가 IMDS 로 노드 역할 자격 증명을 가져감 | 런치 템플릿 IMDSv2 필수 + hop limit 1. 노드 역할은 EKS 워커·CNI·ECR 받기·SSM 만. 앱 권한은 Pod Identity | T1, T3 |
| 5-1 | hop limit 1 이면 LB Controller 가 IMDS 로 region·VPC 를 못 찾음 | 차트 values 에 `region`·`vpcId` 를 직접 넣는다 | T2 |
| 6 | hostNetwork·hostPort 파드가 노드 공인 IP 에 포트를 엶 | 앱 네임스페이스에 Pod Security Admission `baseline` (enforce). Traefik 은 hostPort 없이 | T2 |
| 7 | 나가는 트래픽 전체 허용 | 이번에는 유지(k3s 와 같음). 필요하면 나중에 443·80·RDS 5432 만 | 보류 |
| 8 | 나가는 IP 가 노드 교체 때마다 바뀜 | 지금 외부 API 는 IP 허용 목록을 쓰지 않아 문제없음. 생기면 NAT+EIP 검토 | — |
| 9 | 인터넷 스캔 | 1·4 를 지키면 응답하는 포트 없음. GuardDuty(EKS 보호)는 선택 | 보류 |
| 10 | EKS API 엔드포인트 | private 접근 켬(노드는 VPC 안으로), public 접근은 IAM 인증(access entry)만. 인증 방식 `API`, 만든 사람 자동 관리자 끔 | T1 |

## 3. 작업 단위 (PR 하나씩, 앞 PR 이 머지된 뒤 다음 브랜치)

### T1 `infra/common-eks-cluster` — 네트워크 + 클러스터 + 노드 그룹

| 파일 | 내용 |
|---|---|
| `infra/terraform/network/` | EKS 노드 전용 public 서브넷 a·c (자동 공인 IP 켬, public 경로표), 그 서브넷 전용 NACL(2절 4번), 출력 `eks_node_subnet_ids` |
| `infra/terraform/eks/` (새 폴더) | 클러스터(제어 영역 ENI 는 private a·c), 관리형 노드 그룹 2개(on-demand, spot), 런치 템플릿(IMDSv2 hop 1, gp3 암호화, 키 없음), 클러스터·노드 IAM 역할, 애드온(vpc-cni·kube-proxy·eks-pod-identity-agent·coredns), access entry(`rebom-admin`), 감사 로그(보관 14일), LB Controller Pod Identity 역할, RDS 5432 허용 규칙(클러스터 보안그룹 → RDS 보안그룹) |
| `docs/eks_migration_task_20261210.md` | 이 문서 |

- 노드 그룹 `desired_size` 는 Terraform 이 덮어쓰지 않는다(`ignore_changes`). 켜고 끄기는 T5 스케줄러가 한다.
- 적용 순서: `network` → `eks`.

### T2 `infra/common-eks-ingress` — Argo CD·LB Controller·Traefik

- Argo CD 를 EKS 에 설치하는 values overlay (k3s 전용 `nodeSelector` 제거, Ingress 는 그대로 `traefik`).
- EKS 용 Argo CD 앱 묶음(`infra/k8s/argocd/apps-eks/`): `aws-load-balancer-controller`(차트 3.6.3, `region`·`vpcId`·`clusterName` 직접), `traefik`(차트 42.4.1, Service: internal NLB·ip 타깃·NodePort 없음), `rebom-web`.
- 앱 네임스페이스 PSA `baseline` 라벨 (k3s 에도 같이 붙어도 무해).
- 관리 화면 접속 스크립트: `scripts/infra/eks-tunnel.ps1`·`.sh` (`aws eks update-kubeconfig` + `kubectl port-forward`).

### T3 `infra/common-eks-pod-roles` — 파드별 권한 + Airflow

- Pod Identity 역할: 수집(ingest), 저장(storage), 태깅(tag-img, tag-jev), 검색 API, Airflow(S3 로그). 지금 k3s 노드 역할 권한(`compute/iam.tf`)을 쪼갠다.
- Airflow values overlay (EKS): `nodeSelector` 를 온디맨드 노드로. 메타 DB 는 **k3s 와 같은 DB** 를 쓴다(DAG 실행 기록·중복 방지를 한 곳에서). DAG 는 k3s 와 같은 브랜치·같은 차트 버전.
- **대기 방식**: EKS 의 scheduler·dag-processor·triggerer 는 평소 replicas 0. k3s 서버가 꺼질 때만 1 로 올리고, 켜지기 전에 0 으로 내린다(T5 스케줄러가 바꿈). 한 메타 DB 에 두 스케줄러가 같이 돌면 태스크가 어느 쪽에서 돌지 정할 수 없다. Argo CD 가 replicas 를 되돌리지 않게 `ignoreDifferences` 를 건다.
- EKS 쪽 api-server(화면)는 늘 떠 있어도 된다(실행은 하지 않음).

### T4 `infra/common-eks-edge` — CloudFront origin 전환

- `infra/terraform/edge`: VPC origin 을 EC2 → 내부 NLB 로. NLB 보안그룹 80 은 `CloudFront-VPCOrigins-Service-SG` 에서만.
- 전환 전까지 k3s 가 계속 서비스한다. 되돌리기는 변수 하나로 EC2 origin 으로.

### T5 `infra/common-eks-power` — 켜고 끄기

- `infra/terraform/scheduler`: EKS 노드 그룹 `desired_size` 0↔N (`eks:UpdateNodegroupConfig`). 실행 중 DAG 확인은 SSM 대신 EKS API 로.
- **RDS 는 24시간 켜 둔다** (6절 답). 스케줄러의 RDS 시작·중지를 뺀다. db.t4g.micro 상시 약 $15/월.
- **Airflow 대기 전환**: k3s 서버를 끄기 전(실행 중 DAG 가 없을 때) EKS Airflow scheduler 를 1 로, k3s 서버를 켜기 전 EKS scheduler 를 0 으로(EKS 쪽 실행 중 DAG 가 끝난 뒤). 순서가 겹치지 않게 한다.

## 4. 확인(각 PR 공통)

- `terraform fmt -check -recursive infra/terraform`, 바뀐 폴더 `terraform init` + `validate` + `plan` (AWS 로그인 필요).
- 매니페스트: `kubectl kustomize infra/k8s/<앱>` 로 렌더링 확인, `helm template` 으로 values 확인.
- `pytest` (파이썬 코드를 바꾼 PR 만).
- PR 본문 '확인한 것'에는 실제로 실행한 명령과 결과만 적는다.

## 5. 끝났을 때 보고할 것

- 바뀐 파일, `plan` 요약(추가·변경·삭제 수), 사람이 실행할 `apply` 명령(폴더 포함).
- 2절 보안 조건 중 이번 PR 에서 강제한 번호.

## 6. 시작 전에 사람에게 확인할 것 (2026-12-10 답 반영: 1절 표)

1. 클러스터 이름·Stage 태그: 기본 `rebom-eks`, `Stage = prod`. 다르게 할지. > 동일하게
2. Kubernetes 버전: 기본 `1.36`. apply 전에 `aws eks describe-cluster-versions --profile rebom --region ap-northeast-2 --query "clusterVersions[?versionStatus=='STANDARD_SUPPORT'].clusterVersion"` 로 표준 지원인지 확인. > 1.36
3. kubectl 을 쓸 사람의 IAM 역할: 기본 `rebom-admin` 만 클러스터 관리자. `rebom-developer` 에 읽기 권한을 줄지. > 둘다 쓰기 권한
4. 운영 전환 뒤 k3s 개발 Airflow 의 DAG 를 멈출지(같은 S3·RDS 에 쓰므로 둘 다 돌면 수집이 두 번 된다). T3 전에 정한다. > airflow dag는 k3s에서 (꺼져있을 때만 eks에서)
5. RDS 전원 스케줄(T5): 운영 서비스 시간에 맞춰 바꿀지, 운영 RDS 를 따로 둘지. > 운영 서비스 시간에 맞추기(24시간)
