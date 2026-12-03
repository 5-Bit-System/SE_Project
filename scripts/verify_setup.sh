#!/bin/bash
# Verify OFM Gateway + SE_Project integration
# Usage: ./scripts/verify_setup.sh

set -e

echo "========================================="
echo "OFM Gateway + SE_Project Verification"
echo "========================================="
echo ""

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

check() {
    local name=$1
    local cmd=$2
    echo -n "Checking $name... "
    if eval "$cmd" >/dev/null 2>&1; then
        echo -e "${GREEN}✓${NC}"
        return 0
    else
        echo -e "${RED}✗${NC}"
        return 1
    fi
}

check_output() {
    local name=$1
    local cmd=$2
    local expected=$3
    echo -n "Checking $name... "
    output=$(eval "$cmd" 2>/dev/null || echo "")
    if echo "$output" | grep -q "$expected"; then
        echo -e "${GREEN}✓${NC}"
        return 0
    else
        echo -e "${RED}✗${NC} (expected: $expected)"
        return 1
    fi
}

FAILED=0

# 1. Check submodule
check "Gateway submodule initialized" "[ -f gateway/package.json ]" || FAILED=1

# 2. Check gateway dependencies (npm workspaces puts them in root node_modules)
check "Gateway dependencies installed" "[ -d node_modules ]" || FAILED=1

# 3. Check .env exists
check ".env file exists" "[ -f .env ]" || FAILED=1

# 4. Check .env has gateway config
check_output ".env has GEMINI_API_KEY" "grep 'GEMINI_API_KEY=ofm-' .env" "ofm-" || FAILED=1
check_output ".env has GEMINI_BASE_URL" "grep 'GEMINI_BASE_URL=http://127.0.0.1:18900/v1' .env" "18900" || FAILED=1
check_output ".env has nemotron model" "grep 'nemotron-3-ultra-550b-a55b:free' .env" "nemotron" || FAILED=1

# 5. Check database
check "PostgreSQL container running" "docker ps | grep -q se_hus_db" || FAILED=1

# 6. Check gateway running (if started)
if curl -s http://127.0.0.1:18900/v1/models -H "Authorization: Bearer $(grep 'GEMINI_API_KEY=ofm-' .env | cut -d= -f2)" | grep -q "nemotron" 2>/dev/null; then
    echo -e "Gateway API... ${GREEN}✓${NC}"
else
    echo -e "Gateway API... ${YELLOW}⚠ Not running (start with npm run gateway:start)${NC}"
fi

# 7. Check app running (if started)
if curl -s http://127.0.0.1:8000/hus/config | grep -q "computer_science" 2>/dev/null; then
    echo -e "SE_Project API... ${GREEN}✓${NC}"
else
    echo -e "SE_Project API... ${YELLOW}⚠ Not running (start with ./scripts/start_app.sh)${NC}"
fi

# 8. Full integration test (if both running)
if curl -s http://127.0.0.1:18900/v1/models -H "Authorization: Bearer $(grep 'GEMINI_API_KEY=ofm-' .env | cut -d= -f2)" | grep -q "nemotron" 2>/dev/null && \
   curl -s http://127.0.0.1:8000/hus/config | grep -q "computer_science" 2>/dev/null; then
    echo ""
    echo "Running full integration test..."
    RESULT=$(curl -s -X POST http://127.0.0.1:8000/hus/chat \
      -H "Content-Type: application/json" \
      -d '{"question":"MAT3507 là môn gì?","major":"computer_science","version":"QD3568-2023","allow_llm_rewrite":true}' 2>/dev/null)
    
    # Use python to check nested JSON field
    if echo "$RESULT" | python3 -c "import sys, json; d=json.load(sys.stdin); sys.exit(0 if d.get('generation', {}).get('used') else 1)" 2>/dev/null; then
        MODEL=$(echo "$RESULT" | python3 -c "import sys, json; d=json.load(sys.stdin); print(d.get('generation', {}).get('model', 'unknown'))" 2>/dev/null)
        echo -e "LLM Integration... ${GREEN}✓${NC} (model: $MODEL)"
    else
        echo -e "LLM Integration... ${RED}✗${NC}"
        FAILED=1
    fi
fi

echo ""
echo "========================================="
if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}All checks passed!${NC}"
else
    echo -e "${RED}Some checks failed.${NC}"
fi
echo "========================================="

exit $FAILED
