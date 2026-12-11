# AWS Load Balancer Controller 의 권한 (Pod Identity). 컨트롤러 설치는 Argo CD 가 한다(작업 지시서 T2).
# 정책은 컨트롤러 v3.6.3 태그의 docs/install/iam_policy.json 을 그대로 둔 것이다. 컨트롤러를 올리면 같은 태그의 파일로 바꾼다.

resource "aws_iam_role" "load_balancer_controller" {
  name               = "${var.cluster_name}-aws-load-balancer-controller"
  description        = "AWS Load Balancer Controller (Pod Identity, kube-system/aws-load-balancer-controller)"
  assume_role_policy = data.aws_iam_policy_document.pod_identity_trust.json
}

resource "aws_iam_role_policy" "load_balancer_controller" {
  name   = "aws-load-balancer-controller-v3.6.3"
  role   = aws_iam_role.load_balancer_controller.id
  policy = file("${path.module}/policies/aws-load-balancer-controller.json")
}

resource "aws_eks_pod_identity_association" "load_balancer_controller" {
  cluster_name    = aws_eks_cluster.this.name
  namespace       = "kube-system"
  service_account = "aws-load-balancer-controller"
  role_arn        = aws_iam_role.load_balancer_controller.arn

  depends_on = [aws_eks_addon.before_nodes]
}
