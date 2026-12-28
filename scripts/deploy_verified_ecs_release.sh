#!/usr/bin/env bash
set -euo pipefail
: "${ECS_CLUSTER:?}" "${ECS_SERVICE:?}" "${TARGET_SHA:?}" "${PUBLIC_BASE_URL:?}" "${ECR_REGISTRY:?}" "${ECR_REPOSITORY:?}"

current_main=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)
test "$current_main" = "$TARGET_SHA"
repository="$ECR_REGISTRY/$ECR_REPOSITORY"
digest=$(aws ecr describe-images --repository-name "$ECR_REPOSITORY" --image-ids "imageTag=$TARGET_SHA" --query 'imageDetails[0].imageDigest' --output text)
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
previous=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" --query 'services[0].taskDefinition' --output text)
[[ "$previous" == arn:aws:ecs:*:task-definition/* ]]
printf 'Rollback task definition: %s\nCandidate: %s@%s\n' "$previous" "$repository" "$digest"

# Keep secrets references and sidecars from the current task. Never print the task JSON.
definition=$(aws ecs describe-task-definition --task-definition "$previous" --output json |
  jq -ce --arg repo "$repository" --arg image "$repository@$digest" '
    def app: .image == $repo or (.image | startswith($repo + ":") or startswith($repo + "@"));
    .taskDefinition
    | del(.taskDefinitionArn,.revision,.status,.requiresAttributes,.compatibilities,.registeredAt,.registeredBy,.deregisteredAt)
    | if ([.containerDefinitions[] | select(app)] | length) != 1 then error("Expected exactly one Harborlight container")
    else .containerDefinitions |= map(if app then .image = $image else . end) end')
target=$(aws ecs register-task-definition --cli-input-json "$definition" --query taskDefinition.taskDefinitionArn --output text)
aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_SERVICE" --task-definition "$target" >/dev/null
rollback_release() {
  printf 'Deployment verification failed. Restoring %s.\n' "$previous" >&2
  aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_SERVICE" --task-definition "$previous" >/dev/null
  aws ecs wait services-stable --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE"
}
trap 'rollback_release' ERR
aws ecs wait services-stable --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE"
curl --fail --silent --show-error --retry 4 "${PUBLIC_BASE_URL%/}/api/health/ready" >/dev/null
running=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" --query 'services[0].taskDefinition' --output text)
test "$running" = "$target"

curl --fail --silent --show-error --retry 4 --header 'Cache-Control: no-cache' "${PUBLIC_BASE_URL%/}/api/auth/me?release=$TARGET_SHA" |
  jq -e --arg expected "$TARGET_SHA" '.build.release_sha == $expected' >/dev/null
expected=$(sha256sum static/app.js | cut -d ' ' -f 1)
actual=$(curl --fail --silent --show-error --retry 4 --header 'Cache-Control: no-cache' "${PUBLIC_BASE_URL%/}/static/app.js?release=$TARGET_SHA" | sha256sum | cut -d ' ' -f 1)
test "$actual" = "$expected"
trap - ERR
printf 'Verified public build %s and app.js against %s\n' "$TARGET_SHA" "$target"
