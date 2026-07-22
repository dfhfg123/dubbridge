#!/usr/bin/env bash
# Update frontend API base URL and redeploy to Vercel
# Run this after deploy_hf_spaces.sh completes and you have the HF Spaces URL.
#
# Usage: ./scripts/update_frontend_api.sh <HF_SPACES_API_URL>
# Example: ./scripts/update_frontend_api.sh https://youruser-dubbridge-api.hf.space

set -euo pipefail

API_URL="${1:?Usage: $0 <HF_SPACES_API_URL>}"
WEB_DIR="$(cd "$(dirname "$0")/.." && pwd)/web"

echo "=== Updating NEXT_PUBLIC_API_BASE ==="
echo "  New API URL: $API_URL"
echo "  Web dir: $WEB_DIR"

# Update .env.local
echo "NEXT_PUBLIC_API_BASE=$API_URL" > "$WEB_DIR/.env.local"
echo "Updated $WEB_DIR/.env.local ✓"

echo ""
echo "=== Redeploying to Vercel ==="
cd "$WEB_DIR"
vercel deploy --prod

echo ""
echo "✅ Frontend redeployed with new API URL: $API_URL"
