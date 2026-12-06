#!/bin/bash
# Start OFM Gateway standalone service
# Usage: ./scripts/start_gateway.sh

set -e

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GATEWAY_DIR="$PROJECT_ROOT/gateway"
DATA_DIR="$PROJECT_ROOT/gateway-data"

echo "Starting OFM Gateway..."
echo "Gateway dir: $GATEWAY_DIR"
echo "Data dir: $DATA_DIR"

# Initialize submodule if needed
if [ ! -f "$GATEWAY_DIR/package.json" ]; then
    echo "Initializing submodule..."
    cd "$PROJECT_ROOT"
    git submodule update --init --recursive
fi

# Install dependencies
echo "Installing gateway dependencies..."
cd "$GATEWAY_DIR"
npm install

# Create data directory
mkdir -p "$DATA_DIR"

# Start gateway
echo "Starting gateway on port 18900..."
echo "Management UI will be available at http://127.0.0.1:18900"
echo "API endpoint: http://127.0.0.1:18900/v1"
echo ""
echo "Press Ctrl+C to stop"
echo ""

node packages/standalone/cli.mjs --data-dir "$DATA_DIR"
