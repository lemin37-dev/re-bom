# EKS 제어 영역. 노드·애드온은 node_groups.tf, addons.tf.

# 로그 그룹을 먼저 만들어 보관 기간을 정한다(EKS 가 만들게 두면 영구 보관).
resource "aws_cloudwatch_log_group" "cluster" {
  name              = "/aws/eks/${var.cluster_name}/cluster"
  retention_in_days = var.cluster_log_retention_days
}

resource "aws_eks_cluster" "this" {
  name     = var.cluster_name
  version  = var.kubernetes_version
  role_arn = aws_iam_role.cluster.arn

  enabled_cluster_log_types = var.cluster_log_types

  # vpc-cni·kube-proxy·coredns 를 EKS 애드온으로 따로 깐다(addons.tf). 기본 자체 관리 설치는 끈다.
  bootstrap_self_managed_addons = false

  vpc_config {
    subnet_ids = local.control_plane_subnet_ids
    # 노드는 VPC 안 private 엔드포인트로 붙는다. 사람은 public 엔드포인트 + IAM 인증.
    endpoint_private_access = true
    endpoint_public_access  = true
    public_access_cidrs     = var.public_access_cidrs
  }

  # aws-auth ConfigMap 을 쓰지 않고 access entry 로만 권한을 준다.
  # 만든 사람을 자동 관리자로 두지 않는다: 관리자는 access.tf 에 명시한다.
  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = false
  }

  # 표준 지원이 끝나도 연장 지원(시간당 $0.60 추가)으로 넘어가지 않게 한다. 끝나기 전에 버전을 올린다.
  upgrade_policy {
    support_type = "STANDARD"
  }

  depends_on = [
    aws_iam_role_policy_attachment.cluster,
    aws_cloudwatch_log_group.cluster,
  ]
}
