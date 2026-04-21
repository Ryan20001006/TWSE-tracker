#!/bin/bash
# ─────────────────────────────────────────────
#  台股技術面篩選器  —  Launch Script
# ─────────────────────────────────────────────
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "======================================"
echo "  TWSE Stock Screener"
echo "  http://localhost:5000"
echo "======================================"

# Create virtual environment if it doesn't exist
if [ ! -d "venv" ]; then
  echo "[*] Creating virtual environment..."
  python3 -m venv venv
fi

# Activate venv
source venv/bin/activate

# Install deps if needed
if ! python3 -c "import flask" 2>/dev/null; then
  echo "[*] Installing Python dependencies..."
  pip install -r requirements.txt -q
fi

echo "[*] Starting server..."
python3 app.py
