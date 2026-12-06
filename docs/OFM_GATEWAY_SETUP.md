# OFM Gateway Setup Guide

This guide explains how to set up and use the Our Free Model (OFM) Gateway for free LLM access in SE_Project.

## Overview

The OFM Gateway provides an OpenAI-compatible API endpoint that serves free models including:
- `nvidia/nemotron-3-ultra-550b-a55b:free` (primary model)
- Various other free models from Kilo, OpenRouter, and other providers

## Prerequisites

- Node.js >= 18
- Git (for submodule)
- Docker (for PostgreSQL database)

## Setup Steps

### 1. Initialize Submodule

```bash
cd /home/Trung/Projects/SE_Project
git submodule update --init --recursive
```

### 2. Install Gateway Dependencies

```bash
npm run gateway:install
# or manually:
cd gateway && npm install
```

### 3. Start the Gateway

```bash
# Option 1: Using npm script
npm run gateway:start

# Option 2: Using startup script
./scripts/start_gateway.sh

# Option 3: Manual
cd gateway
mkdir -p ../gateway-data
node packages/standalone/cli.mjs --data-dir ../gateway-data
```

The gateway will start on `http://127.0.0.1:18900` and output:
- API endpoint: `http://127.0.0.1:18900/v1`
- Management UI: `http://127.0.0.1:18900/#login=<token>`
- API Key (forwardKey) saved to `gateway-data/settings.json`

### 4. Configure Environment

Copy `.env.example` to `.env` and update with gateway credentials:

```bash
cp .env.example .env
# Edit .env with the forwardKey from gateway output
```

Required variables:
```bash
GEMINI_API_KEY=ofm-xxxxxxxxxxxxxxxx  # forwardKey from gateway
GEMINI_BASE_URL=http://127.0.0.1:18900/v1
GEMINI_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free

RECOMMENDATION_LLM_ENABLED=true
HUS_RAG_LLM_ENABLED=true
HUS_RAG_LLM_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
HUS_RAG_LLM_BASE_URL=http://127.0.0.1:18900/v1
HUS_RAG_LLM_API_KEY=ofm-xxxxxxxxxxxxxxxx

HUS_LLM_ENABLED=true
HUS_LLM_BASE_URL=http://127.0.0.1:18900/v1
HUS_LLM_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
HUS_LLM_API_KEY=ofm-xxxxxxxxxxxxxxxx
```

### 5. Start the Application

```bash
# Option 1: Run both gateway and app together
npm run dev

# Option 2: Start separately
./scripts/start_gateway.sh  # Terminal 1
./scripts/start_app.sh      # Terminal 2
```

The app will be available at `http://127.0.0.1:8000`

## Verification

Test the LLM integration:

```bash
# Test HUS chat with LLM
curl -X POST http://127.0.0.1:8000/hus/chat \
  -H "Content-Type: application/json" \
  -d '{
    "question": "MAT3507 là môn gì?",
    "major": "computer_science",
    "version": "QD3568-2023",
    "allow_llm_rewrite": true
  }'
```

Expected response includes `"generation_used": true` and `"generation_model": "nvidia/nemotron-3-ultra-550b-a55b:free"`.

## Troubleshooting

### Gateway won't start
- Check if port 18900 is already in use
- Ensure gateway-data/ directory is writable
- Try: `rm -rf gateway-data && npm run gateway:start`

### LLM not working
- Verify `.env` has correct API key and base URL
- Check gateway is running: `curl http://127.0.0.1:18900/v1/models -H "Authorization: Bearer <key>"`
- Check SE_Project logs for LLM errors

### Model not available
- Some models may not be available in free tier
- Check available models: `curl http://127.0.0.1:18900/v1/models -H "Authorization: Bearer <key>"`
- Use Management UI to add more providers (SiliconFlow, Hyperbolic, etc.)

## Architecture

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────────┐
│   SE_Project    │────▶│   OFM Gateway    │────▶│  Free Model Providers │
│   (FastAPI)     │     │  (OpenAI compat) │     │  (Kilo, OpenRouter,   │
│   Port 8000     │     │  Port 18900      │     │   SiliconFlow, etc.)  │
└─────────────────┘     └──────────────────┘     └─────────────────────┘
```

## Updating Gateway

```bash
cd gateway
git pull origin main
npm install
```

Or update submodule:
```bash
cd /home/Trung/Projects/SE_Project
git submodule update --remote gateway
cd gateway && npm install
```
