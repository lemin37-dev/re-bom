# infra/terraform/eks — 운영 EKS 클러스터

운영용 EKS 클러스터와 관리형 노드 그룹. 개발은 계속 `infra/terraform/compute`(k3s)를 쓴다.
설계와 보안 조건: `docs/eks_migration_task_20261210.md`.

| 리소스 | 내용 |
|---|---|
| `aws_eks_cluster.this` | 제어 영역 ENI 는 프라이빗 a·c. 엔드포인트 private + public(IAM 인증). 인증은 access entry 만(`API`). 표준 지원만(`upgrade_policy`) |
| `aws_cloudwatch_log_group.cluster` | 제어 영역 로그(audit, authenticator) 14일 보관 |
| `aws_launch_template.node` | IMDSv2 필수·hop limit 1, gp3 40GB 암호화, SSH 키 없음, 보안그룹 미지정(클러스터 보안그룹) |
| `aws_eks_node_group.this["on-demand"]` | t3.large, 0~2대(처음 1대). 라벨 `rebom.io/capacity=on-demand` |
| `aws_eks_node_group.this["spot"]` | t3.large·t3a.large·m5.large·m6i.large 스팟, 0~2대(처음 1대). 라벨 `rebom.io/capacity=spot` |
| `aws_eks_addon.*` | vpc-cni(`AWS_VPC_K8S_CNI_RANDOMIZESNAT=none`), kube-proxy, eks-pod-identity-agent, coredns |
| `aws_eks_access_entry.this` | `rebom-admin` 은 클러스터 관리자, `rebom-developer` 는 클러스터 전체 쓰기(Edit: RBAC·네임스페이스·CRD 제외) |
| `aws_iam_role.node` | EKS 워커, CNI, ECR 받기(PullOnly), SSM. 앱 권한은 없다(파드별 역할, 작업 지시서 T3) |
| `aws_iam_role.load_balancer_controller` | LB Controller v3.6.3 정책, Pod Identity(`kube-system/aws-load-balancer-controller`) |
| `aws_vpc_security_group_ingress_rule.rds_from_eks` | 클러스터 보안그룹 → RDS 5432 |

노드는 `infra/terraform/network` 의 EKS 노드 전용 public 서브넷(10.0.3.0/24, 10.0.4.0/24)에 공인 IP 로 뜬다. NAT 는 없다.
바깥에서 들어오는 길은 클러스터 보안그룹(바깥 인바운드 없음)과 그 서브넷 NACL(22·10250·NodePort 거부) 두 겹으로 막는다.

## 실행

`rebom-admin` 역할 프로필로 실행한다(IAM 역할을 만든다). `infra/terraform/network` 를 먼저 apply 한다.

```bash
cd infra/terraform/eks
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

상태 파일: `rebom-tfstate-559987919299` 버킷의 `eks/terraform.tfstate`. 처음 만들 때 15~20분 걸린다.

## 버전

apply 전에 `kubernetes_version` 이 표준 지원인지 확인한다. 연장 지원으로 넘어가면 시간당 $0.60 이 더 붙는다.

```bash
aws eks describe-cluster-versions --profile rebom --region ap-northeast-2 \
  --query "clusterVersions[?versionStatus=='STANDARD_SUPPORT'].clusterVersion"
```

애드온 버전은 `addon_versions` 변수로 고정한다(AWS 가 기본 버전을 올려도 plan 이 흔들리지 않게). 클러스터 버전을 올릴 때는 이 값도 새 버전에 맞는 것으로 같이 바꾼다. 후보는 변수 설명의 `aws eks describe-addon-versions` 명령으로 본다.

## 접속

```bash
aws eks update-kubeconfig --profile rebom --region ap-northeast-2 --name rebom-eks --alias rebom-eks
kubectl --context rebom-eks get nodes
```

노드 셸은 SSM 으로만: `aws ssm start-session --profile rebom --target <인스턴스 ID>`.

## 노드 수

`desired_size` 는 처음 만들 때만 Terraform 이 정하고, 이후 apply 는 건드리지 않는다(`ignore_changes`).
손으로 바꿀 때:

```bash
aws eks update-nodegroup-config --profile rebom --region ap-northeast-2 \
  --cluster-name rebom-eks --nodegroup-name spot --scaling-config desiredSize=0
```

## 비용 (서울, 월)

제어 영역 약 $73(노드를 0대로 내려도 나감), t3.large 온디맨드 약 $75, 스팟 약 $25~35, 공인 IP 2개 약 $7, 로그 소량.
