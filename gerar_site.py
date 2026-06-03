#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gerar_site.py
=============
Lê os CSVs preenchidos em saida/ e embute os dados em `dados.js`
(objeto JS global `DADOS`), para o app web estático `index.html`
funcionar standalone (file://) e no GitHub Pages, sem backend/CORS.

Uso:
    python gerar_site.py

Pré-requisito: ter rodado antes `python prever_copa2026.py`
(que gera os CSVs em saida/).
"""

import os
import json
from datetime import datetime

import pandas as pd

PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_SAIDA = os.path.join(PASTA, "saida")
ENC = "utf-8-sig"

ARQ_FEATURES = os.path.join(PASTA_SAIDA, "features_jogos_preenchido.csv")
ARQ_METRICAS = os.path.join(PASTA_SAIDA, "metricas_times_preenchido.csv")
SAIDA_JS = os.path.join(PASTA, "dados.js")

# Mapa PT -> ISO-2 (para derivar o emoji da bandeira). Inglaterra/Escócia
# não têm ISO-2 com bandeira própria: usamos o emoji de subdivisão.
PT_ISO2 = {
    'ALEMANHA': 'DE', 'ARABIA SAUDITA': 'SA', 'ARGENTINA': 'AR', 'ARGÉLIA': 'DZ',
    'AUSTRÁLIA': 'AU', 'BRASIL': 'BR', 'BÉLGICA': 'BE', 'BÓSNIA': 'BA',
    'CABO VERDE': 'CV', 'CANADÁ': 'CA', 'CATAR': 'QA', 'COLOMBIA': 'CO', 'CONGO': 'CD',
    'COREIA DO SUL': 'KR', 'COSTA DO MARFIM': 'CI', 'CROÁCIA': 'HR', 'CURAÇAO': 'CW',
    'EGITO': 'EG', 'EQUADOR': 'EC', 'ESPANHA': 'ES', 'ESTADOS UNIDOS': 'US',
    'FRANÇA': 'FR', 'GANA': 'GH', 'HAITI': 'HT', 'HOLANDA': 'NL',
    'IRAQUE': 'IQ', 'IRÃ': 'IR', 'JAPÃO': 'JP', 'JORDÂNIA': 'JO', 'MARROCOS': 'MA', 'MÉXICO': 'MX',
    'NORUEGA': 'NO', 'NOVA ZELÂNDIA': 'NZ', 'PANAMÁ': 'PA', 'PARAGUAI': 'PY', 'PORTUGAL': 'PT',
    'REP. TCHECA': 'CZ', 'SENEGAL': 'SN', 'SUIÇA': 'CH', 'SUÉCIA': 'SE', 'TUNÍSIA': 'TN',
    'TURQUIA': 'TR', 'URUGUAI': 'UY', 'UZBEQUISTÃO': 'UZ', 'ÁFRICA DO SUL': 'ZA', 'ÁUSTRIA': 'AT',
}
# Bandeiras especiais (subdivisões do Reino Unido)
EMOJI_ESPECIAL = {
    'INGLATERRA': '🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f',
    'ESCÓCIA':    '🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f',
}


def emoji_bandeira(time_pt: str) -> str:
    """Deriva o emoji de bandeira a partir do nome PT (ISO-2 -> regional indicators)."""
    if time_pt in EMOJI_ESPECIAL:
        return EMOJI_ESPECIAL[time_pt]
    iso = PT_ISO2.get(time_pt)
    if not iso:
        return "🏳️"
    return "".join(chr(0x1F1E6 + (ord(c) - ord('A'))) for c in iso.upper())


def _num(v, casas=None):
    """Converte para número tratando vazios; retorna None se não for número."""
    if pd.isna(v):
        return None
    try:
        f = float(v)
    except (ValueError, TypeError):
        return None
    if casas is not None:
        f = round(f, casas)
    return int(f) if casas == 0 else f


def main():
    if not (os.path.exists(ARQ_FEATURES) and os.path.exists(ARQ_METRICAS)):
        raise SystemExit(
            "ERRO: CSVs não encontrados em saida/. "
            "Rode antes:  python prever_copa2026.py"
        )

    feats = pd.read_csv(ARQ_FEATURES, encoding=ENC)
    mets = pd.read_csv(ARQ_METRICAS, encoding=ENC)

    # ---- JOGOS ----
    jogos = []
    for r in feats.itertuples(index=False):
        jogos.append({
            "jogo_id": int(r.jogo_id),
            "time_a": r.time_a,
            "time_b": r.time_b,
            "bandeira_a": emoji_bandeira(r.time_a),
            "bandeira_b": emoji_bandeira(r.time_b),
            "score_a": _num(r.score_time_a, 1),
            "score_b": _num(r.score_time_b, 1),
            "prob_a": _num(r.prob_vitoria_a, 1),   # em %
            "prob_e": _num(r.prob_empate, 1),
            "prob_b": _num(r.prob_vitoria_b, 1),
            "placar_a": _num(r.placar_a_estimado, 0),
            "placar_b": _num(r.placar_b_estimado, 0),
            "observacao": r.observacao if not pd.isna(r.observacao) else "",
        })

    # ---- TIMES ----
    times = []
    for r in mets.itertuples(index=False):
        times.append({
            "time": r.time,
            "bandeira": emoji_bandeira(r.time),
            "elo": _num(r.elo_atual, 0),
            "ranking": _num(r.ranking_fifa_atual, 0),
            "score_forca": _num(r.score_forca, 1),
            "aproveitamento": _num(r.aproveitamento_ultimos_2_anos, 3),
            "media_gols_pro": _num(r.media_gols_pro, 2),
            "media_gols_contra": _num(r.media_gols_contra, 2),
            "fase_copa_2022": r.fase_copa_2022 if not pd.isna(r.fase_copa_2022) else "—",
        })

    dados = {
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "JOGOS": jogos,
        "TIMES": times,
    }

    # JSON com acentos preservados (ensure_ascii=False) -> UTF-8
    js = "// Gerado automaticamente por gerar_site.py — NÃO editar à mão.\n"
    js += "const DADOS = " + json.dumps(dados, ensure_ascii=False, indent=2) + ";\n"
    with open(SAIDA_JS, "w", encoding="utf-8") as f:
        f.write(js)

    print(f"OK: {len(jogos)} jogos e {len(times)} times embutidos em {SAIDA_JS}")
    print(f"    gerado_em = {dados['gerado_em']}")
    print("    Abra index.html no navegador (ou publique no GitHub Pages).")


if __name__ == "__main__":
    main()
