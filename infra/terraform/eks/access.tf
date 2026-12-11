# 사람의 클러스터 권한. aws-auth ConfigMap 대신 access entry 를 쓴다(cluster.tf authentication_mode = API).
#  - rebom-admin: 클러스터 관리자 (RBAC·CRD·네임스페이스 포함)
#  - rebom-developer: 클러스터 전체 쓰기(Edit). RBAC·네임스페이스·CRD 는 못 바꾼다. 2026-12-10 lemin 결정
locals {
  access_roles = merge(
    { for r in var.editor_role_names : r => "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy" },
    { for r in var.admin_role_names : r => "arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy" },
  )
}

resource "aws_eks_access_entry" "this" {
  for_each = local.access_roles

  cluster_name  = aws_eks_cluster.this.name
  principal_arn = "arn:aws:iam::${var.account_id}:role/${each.key}"
  type          = "STANDARD"
}

resource "aws_eks_access_policy_association" "this" {
  for_each = local.access_roles

  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_eks_access_entry.this[each.key].principal_arn
  policy_arn    = each.value

  access_scope {
    type = "cluster"
  }
}
