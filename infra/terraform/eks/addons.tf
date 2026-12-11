# EKS 애드온. 버전은 var.addon_versions 로 고정한다(AWS 가 기본 버전을 올려도 plan 이 바뀌지 않게).
# vpc-cni·kube-proxy·pod identity agent 는 노드보다 먼저(노드가 Ready 가 되려면 필요), coredns 는 노드가 생긴 뒤.

locals {
  addons_before_nodes = {
    vpc-cni = {
      # 2절 4-1번: SNAT 포트를 무작위(1024~65535)로 고르지 않게 한다.
      # 원래 포트(32768~60999)를 유지해야 노드 서브넷 NACL 의 거부 범위(22, 10250, 30000~32767)와 겹치지 않는다.
      configuration_values = jsonencode({
        env = {
          AWS_VPC_K8S_CNI_RANDOMIZESNAT = "none"
        }
      })
    }
    kube-proxy             = { configuration_values = null }
    eks-pod-identity-agent = { configuration_values = null }
  }
}

resource "aws_eks_addon" "before_nodes" {
  for_each = local.addons_before_nodes

  cluster_name                = aws_eks_cluster.this.name
  addon_name                  = each.key
  addon_version               = var.addon_versions[each.key]
  configuration_values        = each.value.configuration_values
  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "OVERWRITE"
}

resource "aws_eks_addon" "coredns" {
  cluster_name                = aws_eks_cluster.this.name
  addon_name                  = "coredns"
  addon_version               = var.addon_versions["coredns"]
  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "OVERWRITE"

  depends_on = [aws_eks_node_group.this]
}
