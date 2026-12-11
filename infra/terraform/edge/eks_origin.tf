# ── origin 3: 운영 EKS 내부 NLB (VPC origin, T4) ──
# NLB 는 EKS 의 LB Controller 가 Traefik Service 로 만든다(infra/k8s/traefik/values.yaml). 여기서는 이름으로 찾기만 한다.
# NLB 보안그룹은 여기서 만들어 Traefik Service 주석으로 붙인다: 80 은 CloudFront VPC origin 에서만 받는다.
# 만드는 데 10~15분 걸린다. 만들어도 var.web_origin = "k3s" 면 트래픽은 그대로다.

data "aws_lb" "eks_traefik" {
  name = var.eks_nlb_name
}

resource "aws_cloudfront_vpc_origin" "eks" {
  vpc_origin_endpoint_config {
    name                   = "rebom-eks-traefik"
    arn                    = data.aws_lb.eks_traefik.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }

  tags = { Name = "rebom-eks-traefik" }
}

# NLB 앞단 보안그룹. LB Controller 가 이 그룹을 NLB 에 붙이고(Traefik 주석 aws-load-balancer-security-groups),
# NLB → 파드 규칙은 컨트롤러가 백엔드 보안그룹으로 따로 만든다(manage-backend-security-group-rules).
resource "aws_security_group" "eks_nlb" {
  name        = "rebom-eks-traefik-nlb"
  description = "rebom EKS traefik NLB. 80 from CloudFront VPC origin only"
  vpc_id      = local.vpc_id

  tags = { Name = "rebom-eks-traefik-nlb" }
}

resource "aws_vpc_security_group_ingress_rule" "eks_nlb_http_from_cloudfront" {
  security_group_id            = aws_security_group.eks_nlb.id
  referenced_security_group_id = data.aws_security_group.cloudfront_vpc_origin.id
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
  description                  = "Traefik 80 from CloudFront VPC origin only"
}

# NLB 가 파드(Traefik 8000)와 상태 확인으로 나가는 길. VPC 안으로만
resource "aws_vpc_security_group_egress_rule" "eks_nlb_to_vpc" {
  security_group_id = aws_security_group.eks_nlb.id
  cidr_ipv4         = data.aws_vpc.this.cidr_block
  ip_protocol       = "tcp"
  from_port         = 0
  to_port           = 65535
  description       = "to Traefik pods and health checks in VPC"
}

data "aws_vpc" "this" {
  id = local.vpc_id
}
