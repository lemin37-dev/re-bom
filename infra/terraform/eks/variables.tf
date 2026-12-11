variable "account_id" {
  description = "re-bom 작업 계정 ID"
  type        = string
}

variable "region" {
  description = "리전"
  type        = string
  default     = "ap-northeast-2"
}

variable "profile" {
  description = "re-bom 계정에 로그인된 AWS CLI 프로필 이름"
  type        = string
  default     = "rebom"
}

variable "stage" {
  description = "Stage 태그. k3s 는 dev, 이 클러스터는 운영"
  type        = string
  default     = "prod"
}

variable "cluster_name" {
  description = "EKS 클러스터 이름"
  type        = string
  default     = "rebom-eks"
}

variable "kubernetes_version" {
  description = "Kubernetes 버전. 표준 지원(STANDARD_SUPPORT) 버전만 쓴다(README '버전')"
  type        = string
  default     = "1.36"
}

variable "public_access_cidrs" {
  description = "EKS API public 엔드포인트에 들어올 수 있는 대역. 인증은 IAM(access entry)으로 한다"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "admin_role_names" {
  description = "클러스터 관리자(AmazonEKSClusterAdminPolicy)로 등록할 IAM 역할 이름"
  type        = list(string)
  default     = ["rebom-admin"]
}

variable "editor_role_names" {
  description = "클러스터 전체에 쓰기 권한(AmazonEKSEditPolicy)을 줄 IAM 역할 이름. 워크로드·Service·ConfigMap 등은 쓰지만 RBAC·네임스페이스·CRD 는 못 바꾼다"
  type        = list(string)
  default     = ["rebom-developer"]
}

variable "cluster_log_types" {
  description = "CloudWatch 로 보낼 제어 영역 로그 종류"
  type        = list(string)
  default     = ["audit", "authenticator"]
}

variable "cluster_log_retention_days" {
  description = "제어 영역 로그 보관 일수"
  type        = number
  default     = 14
}

variable "node_volume_gb" {
  description = "노드 루트 디스크(gp3, 암호화) 크기. 이미지·모델 캐시가 쌓인다"
  type        = number
  default     = 40
}

variable "on_demand_instance_type" {
  description = "온디맨드 노드 그룹 타입. Airflow·Argo CD 처럼 끊기면 안 되는 파드를 싣는다"
  type        = string
  default     = "t3.large"
}

variable "spot_instance_types" {
  description = "스팟 노드 그룹 후보 타입(여러 개 줄수록 스팟을 잘 받는다). 메모리 8GB 급으로 맞춘다"
  type        = list(string)
  default     = ["t3.large", "t3a.large", "m5.large", "m6i.large"]
}

variable "on_demand_scaling" {
  description = "온디맨드 노드 그룹 크기. desired 는 처음 만들 때만 쓰고 이후엔 스케줄러가 바꾼다"
  type        = object({ min = number, desired = number, max = number })
  default     = { min = 0, desired = 1, max = 2 }
}

variable "spot_scaling" {
  description = "스팟 노드 그룹 크기. desired 는 처음 만들 때만 쓰고 이후엔 스케줄러가 바꾼다"
  type        = object({ min = number, desired = number, max = number })
  default     = { min = 0, desired = 1, max = 2 }
}

variable "addon_versions" {
  description = <<-EOT
    EKS 애드온 버전(고정). 올릴 때는 아래로 후보를 보고 값을 바꾼 뒤 plan 으로 확인한다.
    aws eks describe-addon-versions --addon-name <이름> --kubernetes-version <클러스터 버전> --query "addons[0].addonVersions[].[addonVersion,compatibilities[0].defaultVersion]" --output text
  EOT
  type        = map(string)
  default = {
    vpc-cni                = "v1.22.4-eksbuild.14"
    kube-proxy             = "v1.36.0-eksbuild.65"
    eks-pod-identity-agent = "v1.4.1-eksbuild.3"
    coredns                = "v1.14.7-eksbuild.35"
  }

  validation {
    condition     = alltrue([for k in ["vpc-cni", "kube-proxy", "eks-pod-identity-agent", "coredns"] : contains(keys(var.addon_versions), k)])
    error_message = "addon_versions 에 vpc-cni, kube-proxy, eks-pod-identity-agent, coredns 가 모두 있어야 한다."
  }
}

variable "data_bucket" {
  description = "데이터 버킷 (Bronze·Silver·Gold·Airflow 로그)"
  type        = string
  default     = "rebom-data-559987919299"
}

variable "airflow_log_prefix" {
  description = "운영 Airflow 원격 로그 위치(버킷 안). k3s 의 logs/airflow 와 나눈다"
  type        = string
  default     = "logs/airflow-prod"
}
