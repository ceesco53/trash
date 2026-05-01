#!/usr/bin/env bash
set -euo pipefail

IMAGE="ghcr.io/ceesco53/trash"
TAG="${1:-latest}"
NAMESPACE="trash"
DEPLOYMENT="trash"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="$SCRIPT_DIR/k8s"

usage() {
  echo "Usage: $0 [tag]"
  echo "  tag     Docker image tag (default: latest)"
  echo ""
  echo "Examples:"
  echo "  $0              # build + push :latest, apply all manifests"
  echo "  $0 v1.2.3       # build + push :v1.2.3, update deployment image"
  exit 1
}

[[ "${1:-}" == "-h" || "${1:-}" == "--help" ]] && usage

# Load .env
ENV_FILE="$SCRIPT_DIR/.env"
if [[ -f "$ENV_FILE" ]]; then
  set -a; source "$ENV_FILE"; set +a
else
  echo "ERROR: .env file not found at $ENV_FILE" >&2
  echo "Copy .env.example to .env and fill in your values." >&2
  exit 1
fi

required_vars=(CRAVEN_ADDRESS INGRESS TWILIO_ACCOUNT_SID TWILIO_AUTH_TOKEN TWILIO_FROM_NUMBER)
missing=()
for v in "${required_vars[@]}"; do
  [[ -z "${!v:-}" ]] && missing+=("$v")
done
if [[ ${#missing[@]} -gt 0 ]]; then
  echo "ERROR: missing required .env vars: ${missing[*]}" >&2
  exit 1
fi

# Verify required tools
for cmd in docker kubectl envsubst; do
  if ! command -v "$cmd" &>/dev/null; then
    echo "ERROR: $cmd not found in PATH" >&2
    exit 1
  fi
done

echo "==> Building image $IMAGE:$TAG"
docker build -t "$IMAGE:$TAG" "$SCRIPT_DIR"

# Also tag as latest if a specific version was given
if [[ "$TAG" != "latest" ]]; then
  docker tag "$IMAGE:$TAG" "$IMAGE:latest"
fi

echo "==> Pushing $IMAGE:$TAG"
docker push "$IMAGE:$TAG"
if [[ "$TAG" != "latest" ]]; then
  echo "==> Pushing $IMAGE:latest"
  docker push "$IMAGE:latest"
fi

echo "==> Applying k8s manifests"
kubectl apply -f "$K8S_DIR/namespace.yaml"

echo "==> Upserting secret trash-notify"
kubectl -n "$NAMESPACE" create secret generic trash-notify \
  --from-literal=twilio_sid="$TWILIO_ACCOUNT_SID" \
  --from-literal=twilio_token="$TWILIO_AUTH_TOKEN" \
  --from-literal=twilio_from="$TWILIO_FROM_NUMBER" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -f "$K8S_DIR/pvc.yaml"
envsubst '${CRAVEN_ADDRESS},${INGRESS}' < "$K8S_DIR/deployment.yaml" | kubectl apply -f -
kubectl apply -f "$K8S_DIR/service.yaml"
envsubst '${INGRESS}' < "$K8S_DIR/ingress.yaml" | kubectl apply -f -

# If a specific tag was given, update the deployment image to use it
if [[ "$TAG" != "latest" ]]; then
  echo "==> Pinning deployment to $IMAGE:$TAG"
  kubectl -n "$NAMESPACE" set image "deployment/$DEPLOYMENT" "$DEPLOYMENT=$IMAGE:$TAG"
fi

echo "==> Waiting for rollout to complete"
kubectl -n "$NAMESPACE" rollout status "deployment/$DEPLOYMENT" --timeout=120s

echo ""
echo "==> Deploy complete"
kubectl -n "$NAMESPACE" get pods -l app="$DEPLOYMENT"
