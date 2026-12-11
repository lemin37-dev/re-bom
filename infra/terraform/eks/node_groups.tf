# 관리형 노드 그룹 2개: 온디맨드(끊기면 안 되는 파드), 스팟(앱·배치).
# 보안 조건은 docs/eks_migration_task_20261210.md 2절.
#  - 2번: remote_access 를 쓰지 않는다(쓰면 SSH 22 가 0.0.0.0/0 으로 열릴 수 있다). 접속은 SSM.
#  - 5번: IMDSv2 필수 + hop limit 1. 파드가 노드 역할 자격 증명을 가져가지 못한다.
# 런치 템플릿에 보안그룹을 넣지 않는다: EKS 가 클러스터 보안그룹을 붙인다(바깥 인바운드 없음).

resource "aws_launch_template" "node" {
  name_prefix            = "${var.cluster_name}-node-"
  description            = "Re:bom EKS nodes: IMDSv2 hop 1, encrypted gp3, no SSH key"
  update_default_version = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  block_device_mappings {
    device_name = "/dev/xvda" # AL2023 루트

    ebs {
      volume_size           = var.node_volume_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  tag_specifications {
    resource_type = "instance"
    tags          = { Name = "${var.cluster_name}-node" }
  }

  tag_specifications {
    resource_type = "volume"
    tags          = { Name = "${var.cluster_name}-node" }
  }
}

locals {
  node_groups = {
    on-demand = {
      capacity_type  = "ON_DEMAND"
      instance_types = [var.on_demand_instance_type]
      scaling        = var.on_demand_scaling
    }
    spot = {
      capacity_type  = "SPOT"
      instance_types = var.spot_instance_types
      scaling        = var.spot_scaling
    }
  }
}

resource "aws_eks_node_group" "this" {
  for_each = local.node_groups

  cluster_name    = aws_eks_cluster.this.name
  node_group_name = each.key
  node_role_arn   = aws_iam_role.node.arn
  subnet_ids      = local.node_subnet_ids

  ami_type       = "AL2023_x86_64_STANDARD"
  capacity_type  = each.value.capacity_type
  instance_types = each.value.instance_types

  launch_template {
    id      = aws_launch_template.node.id
    version = aws_launch_template.node.latest_version
  }

  scaling_config {
    min_size     = each.value.scaling.min
    desired_size = each.value.scaling.desired
    max_size     = each.value.scaling.max
  }

  update_config {
    max_unavailable = 1
  }

  # 파드를 어디에 둘지 고를 때 쓴다(예: Airflow 는 on-demand).
  labels = {
    "rebom.io/capacity" = each.key
  }

  lifecycle {
    # 노드 수는 스케줄러(작업 지시서 T5)와 사람이 바꾼다. apply 가 되돌리지 않게 한다.
    ignore_changes = [scaling_config[0].desired_size]
  }

  # 노드가 Ready 가 되려면 CNI·kube-proxy 가 먼저 있어야 한다.
  depends_on = [
    aws_iam_role_policy_attachment.node,
    aws_eks_addon.before_nodes,
  ]
}
