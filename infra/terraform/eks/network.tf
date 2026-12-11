# VPC·서브넷은 infra/terraform/network, RDS 는 infra/terraform/database 에서 만든다. 그 상태 파일의 출력을 읽는다.
data "terraform_remote_state" "network" {
  backend = "s3"

  config = {
    bucket  = "rebom-tfstate-559987919299"
    key     = "network/terraform.tfstate"
    region  = "ap-northeast-2"
    profile = var.profile
  }
}

data "terraform_remote_state" "database" {
  backend = "s3"

  config = {
    bucket  = "rebom-tfstate-559987919299"
    key     = "database/terraform.tfstate"
    region  = "ap-northeast-2"
    profile = var.profile
  }
}

locals {
  vpc_id           = data.terraform_remote_state.network.outputs.vpc_id
  private_subnets  = data.terraform_remote_state.network.outputs.private_subnet_ids
  eks_node_subnets = data.terraform_remote_state.network.outputs.eks_node_subnet_ids
  rds_sg_id        = data.terraform_remote_state.database.outputs.security_group_id

  # 제어 영역 ENI 는 인터넷 경로가 없는 프라이빗 a·c 에 둔다.
  control_plane_subnet_ids = [for az in sort(keys(local.private_subnets)) : local.private_subnets[az]]
  # 노드는 공인 IP 가 붙는 노드 전용 서브넷 a·c (NAT 없음, docs/eks_migration_task_20261210.md 2절)
  node_subnet_ids = [for az in sort(keys(local.eks_node_subnets)) : local.eks_node_subnets[az]]
}

# EKS 파드(노드 주 ENI = 클러스터 보안그룹)에서 RDS 5432 로. RDS 보안그룹 자체는 database 폴더가 관리한다.
resource "aws_vpc_security_group_ingress_rule" "rds_from_eks" {
  security_group_id            = local.rds_sg_id
  referenced_security_group_id = aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  description                  = "PostgreSQL from EKS nodes"
}
