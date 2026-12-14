#!/bin/bash
# AKROH PIM starten op Mac/Linux (dubbelklikbaar op Mac)
cd "$(dirname "$0")"
echo ""
echo "  AKROH PIM wordt gestart..."
echo "  Open straks je browser op:  http://localhost:5000"
echo "  Druk Ctrl+C om te stoppen."
echo ""

if command -v python3 >/dev/null 2>&1; then
    python3 app.py
else
    python app.py
fi
