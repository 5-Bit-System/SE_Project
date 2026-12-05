#!/bin/bash
# Start SE_Project FastAPI application
# Usage: ./scripts/start_app.sh

set -e

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Starting SE_Project..."
echo "Project root: $PROJECT_ROOT"

cd "$PROJECT_ROOT"

# Check if conda env exists
if ! conda env list | grep -q "SE_Project"; then
    echo "Error: Conda environment 'SE_Project' not found"
    exit 1
fi

# Activate conda and run
echo "Activating conda environment..."
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate SE_Project

echo "Starting FastAPI on port 8000..."
echo "API available at http://127.0.0.1:8000"
echo "API docs at http://127.0.0.1:8000/docs"
echo ""
echo "Press Ctrl+C to stop"
echo ""

python -m uvicorn app.main:app --port 8000
