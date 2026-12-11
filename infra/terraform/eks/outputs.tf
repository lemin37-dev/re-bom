output "cluster_name" {
  value = aws_eks_cluster.this.name
}

output "cluster_endpoint" {
  value = aws_eks_cluster.this.endpoint
}

output "cluster_security_group_id" {
  description = "노드·파드에 붙는 클러스터 보안그룹. RDS 5432 출처"
  value       = aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
}

output "node_role_arn" {
  value = aws_iam_role.node.arn
}

output "vpc_id" {
  description = "LB Controller 차트 values 의 vpcId (IMDS hop 1 이라 직접 넣는다)"
  value       = local.vpc_id
}

output "load_balancer_controller_role_arn" {
  value = aws_iam_role.load_balancer_controller.arn
}

output "update_kubeconfig" {
  description = "내 PC kubeconfig 에 이 클러스터 추가 (rebom-admin 역할 프로필)"
  value       = "aws eks update-kubeconfig --profile ${var.profile} --region ${var.region} --name ${aws_eks_cluster.this.name} --alias ${aws_eks_cluster.this.name}"
}

output "pod_role_arns" {
  description = "파드별 역할 (서비스 계정에 Pod Identity 로 붙음, pod_roles.tf)"
  value       = { for k, r in aws_iam_role.pod : k => r.arn }
}
