#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prever_copa2026.py
==================
Pipeline reproduzível que estima o resultado dos 72 jogos da fase de grupos
da Copa do Mundo 2026 para um bolão.

Fonte de dados: dataset público martj42/international_results (results.csv),
com >49 mil partidas internacionais, atualizado até 02/06/2026.

O algoritmo:
  1. Carrega/baixa results.csv (cache local p/ reprodutibilidade) e limpa.
  2. Calcula o Elo (World Football Elo Ratings) de cada seleção rodando todas
     as partidas em ordem cronológica.
  3. Métricas dos últimos 2 anos (janela de 24 meses).
  4. Métricas da Copa 2022 (Qatar).
  5. score_forca: combinação z-score (Elo 0.55 + aproveitamento 0.25 +
     saldo/jogo 0.20) reescalada 0..100.
  6. Modelo por partida: probabilidades via Elo (com p_empate calibrado do
     próprio histórico) + placar via Poisson independente, condicionado ao
     resultado mais provável (coerência placar <-> resultado).
  7. Escreve os CSVs preenchidos em saida/ e imprime os logs.

Uso:
    python prever_copa2026.py

Saídas (pasta saida/):
    metricas_times_preenchido.csv
    features_jogos_preenchido.csv
    jogos_pdf_bolao_preenchido.csv
    previsoes_resumo.csv
"""

import os
import sys
import math
import urllib.request
from datetime import timedelta

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import poisson

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #
PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_SAIDA = os.path.join(PASTA, "saida")

URL_RESULTS = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"
CACHE_RESULTS = os.path.join(PASTA, "results.csv")

ARQ_JOGOS = os.path.join(PASTA, "jogos_pdf_bolao.csv")
ARQ_TIMES = os.path.join(PASTA, "times_pdf_bolao.csv")
ARQ_METRICAS = os.path.join(PASTA, "metricas_times_para_preencher.csv")
ARQ_FEATURES = os.path.join(PASTA, "features_jogos_modelo.csv")

ENC = "utf-8-sig"  # UTF-8 com BOM (igual aos arquivos de entrada)

# Pesos do score de força
PESO_ELO = 0.55
PESO_APROV = 0.25
PESO_SALDO = 0.20

# Parâmetros do Elo
ELO_INICIAL = 1500.0
VANTAGEM_CASA_HIST = 100.0   # histórico (mandante, neutral == FALSE)
VANTAGEM_CASA_2026 = 65.0    # anfitriões da Copa 2026

# Anfitriões da Copa 2026 (nomes em PT, como nos CSVs)
ANFITRIOES_2026 = {"ESTADOS UNIDOS", "MÉXICO", "CANADÁ"}

# Mapeamento PT -> EN (validado: todos os 48 batem em results.csv)
MAPA_PT_EN = {
    'ALEMANHA': 'Germany', 'ARABIA SAUDITA': 'Saudi Arabia', 'ARGENTINA': 'Argentina', 'ARGÉLIA': 'Algeria',
    'AUSTRÁLIA': 'Australia', 'BRASIL': 'Brazil', 'BÉLGICA': 'Belgium', 'BÓSNIA': 'Bosnia and Herzegovina',
    'CABO VERDE': 'Cape Verde', 'CANADÁ': 'Canada', 'CATAR': 'Qatar', 'COLOMBIA': 'Colombia', 'CONGO': 'DR Congo',
    'COREIA DO SUL': 'South Korea', 'COSTA DO MARFIM': 'Ivory Coast', 'CROÁCIA': 'Croatia', 'CURAÇAO': 'Curaçao',
    'EGITO': 'Egypt', 'EQUADOR': 'Ecuador', 'ESCÓCIA': 'Scotland', 'ESPANHA': 'Spain', 'ESTADOS UNIDOS': 'United States',
    'FRANÇA': 'France', 'GANA': 'Ghana', 'HAITI': 'Haiti', 'HOLANDA': 'Netherlands', 'INGLATERRA': 'England',
    'IRAQUE': 'Iraq', 'IRÃ': 'Iran', 'JAPÃO': 'Japan', 'JORDÂNIA': 'Jordan', 'MARROCOS': 'Morocco', 'MÉXICO': 'Mexico',
    'NORUEGA': 'Norway', 'NOVA ZELÂNDIA': 'New Zealand', 'PANAMÁ': 'Panama', 'PARAGUAI': 'Paraguay', 'PORTUGAL': 'Portugal',
    'REP. TCHECA': 'Czech Republic', 'SENEGAL': 'Senegal', 'SUIÇA': 'Switzerland', 'SUÉCIA': 'Sweden', 'TUNÍSIA': 'Tunisia',
    'TURQUIA': 'Turkey', 'URUGUAI': 'Uruguay', 'UZBEQUISTÃO': 'Uzbekistan', 'ÁFRICA DO SUL': 'South Africa', 'ÁUSTRIA': 'Austria',
}

MAX_GOLS = 6  # grade da matriz de placares Poisson (0..6)


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def log(msg=""):
    print(msg, flush=True)


def titulo(msg):
    log("\n" + "=" * 72)
    log(msg)
    log("=" * 72)


def k_factor(tournament: str) -> float:
    """K (importância) pelo nome do torneio, conforme World Football Elo."""
    if not isinstance(tournament, str):
        return 30.0
    t = tournament.strip()
    tl = t.lower()
    # Eliminatórias / qualificatórios continentais -> 40
    if "qualification" in tl or "qualifying" in tl:
        return 40.0
    # Copa do Mundo (fase final)
    if t == "FIFA World Cup":
        return 60.0
    # Nations League e Copa das Confederações -> 40
    if "nations league" in tl or "confederations cup" in tl:
        return 40.0
    # Finais continentais -> 50
    finais_continentais = {
        "UEFA Euro", "Copa América", "African Cup of Nations", "AFC Asian Cup",
        "Gold Cup", "CONCACAF Championship", "Oceania Nations Cup", "Arab Cup",
        "Gulf Cup", "AFF Championship",
    }
    if t in finais_continentais:
        return 50.0
    # Amistosos
    if t == "Friendly":
        return 20.0
    # Demais torneios oficiais (ou não mapeados)
    return 30.0


def g_index(saldo: int) -> float:
    """Índice de saldo de gols G do Elo."""
    s = abs(saldo)
    if s <= 1:
        return 1.0
    if s == 2:
        return 1.5
    return (11.0 + s) / 8.0


# --------------------------------------------------------------------------- #
# Etapa 1 — Carregar e limpar
# --------------------------------------------------------------------------- #
def carregar_results() -> pd.DataFrame:
    titulo("ETAPA 1 — Carregar e limpar results.csv")
    if os.path.exists(CACHE_RESULTS):
        log(f"Usando cache local: {CACHE_RESULTS}")
    else:
        log(f"Baixando dataset de {URL_RESULTS} ...")
        urllib.request.urlretrieve(URL_RESULTS, CACHE_RESULTS)
        log(f"Salvo em cache: {CACHE_RESULTS}")

    df = pd.read_csv(CACHE_RESULTS)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    log(f"Partidas no dataset: {len(df)}  | período: "
        f"{df['date'].min().date()} a {df['date'].max().date()}")

    # Apenas partidas com placar (descarta jogos futuros NA)
    jogadas = df.dropna(subset=["home_score", "away_score"]).copy()
    jogadas["home_score"] = jogadas["home_score"].astype(int)
    jogadas["away_score"] = jogadas["away_score"].astype(int)
    # neutral pode vir como string "TRUE"/"FALSE" ou bool
    jogadas["neutral"] = jogadas["neutral"].apply(
        lambda v: str(v).strip().upper() == "TRUE"
    )
    log(f"Partidas COM placar (usadas em Elo/estatísticas): {len(jogadas)}")
    return jogadas


def carregar_bolao():
    """Carrega CSVs do bolão e valida nomes contra o mapa e contra results.csv."""
    jogos = pd.read_csv(ARQ_JOGOS, encoding=ENC)
    times = pd.read_csv(ARQ_TIMES, encoding=ENC)
    metricas = pd.read_csv(ARQ_METRICAS, encoding=ENC)
    features = pd.read_csv(ARQ_FEATURES, encoding=ENC)
    return jogos, times, metricas, features


def validar_nomes(times: pd.DataFrame, jogos: pd.DataFrame, jogadas: pd.DataFrame):
    titulo("Validação dos nomes (PT -> EN) e cobertura em results.csv")
    nomes_csv = set(times["time"]) | set(jogos["time_a"]) | set(jogos["time_b"])
    faltando_mapa = sorted(n for n in nomes_csv if n not in MAPA_PT_EN)
    if faltando_mapa:
        log("ERRO: times sem entrada no MAPA_PT_EN:")
        for n in faltando_mapa:
            log(f"  - {n}")
        sys.exit(1)

    times_base = set(jogadas["home_team"]) | set(jogadas["away_team"])
    faltando_base = sorted(
        f"{pt} -> {en}" for pt, en in MAPA_PT_EN.items() if en not in times_base
    )
    if faltando_base:
        log("ERRO: alvos (EN) ausentes em results.csv:")
        for n in faltando_base:
            log(f"  - {n}")
        sys.exit(1)

    log(f"OK: {len(nomes_csv)} times do bolão mapeados e presentes em results.csv.")


# --------------------------------------------------------------------------- #
# Etapa 2 — Elo
# --------------------------------------------------------------------------- #
def calcular_elo(jogadas: pd.DataFrame):
    """
    Roda o Elo cronologicamente (todos começam em 1500).
    Retorna:
      elo: dict {time_en: rating_final}
      hist_dr: lista de |dr| pré-jogo (com vantagem de casa)
      hist_draw: lista 0/1 indicando empate  (para calibrar p_empate)
    """
    titulo("ETAPA 2 — Cálculo do Elo (World Football Elo Ratings)")
    elo = {}
    hist_dr = []
    hist_draw = []

    for row in jogadas.itertuples(index=False):
        h, a = row.home_team, row.away_team
        rh = elo.get(h, ELO_INICIAL)
        ra = elo.get(a, ELO_INICIAL)

        vantagem = 0.0 if row.neutral else VANTAGEM_CASA_HIST
        dr = (rh + vantagem) - ra
        we_h = 1.0 / (10 ** (-dr / 400.0) + 1.0)

        hs, as_ = row.home_score, row.away_score
        if hs > as_:
            w_h = 1.0
        elif hs == as_:
            w_h = 0.5
        else:
            w_h = 0.0

        saldo = hs - as_
        k = k_factor(row.tournament)
        g = g_index(saldo)

        delta = k * g * (w_h - we_h)
        elo[h] = rh + delta
        elo[a] = ra - delta

        # registro para calibrar curva de empate
        hist_dr.append(abs(dr))
        hist_draw.append(1 if hs == as_ else 0)

    # Top-10 do Elo (entre todos os times)
    top = sorted(elo.items(), key=lambda kv: kv[1], reverse=True)[:10]
    log("Top-10 Elo (todas as seleções da base):")
    for i, (t, r) in enumerate(top, 1):
        log(f"  {i:>2}. {t:<22} {r:7.1f}")

    return elo, np.array(hist_dr), np.array(hist_draw)


# --------------------------------------------------------------------------- #
# Etapa 3 — Métricas últimos 2 anos
# --------------------------------------------------------------------------- #
def metricas_2anos(jogadas: pd.DataFrame):
    titulo("ETAPA 3 — Métricas dos últimos 2 anos (janela de 24 meses)")
    data_max = jogadas["date"].max()
    inicio = data_max - timedelta(days=365 * 2)
    log(f"Janela: {inicio.date()} a {data_max.date()}")
    recente = jogadas[jogadas["date"] >= inicio]

    # média global de gols por time por jogo (para Poisson)
    media_global = (recente["home_score"].sum() + recente["away_score"].sum()) / (2 * len(recente))
    log(f"Média global de gols por time por jogo (janela recente): {media_global:.4f}")

    stats = {}  # time_en -> dict
    for en in set(MAPA_PT_EN.values()):
        m_home = recente[recente["home_team"] == en]
        m_away = recente[recente["away_team"] == en]
        jogos = len(m_home) + len(m_away)

        gp = m_home["home_score"].sum() + m_away["away_score"].sum()
        gc = m_home["away_score"].sum() + m_away["home_score"].sum()

        v = ((m_home["home_score"] > m_home["away_score"]).sum()
             + (m_away["away_score"] > m_away["home_score"]).sum())
        e = ((m_home["home_score"] == m_home["away_score"]).sum()
             + (m_away["away_score"] == m_away["home_score"]).sum())
        d = jogos - v - e

        pontos = 3 * v + e
        aprov = pontos / (3 * jogos) if jogos else 0.0
        mgp = gp / jogos if jogos else 0.0
        mgc = gc / jogos if jogos else 0.0
        saldo = gp - gc
        saldo_por_jogo = saldo / jogos if jogos else 0.0

        stats[en] = dict(
            jogos=jogos, vitorias=int(v), empates=int(e), derrotas=int(d),
            gols_pro=int(gp), gols_contra=int(gc), saldo=int(saldo),
            aproveitamento=aprov, media_gols_pro=mgp, media_gols_contra=mgc,
            saldo_por_jogo=saldo_por_jogo,
        )
    return stats, float(media_global)


# --------------------------------------------------------------------------- #
# Etapa 4 — Copa 2022
# --------------------------------------------------------------------------- #
def _fase_por_jogos(n: int) -> str:
    return {
        0: "Não participou",
        3: "Fase de grupos",
        4: "Oitavas",
        5: "Quartas",
        6: "Semifinal",
    }.get(n, "Final" if n >= 7 else "Fase de grupos")


def metricas_copa2022(jogadas: pd.DataFrame):
    titulo("ETAPA 4 — Métricas da Copa 2022 (Qatar)")
    wc = jogadas[(jogadas["tournament"] == "FIFA World Cup")
                 & (jogadas["date"].dt.year == 2022)].copy()
    log(f"Partidas da Copa 2022 encontradas: {len(wc)}")

    stats = {}
    for en in set(MAPA_PT_EN.values()):
        m_home = wc[wc["home_team"] == en]
        m_away = wc[wc["away_team"] == en]
        jogos = len(m_home) + len(m_away)
        if jogos == 0:
            stats[en] = dict(jogos=0, vitorias=0, empates=0, derrotas=0,
                             gols_pro=0, gols_contra=0, saldo=0,
                             fase="Não participou")
            continue
        gp = int(m_home["home_score"].sum() + m_away["away_score"].sum())
        gc = int(m_home["away_score"].sum() + m_away["home_score"].sum())
        v = int((m_home["home_score"] > m_home["away_score"]).sum()
                + (m_away["away_score"] > m_away["home_score"]).sum())
        e = int((m_home["home_score"] == m_home["away_score"]).sum()
                + (m_away["away_score"] == m_away["home_score"]).sum())
        d = jogos - v - e
        stats[en] = dict(jogos=jogos, vitorias=v, empates=e, derrotas=d,
                         gols_pro=gp, gols_contra=gc, saldo=gp - gc,
                         fase=_fase_por_jogos(jogos))
    return stats


# --------------------------------------------------------------------------- #
# Etapa 5 — Score de força
# --------------------------------------------------------------------------- #
def _zscore(arr):
    arr = np.asarray(arr, dtype=float)
    mu, sd = arr.mean(), arr.std()
    return (arr - mu) / sd if sd > 0 else np.zeros_like(arr)


def calcular_score_forca(times_en, elo, stats2a):
    titulo("ETAPA 5 — Score de força (z-score 0.55 Elo + 0.25 aprov + 0.20 saldo/jogo)")
    elos = [elo[en] for en in times_en]
    aprov = [stats2a[en]["aproveitamento"] for en in times_en]
    saldo_pj = [stats2a[en]["saldo_por_jogo"] for en in times_en]

    z = PESO_ELO * _zscore(elos) + PESO_APROV * _zscore(aprov) + PESO_SALDO * _zscore(saldo_pj)

    # reescala min-max para 0..100
    zmin, zmax = z.min(), z.max()
    score = 100.0 * (z - zmin) / (zmax - zmin) if zmax > zmin else np.full_like(z, 50.0)
    return {en: float(s) for en, s in zip(times_en, score)}


# --------------------------------------------------------------------------- #
# Etapa 6a — Calibração da curva de empate
# --------------------------------------------------------------------------- #
def calibrar_empate(hist_dr, hist_draw):
    titulo("ETAPA 6a — Calibração de p_empate = c0 * exp(-|dr|/c1)")
    # taxa empírica de empate por faixa de |dr|
    bins = np.arange(0, 401, 25)  # 0..400 em passos de 25
    centros, taxas = [], []
    for i in range(len(bins) - 1):
        lo, hi = bins[i], bins[i + 1]
        mask = (hist_dr >= lo) & (hist_dr < hi)
        if mask.sum() >= 50:  # exige amostra mínima
            centros.append((lo + hi) / 2.0)
            taxas.append(hist_draw[mask].mean())
    centros = np.array(centros)
    taxas = np.array(taxas)

    def modelo(x, c0, c1):
        return c0 * np.exp(-x / c1)

    try:
        (c0, c1), _ = curve_fit(modelo, centros, taxas, p0=[0.28, 300.0],
                                bounds=([0.05, 50.0], [0.6, 2000.0]), maxfev=10000)
    except Exception as ex:  # fallback robusto
        log(f"Aviso: curve_fit falhou ({ex}); usando c0=0.28, c1=300.")
        c0, c1 = 0.28, 300.0

    log(f"Faixas usadas (|dr| central -> taxa empírica de empate):")
    for c, t in zip(centros, taxas):
        log(f"   |dr|~{c:6.1f}  ->  {t:5.3f}")
    log(f"Parâmetros calibrados:  c0 = {c0:.4f}   c1 = {c1:.2f}")
    return float(c0), float(c1)


# --------------------------------------------------------------------------- #
# Etapa 6b — Predição por partida
# --------------------------------------------------------------------------- #
def prob_resultado(elo_a, elo_b, casa_a, casa_b, c0, c1):
    """Probabilidades (p_a, p_e, p_b) via Elo + curva de empate. Renormaliza."""
    dr = (elo_a + casa_a) - (elo_b + casa_b)
    we_a = 1.0 / (10 ** (-dr / 400.0) + 1.0)
    p_e = c0 * math.exp(-abs(dr) / c1)
    p_a = we_a - 0.5 * p_e
    p_b = 1.0 - we_a - 0.5 * p_e
    # clip em 0 e renormaliza
    p_a, p_e, p_b = max(p_a, 0.0), max(p_e, 0.0), max(p_b, 0.0)
    s = p_a + p_e + p_b
    if s <= 0:
        return 1 / 3, 1 / 3, 1 / 3, dr
    return p_a / s, p_e / s, p_b / s, dr


def placar_poisson(mgp_a, mgc_a, mgp_b, mgc_b, media_global, resultado, dr):
    """
    Placar modal via Poisson independente, condicionado ao resultado provável.
    resultado in {'A','E','B'}.
    """
    # forças relativas (com fallback para média se não houver dados)
    atk_a = (mgp_a / media_global) if media_global > 0 and mgp_a > 0 else 1.0
    def_a = (mgc_a / media_global) if media_global > 0 and mgc_a > 0 else 1.0
    atk_b = (mgp_b / media_global) if media_global > 0 and mgp_b > 0 else 1.0
    def_b = (mgc_b / media_global) if media_global > 0 and mgc_b > 0 else 1.0

    lam_a = media_global * atk_a * def_b
    lam_b = media_global * atk_b * def_a
    # leve ajuste pelo Elo para alinhar a tendência (dr/400)
    ajuste = math.exp(dr / 800.0)
    lam_a *= ajuste
    lam_b /= ajuste
    lam_a = min(max(lam_a, 0.15), 5.0)
    lam_b = min(max(lam_b, 0.15), 5.0)

    pa = poisson.pmf(np.arange(MAX_GOLS + 1), lam_a)
    pb = poisson.pmf(np.arange(MAX_GOLS + 1), lam_b)
    matriz = np.outer(pa, pb)  # matriz[i,j] = P(A=i, B=j)

    melhor = None
    melhor_p = -1.0
    for i in range(MAX_GOLS + 1):
        for j in range(MAX_GOLS + 1):
            if resultado == "A" and not (i > j):
                continue
            if resultado == "E" and not (i == j):
                continue
            if resultado == "B" and not (i < j):
                continue
            if matriz[i, j] > melhor_p:
                melhor_p = matriz[i, j]
                melhor = (i, j)
    if melhor is None:  # nunca deve ocorrer
        melhor = (int(round(lam_a)), int(round(lam_b)))
    return melhor[0], melhor[1], lam_a, lam_b


def prever_jogos(jogos, elo, stats2a, score, media_global, c0, c1):
    titulo("ETAPA 6 — Modelo de previsão por partida (72 jogos)")
    linhas = []
    for row in jogos.itertuples(index=False):
        a_pt, b_pt = row.time_a, row.time_b
        a_en, b_en = MAPA_PT_EN[a_pt], MAPA_PT_EN[b_pt]
        elo_a, elo_b = elo[a_en], elo[b_en]

        casa_a = VANTAGEM_CASA_2026 if a_pt in ANFITRIOES_2026 else 0.0
        casa_b = VANTAGEM_CASA_2026 if b_pt in ANFITRIOES_2026 else 0.0

        p_a, p_e, p_b, dr = prob_resultado(elo_a, elo_b, casa_a, casa_b, c0, c1)
        idx = int(np.argmax([p_a, p_e, p_b]))
        resultado = ["A", "E", "B"][idx]
        rotulo = {"A": "VITORIA_A", "E": "EMPATE", "B": "VITORIA_B"}[resultado]

        pa, pb, lam_a, lam_b = placar_poisson(
            stats2a[a_en]["media_gols_pro"], stats2a[a_en]["media_gols_contra"],
            stats2a[b_en]["media_gols_pro"], stats2a[b_en]["media_gols_contra"],
            media_global, resultado, dr,
        )

        linhas.append(dict(
            jogo_id=row.jogo_id, time_a=a_pt, time_b=b_pt,
            score_time_a=score[a_en], score_time_b=score[b_en],
            diferenca_score=score[a_en] - score[b_en],
            prob_vitoria_a=p_a, prob_empate=p_e, prob_vitoria_b=p_b,
            placar_a_estimado=pa, placar_b_estimado=pb,
            resultado=rotulo, dr=dr, elo_a=elo_a, elo_b=elo_b,
        ))
    return pd.DataFrame(linhas)


# --------------------------------------------------------------------------- #
# Etapa 7 — Escrever saídas
# --------------------------------------------------------------------------- #
def escrever_saidas(metricas, features, jogos, prev, elo, stats2a, stats22, score):
    titulo("ETAPA 7 — Escrevendo saídas em saida/")
    os.makedirs(PASTA_SAIDA, exist_ok=True)

    # ranking derivado do Elo (entre os 48)
    ordem = sorted(MAPA_PT_EN.items(), key=lambda kv: elo[kv[1]], reverse=True)
    rank = {pt: i for i, (pt, en) in enumerate(ordem, 1)}

    SRC = "https://github.com/martj42/international_results (results.csv)"

    # ---- metricas ----
    # astype(object): as colunas vazias vêm como float (tudo NaN); evita FutureWarning
    met = metricas.astype(object)
    for i, r in met.iterrows():
        pt = r["time"]
        en = MAPA_PT_EN[pt]
        s2 = stats2a[en]
        c22 = stats22[en]
        met.at[i, "jogos_ultimos_2_anos"] = s2["jogos"]
        met.at[i, "vitorias_ultimos_2_anos"] = s2["vitorias"]
        met.at[i, "empates_ultimos_2_anos"] = s2["empates"]
        met.at[i, "derrotas_ultimos_2_anos"] = s2["derrotas"]
        met.at[i, "gols_pro_ultimos_2_anos"] = s2["gols_pro"]
        met.at[i, "gols_contra_ultimos_2_anos"] = s2["gols_contra"]
        met.at[i, "saldo_gols_ultimos_2_anos"] = s2["saldo"]
        met.at[i, "aproveitamento_ultimos_2_anos"] = round(s2["aproveitamento"], 4)
        met.at[i, "media_gols_pro"] = round(s2["media_gols_pro"], 3)
        met.at[i, "media_gols_contra"] = round(s2["media_gols_contra"], 3)
        met.at[i, "jogos_copa_2022"] = c22["jogos"]
        met.at[i, "vitorias_copa_2022"] = c22["vitorias"]
        met.at[i, "empates_copa_2022"] = c22["empates"]
        met.at[i, "derrotas_copa_2022"] = c22["derrotas"]
        met.at[i, "gols_pro_copa_2022"] = c22["gols_pro"]
        met.at[i, "gols_contra_copa_2022"] = c22["gols_contra"]
        met.at[i, "saldo_copa_2022"] = c22["saldo"]
        met.at[i, "fase_copa_2022"] = c22["fase"]
        met.at[i, "ranking_fifa_atual"] = rank[pt]
        met.at[i, "elo_atual"] = round(elo[en])
        met.at[i, "score_forca"] = round(score[en], 1)
        met.at[i, "source_resultados"] = SRC
        met.at[i, "source_ranking"] = "Ranking derivado do Elo (posição entre os 48), calculado de results.csv"
        met.at[i, "source_elo"] = "Elo calculado de results.csv (World Football Elo)"
    out_met = os.path.join(PASTA_SAIDA, "metricas_times_preenchido.csv")
    met.to_csv(out_met, index=False, encoding=ENC)
    log(f"  -> {out_met}")

    # ---- features (probabilidades em % com 1 casa) ----
    feat = features.astype(object)
    pmap = {r.jogo_id: r for r in prev.itertuples(index=False)}
    for i, r in feat.iterrows():
        p = pmap[r["jogo_id"]]
        feat.at[i, "score_time_a"] = round(p.score_time_a, 1)
        feat.at[i, "score_time_b"] = round(p.score_time_b, 1)
        feat.at[i, "diferenca_score"] = round(p.diferenca_score, 1)
        feat.at[i, "prob_vitoria_a"] = round(p.prob_vitoria_a * 100, 1)
        feat.at[i, "prob_empate"] = round(p.prob_empate * 100, 1)
        feat.at[i, "prob_vitoria_b"] = round(p.prob_vitoria_b * 100, 1)
        feat.at[i, "placar_a_estimado"] = int(p.placar_a_estimado)
        feat.at[i, "placar_b_estimado"] = int(p.placar_b_estimado)
        feat.at[i, "observacao"] = (
            f"Elo A={p.elo_a:.0f} B={p.elo_b:.0f}; dr={p.dr:.0f}; "
            f"resultado mais provavel={p.resultado}; probs em %"
        )
    out_feat = os.path.join(PASTA_SAIDA, "features_jogos_preenchido.csv")
    feat.to_csv(out_feat, index=False, encoding=ENC)
    log(f"  -> {out_feat}")

    # ---- jogos (palpites) ----
    jg = jogos.astype(object)
    for i, r in jg.iterrows():
        p = pmap[r["jogo_id"]]
        jg.at[i, "placar_a_palpite"] = int(p.placar_a_estimado)
        jg.at[i, "placar_b_palpite"] = int(p.placar_b_estimado)
        jg.at[i, "resultado_palpite"] = p.resultado
    out_jg = os.path.join(PASTA_SAIDA, "jogos_pdf_bolao_preenchido.csv")
    jg.to_csv(out_jg, index=False, encoding=ENC)
    log(f"  -> {out_jg}")

    # ---- resumo legível ----
    resumo = pd.DataFrame([dict(
        jogo_id=p.jogo_id, time_a=p.time_a, time_b=p.time_b,
        placar_estimado=f"{int(p.placar_a_estimado)}x{int(p.placar_b_estimado)}",
        resultado_provavel=p.resultado,
        prob_vitoria_a=f"{p.prob_vitoria_a*100:.1f}%",
        prob_empate=f"{p.prob_empate*100:.1f}%",
        prob_vitoria_b=f"{p.prob_vitoria_b*100:.1f}%",
    ) for p in prev.itertuples(index=False)])
    out_res = os.path.join(PASTA_SAIDA, "previsoes_resumo.csv")
    resumo.to_csv(out_res, index=False, encoding=ENC)
    log(f"  -> {out_res}")
    return resumo


# --------------------------------------------------------------------------- #
# Impressões finais
# --------------------------------------------------------------------------- #
def imprimir_tabela(prev):
    titulo("TABELA DOS 72 JOGOS")
    log(f"{'#':>2}  {'TIME A':<16} {'TIME B':<16} {'PLACAR':>6}  {'RESULT':<10} "
        f"{'P(A)':>6} {'P(E)':>6} {'P(B)':>6}")
    log("-" * 78)
    for p in prev.itertuples(index=False):
        log(f"{p.jogo_id:>2}  {p.time_a:<16} {p.time_b:<16} "
            f"{int(p.placar_a_estimado)}x{int(p.placar_b_estimado):<3} "
            f"{p.resultado:<10} "
            f"{p.prob_vitoria_a*100:5.1f}% {p.prob_empate*100:5.1f}% {p.prob_vitoria_b*100:5.1f}%")


def sanity_check(prev):
    titulo("SANITY CHECK — jogos mais decididos e mais equilibrados")
    pr = prev.copy()
    pr["abs_dr"] = pr["dr"].abs()
    dec = pr.sort_values("abs_dr", ascending=False).head(5)
    eq = pr.sort_values("abs_dr").head(5)
    log("5 jogos MAIS DECIDIDOS (maior |dr|):")
    for p in dec.itertuples(index=False):
        log(f"  {p.time_a} x {p.time_b}: {int(p.placar_a_estimado)}x{int(p.placar_b_estimado)} "
            f"({p.resultado}, |dr|={abs(p.dr):.0f})")
    log("\n5 jogos MAIS EQUILIBRADOS (menor |dr|):")
    for p in eq.itertuples(index=False):
        log(f"  {p.time_a} x {p.time_b}: {int(p.placar_a_estimado)}x{int(p.placar_b_estimado)} "
            f"({p.resultado}, |dr|={abs(p.dr):.0f})")


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    titulo("BOLÃO COPA 2026 — pipeline de previsão (fase de grupos, 72 jogos)")
    jogadas = carregar_results()
    jogos, times, metricas, features = carregar_bolao()
    validar_nomes(times, jogos, jogadas)

    elo, hist_dr, hist_draw = calcular_elo(jogadas)
    stats2a, media_global = metricas_2anos(jogadas)
    stats22 = metricas_copa2022(jogadas)

    times_en = list(MAPA_PT_EN.values())
    score = calcular_score_forca(times_en, elo, stats2a)

    c0, c1 = calibrar_empate(hist_dr, hist_draw)
    prev = prever_jogos(jogos, elo, stats2a, score, media_global, c0, c1)

    escrever_saidas(metricas, features, jogos, prev, elo, stats2a, stats22, score)
    imprimir_tabela(prev)
    sanity_check(prev)

    titulo("CONCLUÍDO ✓  (saídas na pasta saida/)")


if __name__ == "__main__":
    main()
