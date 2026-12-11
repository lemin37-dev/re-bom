# 파드별 AWS 권한 (EKS Pod Identity). 작업 지시서 T3.
# k3s 는 노드 역할(infra/terraform/compute/iam.tf) 하나를 모든 파드가 같이 쓴다. 운영 EKS 는 노드 역할에 앱 권한이 없고,
# 서비스 계정(네임스페이스/이름)마다 아래 역할을 붙인다. boto3 는 Pod Identity 자격 증명을 알아서 찾으므로 코드는 그대로다.
#
# 역할 하나 = 서비스 계정 하나. 작업 흐름(dags/)이 파드를 띄우는 서비스 계정 단위로 나눈다.
#   ingest  : rebom-ingest  수집, 임베딩, RDS 동기화, 대화 보관 정리, 출근 요약이 같이 쓴다
#   storage : rebom-storage Silver·Gold 적재
#   tag-img : rebom-tag-img 사진 태깅 (OpenRouter 키는 K8s Secret)
#   tag-jev : rebom-tag-jev 글 태깅 (OpenRouter 키는 K8s Secret)
#   api     : rebom-web/rebom-api 검색 API (RDS 접속 정보만)
#   airflow : airflow 네임스페이스의 스케줄러·DAG 처리기·화면 (원격 로그만)
# 시크릿은 운영 이름만: rebom/prod/<용도>/... (docs/eks_migration_task_20261210.md 시크릿 이름, T3a ⑦).
# 옛 이름 rebom/<용도>/prod/... 는 main 릴리스로 파드가 새 이름을 쓰기 시작할 때까지만 같이 둔다(옮긴 뒤 지운다).

locals {
  prod_db_secret = "rebom/prod/rebom-db"

  pod_roles = {
    ingest = {
      service_accounts = [{ namespace = "rebom-ingest", name = "rebom-ingest" }]
      data_bucket      = true
      glue             = true
      secrets = [
        local.prod_db_secret,
        "rebom/prod/embed/*",  # Gemini·카드 LLM 키
        "rebom/prod/ingest/*", # 수집 실패 Slack 웹훅
        "rebom/prod/alert/*",  # 출근 요약: Airflow API 계정, OpenRouter 관리 키
        # 옛 이름 (T3a ⑦ 옮기는 동안만)
        "rebom/embed/prod/*",
        "rebom/ingest/prod/*",
        "rebom/alert/prod/*",
      ]
    }
    storage = {
      service_accounts = [{ namespace = "rebom-storage", name = "rebom-storage" }]
      data_bucket      = true
      glue             = true
      secrets          = []
    }
    tag-img = {
      service_accounts = [{ namespace = "rebom-tag-img", name = "rebom-tag-img" }]
      data_bucket      = true
      glue             = true
      secrets          = []
    }
    tag-jev = {
      service_accounts = [{ namespace = "rebom-tag-jev", name = "rebom-tag-jev" }]
      data_bucket      = true
      glue             = true
      secrets          = []
    }
    api = {
      service_accounts = [{ namespace = "rebom-web", name = "rebom-api" }]
      data_bucket      = false
      glue             = false
      secrets          = [local.prod_db_secret]
    }
    airflow = {
      # 차트 기본 서비스 계정 이름 (release 이름 airflow). LocalExecutor 라 태스크 로그는 스케줄러가 쓴다
      service_accounts = [
        { namespace = "airflow", name = "airflow-scheduler" },
        { namespace = "airflow", name = "airflow-dag-processor" },
        { namespace = "airflow", name = "airflow-api-server" },
      ]
      data_bucket = false
      glue        = false
      secrets     = []
    }
  }

  pod_role_associations = merge([
    for role, cfg in local.pod_roles : {
      for sa in cfg.service_accounts : "${role}/${sa.namespace}/${sa.name}" => {
        role      = role
        namespace = sa.namespace
        name      = sa.name
      }
    }
  ]...)
}

resource "aws_iam_role" "pod" {
  for_each = local.pod_roles

  name               = "${var.cluster_name}-pod-${each.key}"
  description        = "rebom ${var.stage} pod role ${each.key} (EKS Pod Identity)"
  assume_role_policy = data.aws_iam_policy_document.pod_identity_trust.json
}

data "aws_iam_policy_document" "pod" {
  for_each = local.pod_roles

  # 데이터 버킷 읽기·쓰기 (k3s 노드 역할과 같은 범위)
  dynamic "statement" {
    for_each = each.value.data_bucket ? [1] : []
    content {
      sid       = "DataBucketList"
      actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
      resources = ["arn:aws:s3:::${var.data_bucket}"]
    }
  }
  dynamic "statement" {
    for_each = each.value.data_bucket ? [1] : []
    content {
      sid       = "DataBucketObjects"
      actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      resources = ["arn:aws:s3:::${var.data_bucket}/*"]
    }
  }

  # Iceberg 카탈로그 (Silver·Gold 표). k3s 노드 역할과 같은 동작
  dynamic "statement" {
    for_each = each.value.glue ? [1] : []
    content {
      sid       = "GlueTable"
      actions   = ["glue:GetDatabase", "glue:GetTable", "glue:UpdateTable"]
      resources = ["*"]
    }
  }

  # 시크릿: 끝의 -?????? 는 Secrets Manager 가 붙이는 6자리
  dynamic "statement" {
    for_each = length(each.value.secrets) > 0 ? [1] : []
    content {
      sid     = "ReadProdSecrets"
      actions = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
      resources = [
        for s in each.value.secrets :
        endswith(s, "*") ? "arn:aws:secretsmanager:${var.region}:${var.account_id}:secret:${s}" : "arn:aws:secretsmanager:${var.region}:${var.account_id}:secret:${s}-??????"
      ]
    }
  }

  # Airflow 원격 로그 (운영 전용 위치)
  dynamic "statement" {
    for_each = each.key == "airflow" ? [1] : []
    content {
      sid       = "AirflowLogList"
      actions   = ["s3:ListBucket"]
      resources = ["arn:aws:s3:::${var.data_bucket}"]
      condition {
        test     = "StringLike"
        variable = "s3:prefix"
        values   = ["${var.airflow_log_prefix}/*", var.airflow_log_prefix]
      }
    }
  }
  dynamic "statement" {
    for_each = each.key == "airflow" ? [1] : []
    content {
      sid       = "AirflowLogObjects"
      actions   = ["s3:GetObject", "s3:PutObject"]
      resources = ["arn:aws:s3:::${var.data_bucket}/${var.airflow_log_prefix}/*"]
    }
  }
}

resource "aws_iam_role_policy" "pod" {
  for_each = local.pod_roles

  name   = "${var.cluster_name}-pod-${each.key}"
  role   = aws_iam_role.pod[each.key].id
  policy = data.aws_iam_policy_document.pod[each.key].json
}

resource "aws_eks_pod_identity_association" "pod" {
  for_each = local.pod_role_associations

  cluster_name    = aws_eks_cluster.this.name
  namespace       = each.value.namespace
  service_account = each.value.name
  role_arn        = aws_iam_role.pod[each.value.role].arn

  depends_on = [aws_eks_addon.before_nodes]
}
