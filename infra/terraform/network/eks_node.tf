# 운영 EKS 노드 전용 퍼블릭 서브넷과 NACL (docs/eks_migration_task_20261210.md 2절 3·4번).
# NAT 없이 노드 공인 IP 로 인터넷에 나간다. 들어오는 길은 보안그룹과 아래 NACL 두 겹으로 막는다.

resource "aws_subnet" "eks_node" {
  for_each = var.eks_node_subnets

  vpc_id            = aws_vpc.this.id
  cidr_block        = each.value
  availability_zone = "${var.region}${each.key}"

  # 관리형 노드 그룹은 public 서브넷이면 이 값이 true 여야 노드를 만든다. 이 서브넷에는 EKS 노드만 둔다.
  map_public_ip_on_launch = true

  # kubernetes.io/role/elb 를 달지 않는다: LB Controller 가 여기에 인터넷용 로드밸런서를 만들지 못하게.
  tags = {
    Name = "rebom-eks-node-${each.key}"
    Tier = "eks-node"
  }
}

resource "aws_route_table_association" "eks_node" {
  for_each = aws_subnet.eks_node

  subnet_id      = each.value.id
  route_table_id = aws_route_table.public.id
}

# NACL 은 상태를 기억하지 않으므로 응답 트래픽(TCP 1024~65535)을 따로 허용한다.
# 거부 범위(22, 10250, 30000~32767)는 리눅스가 나가는 연결에 쓰는 32768~60999 와 겹치지 않는다.
# 파드 SNAT 가 이 범위 밖 포트를 쓰지 않도록 VPC CNI 에서 RANDOMIZESNAT=none 으로 둔다(infra/terraform/eks/addons.tf).
resource "aws_network_acl" "eks_node" {
  vpc_id     = aws_vpc.this.id
  subnet_ids = [for s in aws_subnet.eks_node : s.id]

  tags = { Name = "rebom-eks-node" }
}

locals {
  eks_node_nacl_ingress = [
    # VPC 안(제어 영역, NLB, RDS, 다른 노드, CloudFront VPC origin)은 모두 허용
    { rule = 100, action = "allow", protocol = "-1", cidr = var.vpc_cidr, from = 0, to = 0 },
    # 인터넷에서 오는 SSH, kubelet, NodePort 는 거부
    { rule = 110, action = "deny", protocol = "tcp", cidr = "0.0.0.0/0", from = 22, to = 22 },
    { rule = 120, action = "deny", protocol = "tcp", cidr = "0.0.0.0/0", from = 10250, to = 10250 },
    { rule = 130, action = "deny", protocol = "tcp", cidr = "0.0.0.0/0", from = 30000, to = 32767 },
    { rule = 140, action = "deny", protocol = "udp", cidr = "0.0.0.0/0", from = 30000, to = 32767 },
    # 노드가 연 연결의 응답 (공공데이터 API, Gemini, ECR, EKS API 등)
    { rule = 200, action = "allow", protocol = "tcp", cidr = "0.0.0.0/0", from = 1024, to = 65535 },
  ]
}

resource "aws_network_acl_rule" "eks_node_ingress" {
  for_each = { for r in local.eks_node_nacl_ingress : tostring(r.rule) => r }

  network_acl_id = aws_network_acl.eks_node.id
  egress         = false
  rule_number    = each.value.rule
  rule_action    = each.value.action
  protocol       = each.value.protocol
  cidr_block     = each.value.cidr
  from_port      = each.value.from
  to_port        = each.value.to
}

# 경로 MTU 확인용 ICMP (fragmentation needed). 막으면 큰 응답이 멈출 수 있다.
resource "aws_network_acl_rule" "eks_node_ingress_icmp" {
  network_acl_id = aws_network_acl.eks_node.id
  egress         = false
  rule_number    = 210
  rule_action    = "allow"
  protocol       = "icmp"
  cidr_block     = "0.0.0.0/0"
  icmp_type      = 3
  icmp_code      = -1
}

# 나가는 방향은 막지 않는다(2절 7번, k3s 와 같음). 막는 건 보안그룹에서 한다.
resource "aws_network_acl_rule" "eks_node_egress" {
  network_acl_id = aws_network_acl.eks_node.id
  egress         = true
  rule_number    = 100
  rule_action    = "allow"
  protocol       = "-1"
  cidr_block     = "0.0.0.0/0"
  from_port      = 0
  to_port        = 0
}
