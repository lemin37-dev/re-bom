#!/usr/bin/env bash
# 배포 브랜치(deploy/dev 또는 deploy/prod)의 infra/k8s/web·web-eks 를 이번 커밋 기준으로 맞추고,
# 이번에 빌드한 이미지만 sha-<7자리> 태그로 바꿔 커밋·push 한다. Argo CD 가 배포 브랜치를 보고 배포한다.
#   develop 머지 → deploy/dev  (k3s 개발,  기본 태그 develop)
#   main 머지    → deploy/prod (EKS 운영, 기본 태그 main)
# .github/workflows/build-images.yml 의 deploy job 에서만 실행한다.
#
# 환경 변수: SHA(이번 커밋), API_BUILT/WEB_BUILT(true|false), REGISTRY(ECR 주소),
#            DEPLOY_BRANCH(기본 deploy/dev), DEFAULT_TAG(기본 develop)
# 다시 돌려도 결과가 같다: 바뀐 게 없으면 커밋하지 않고, push 가 밀리면 최신 deploy/dev 위에서 다시 한다.
set -euo pipefail

: "${SHA:?}" "${REGISTRY:?}"
API_BUILT="${API_BUILT:-false}"
WEB_BUILT="${WEB_BUILT:-false}"
BRANCH="${DEPLOY_BRANCH:-deploy/dev}"
DEFAULT_TAG="${DEFAULT_TAG:-develop}"
DIR=infra/k8s/web # 이미지 태그는 여기 kustomization.yaml 에만 쓴다
DIRS=(infra/k8s/web infra/k8s/web-eks) # web-eks 는 web 을 쓰는 EKS overlay
STAGE="${BRANCH#deploy/}"
NEW_TAG="sha-${SHA::7}"

command -v kustomize >/dev/null || { echo "kustomize 가 없습니다" >&2; exit 1; }
command -v yq >/dev/null || { echo "yq 가 없습니다" >&2; exit 1; }

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

current_tag() { # $1 = rebom-api | rebom-web. 배포 브랜치에 지금 적힌 sha- 태그 (없으면 DEFAULT_TAG)
  # 브랜치를 처음 만들 때는 소스의 develop 태그가 적혀 있다. deploy/prod 가 :develop 을 받지 않게 sha- 가 아니면 DEFAULT_TAG 로 바꾼다
  local t
  t="$(yq -r ".images[] | select(.name == \"$1\") | .newTag" "$DIR/kustomization.yaml" 2>/dev/null || true)"
  case "$t" in sha-*) ;; *) t="$DEFAULT_TAG" ;; esac
  echo "$t"
}

for attempt in 1 2 3 4; do
  if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null; then
    git fetch --quiet origin "$BRANCH"
    git checkout --quiet -B "$BRANCH" "origin/$BRANCH"
  else
    echo "$BRANCH 가 없어서 이번 커밋에서 만듭니다"
    git checkout --quiet -B "$BRANCH" "$SHA"
  fi

  # 빌드하지 않은 쪽은 배포 브랜치에 있던 태그를 그대로 쓴다
  api_tag="$(current_tag rebom-api)"
  web_tag="$(current_tag rebom-web)"
  [ "$API_BUILT" = true ] && api_tag="$NEW_TAG"
  [ "$WEB_BUILT" = true ] && web_tag="$NEW_TAG"

  # 매니페스트는 이번 커밋의 것으로 (지운 파일도 반영)
  for d in "${DIRS[@]}"; do
    rm -rf "$d"
    if git cat-file -e "$SHA:$d" 2>/dev/null; then git checkout --quiet "$SHA" -- "$d"; fi
  done
  (
    cd "$DIR"
    kustomize edit set image \
      "rebom-api=$REGISTRY/rebom/api:$api_tag" \
      "rebom-web=$REGISTRY/rebom/web:$web_tag"
  )

  git add -A "${DIRS[@]}"
  if git diff --cached --quiet; then
    echo "바뀐 것이 없습니다 (api=$api_tag web=$web_tag)"
    exit 0
  fi
  git commit --quiet -m "deploy($STAGE): api=$api_tag web=$web_tag (${SHA::7})"

  if git push --quiet origin "$BRANCH"; then
    echo "push 완료: api=$api_tag web=$web_tag"
    exit 0
  fi
  echo "push 실패 (다른 실행과 겹침?). 최신 $BRANCH 위에서 다시 합니다 ($attempt/4)" >&2
  sleep $((attempt * 5))
done

echo "$BRANCH push 를 4번 실패했습니다" >&2
exit 1
