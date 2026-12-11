<#
.SYNOPSIS
  시크릿 이름을 rebom/<stage>/<용도>/<이름> 으로 옮긴다 (T3a ⑦). 옛 이름의 값을 새 이름으로 복사만 한다.

.DESCRIPTION
  check : 옛 이름·새 이름이 있는지와, 둘의 값이 같은지(해시)만 본다. 아무것도 바꾸지 않는다 (기본)
  copy  : 새 이름이 없으면 만들고(create-secret), 있으면 값이 다를 때만 새 버전을 넣는다(put-secret-value)

  값은 화면에 내지 않는다. 임시 파일(file://)로 넘기고 바로 지운다. 옛 이름은 지우지 않는다:
  운영(EKS)이 main 릴리스로 새 이름을 쓰기 시작하고 확인한 뒤 사람이 지운다(docs/eks_migration_task_20261210.md T3a ⑦ 표).
  사람이 직접 실행한다 (AGENTS.md 5번).

.EXAMPLE
  .\scripts\infra\copy-stage-secrets.ps1
  .\scripts\infra\copy-stage-secrets.ps1 -Action copy
#>
[CmdletBinding()]
param(
  [ValidateSet("check", "copy")] [string] $Action = "check",
  [string] $Profile = "rebom",
  [string] $Region = "ap-northeast-2"
)
$ErrorActionPreference = "Stop"

# 옛 이름 → 새 이름들. 개발 사본(rebom/dev/...)은 처음엔 운영과 같은 값이다(개발용 키가 생기면 그 값으로 바꾼다)
$Moves = [ordered]@{
  "rebom/embed/prod/gemini_api_key"      = @("rebom/prod/embed/gemini_api_key", "rebom/dev/embed/gemini_api_key")
  "rebom/embed/prod/haiku-5.5"           = @("rebom/prod/embed/haiku-5.5", "rebom/dev/embed/haiku-5.5")
  "rebom/ingest/prod/slack_webhook_url"  = @("rebom/prod/ingest/slack_webhook_url", "rebom/dev/ingest/slack_webhook_url")
  "rebom/alert/prod/airflow_api"         = @("rebom/prod/alert/airflow_api")
  "rebom/alert/prod/openrouter_mgmt_key" = @("rebom/prod/alert/openrouter_mgmt_key")
  "rebom/tag/prod/jev_api_key"           = @("rebom/prod/tag/jev_api_key", "rebom/dev/tag/jev_api_key")
  "rebom/dev/data-go-kr"                 = @("rebom/prod/data-go-kr")
}
$aws = @("--profile", $Profile, "--region", $Region)

function Get-SecretText([string] $Id) {
  $v = aws secretsmanager get-secret-value --secret-id $Id @aws --query SecretString --output text 2>$null
  if ($LASTEXITCODE -ne 0) { return $null }
  return ($v -join "`n")
}

function Get-Hash([string] $Text) {
  if ($null -eq $Text) { return "-" }
  $sha = [System.Security.Cryptography.SHA256]::Create()
  return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text))) -replace "-", "").Substring(0, 12)
}

$rows = @()
foreach ($old in $Moves.Keys) {
  $value = Get-SecretText $old
  if ($null -eq $value) { $rows += [pscustomobject]@{ From = $old; To = "-"; State = "옛 이름 없음" }; continue }
  foreach ($new in $Moves[$old]) {
    $current = Get-SecretText $new
    $state = if ($null -eq $current) { "없음" } elseif ((Get-Hash $current) -eq (Get-Hash $value)) { "같음" } else { "다름" }
    if ($Action -eq "copy" -and $state -ne "같음") {
      if ($state -eq "다름" -and $new -like "rebom/dev/*") {
        $state = "다름(개발 값 유지)"  # 개발용으로 따로 바꾼 값은 덮지 않는다
      } else {
        $tmp = New-TemporaryFile
        try {
          [IO.File]::WriteAllText($tmp, $value)
          if ($state -eq "없음") {
            $stageTag = $new.Split('/')[1]  # rebom/<stage>/... 의 stage. 인자 안에 $(...) 를 쓰면 글자 그대로 넘어간다
            aws secretsmanager create-secret --name $new --secret-string "file://$tmp" @aws `
              --tags "Key=Project,Value=rebom" "Key=Stage,Value=$stageTag" --query Name --output text | Out-Null
          } else {
            aws secretsmanager put-secret-value --secret-id $new --secret-string "file://$tmp" @aws --query VersionId --output text | Out-Null
          }
          if ($LASTEXITCODE -ne 0) { throw "$new 쓰기 실패" }
          $state = "복사함"
        } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
      }
    }
    $rows += [pscustomobject]@{ From = $old; To = $new; State = $state }
  }
  Remove-Variable value
}
$rows | Format-Table -AutoSize
exit 0
