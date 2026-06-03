#!/usr/bin/env bash
# Roda o modelo e regenera o site (dois passos em um comando).
# Use o venv: source .venv/bin/activate  (ou ajuste PYTHON abaixo)
set -e
PYTHON="${PYTHON:-python}"
echo "==> 1/2  Rodando o modelo de previsão..."
"$PYTHON" prever_copa2026.py
echo ""
echo "==> 2/2  Gerando os dados do site (dados.js)..."
"$PYTHON" gerar_site.py
echo ""
echo "✅ Pronto! Abra index.html no navegador ou publique no GitHub Pages."
