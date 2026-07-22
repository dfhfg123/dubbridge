#!/usr/bin/env bash
# Deploy backend to Hugging Face Spaces
# Prerequisites: HF account + Write token from https://huggingface.co/settings/tokens
#
# Usage: ./scripts/deploy_hf_spaces.sh <HF_TOKEN> [SILICONFLOW_API_KEY]
#
# If SILICONFLOW_API_KEY is not provided, you can set it later in the HF Spaces UI.

set -euo pipefail

HF_TOKEN="${1:?Usage: $0 <HF_TOKEN> [SILICONFLOW_API_KEY]}"
SF_KEY="${2:-}"
HF_USERNAME=$(hf auth whoami 2>/dev/null | head -1 | xargs || echo "")

if [ -z "$HF_USERNAME" ]; then
    echo "Logging in to Hugging Face..."
    hf auth login --token "$HF_TOKEN" --add-to-git-credential
    HF_USERNAME=$(hf auth whoami 2>/dev/null | head -1 | xargs)
fi

echo "Logged in as: $HF_USERNAME"

SPACE_NAME="${HF_USERNAME}/dubbridge-api"
SPACE_URL="https://huggingface.co/spaces/${SPACE_NAME}"

echo ""
echo "=== Creating Space: ${SPACE_NAME} ==="
hf spaces create "$SPACE_NAME" --sdk docker --space-hardware cpu-basic --type space 2>/dev/null || echo "Space may already exist, continuing..."

echo ""
echo "=== Preparing HF remote ==="
git remote remove hf 2>/dev/null || true
git remote add hf "https://huggingface.co/spaces/${SPACE_NAME}"

echo ""
echo "=== Pushing code to HF Spaces ==="
git push hf main --force

echo ""
echo "=== Setting Secrets ==="
if [ -n "$SF_KEY" ]; then
    hf spaces secrets set SILICONFLOW_API_KEY "$SF_KEY" --space "$SPACE_NAME"
    echo "SILICONFLOW_API_KEY set ✓"
else
    echo "⚠️  No SILICONFLOW_API_KEY provided."
    echo "   Set it manually: hf spaces secrets set SILICONFLOW_API_KEY <key> --space ${SPACE_NAME}"
    echo "   Or in the Spaces UI: ${SPACE_URL}/settings"
fi

echo ""
echo "==========================================="
echo "✅ Backend deployed!"
echo ""
echo "  Space URL:  ${SPACE_URL}"
echo "  API URL:    https://${HF_USERNAME}-dubbridge-api.hf.space"
echo ""
echo "  Next step: update frontend NEXT_PUBLIC_API_BASE"
echo "  and redeploy to Vercel."
echo "==========================================="
