# ⚽ Bolão Copa 2026 — previsões + site interativo

Projeto em duas partes:

1. **Modelo de previsão** (`prever_copa2026.py`): estima o resultado dos **72 jogos da fase de grupos** da Copa 2026 a partir de dados reais (Elo + estatísticas dos últimos 2 anos), preenchendo os CSVs do bolão.
2. **Site interativo** (`index.html` + `dados.js`): página web estática, mobile-first, para compartilhar no WhatsApp. Seus amigos veem os palpites do modelo, lançam os próprios e comparam — tudo no navegador, sem backend.

---

## 🚀 Gerar tudo (um comando)

```bash
# 1) cria o ambiente e instala as dependências (só na primeira vez)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2) roda o modelo E gera o site (atalho)
./gerar_tudo.sh
```

> O `gerar_tudo.sh` apenas executa, em sequência:
> ```bash
> python prever_copa2026.py   # gera os CSVs em saida/
> python gerar_site.py        # lê saida/ e escreve dados.js
> ```
> Pode rodar os dois manualmente se preferir.

Depois é só **abrir `index.html`** no navegador (duplo-clique funciona) ou publicar no GitHub Pages (abaixo).

---

## 📁 O que cada arquivo faz

| Arquivo | Papel |
|---|---|
| `prever_copa2026.py` | Pipeline do modelo (Elo, métricas, score de força, previsão por jogo). |
| `gerar_site.py` | Lê os CSVs de `saida/` e **embute os dados** em `dados.js` (evita CORS no `file://`). |
| `index.html` | App web completo (HTML+CSS+JS puro, sem build, sem framework). |
| `dados.js` | Dados embutidos (gerado automaticamente — **não editar à mão**). |
| `requirements.txt` | Dependências Python (pandas, numpy, scipy). |
| `saida/` | CSVs preenchidos pelo modelo (não sobrescreve os originais). |

---

## 📱 O site (3 abas)

- **Jogos** — os 72 confrontos em cards: bandeiras, placar estimado e barra de probabilidade (vitória A / empate / vitória B). Busca por seleção, filtro "só jogos do meu time" e marcação de **jogo aberto** (nenhuma probabilidade acima de 40%).
- **Meu palpite** — você digita seu placar em cada jogo (salvo no navegador, em `localStorage`, com seu nome). Botão **Comparar com o modelo** dá a pontuação estilo bolão:
  - acertou o resultado (V/E/D): **3 pts**
  - acertou o placar exato: **5 pts**
  - mostra total de pontos e quantos placares você cravou.
  - Botões **Preencher com o modelo**, **Limpar** e **Exportar** (CSV/JSON) para mandar no grupo.
- **Força das seleções** — tabela ordenável (force, Elo, aproveitamento, médias de gols) + gráfico dos 16 mais fortes + fase de cada time na Copa 2022.

Tema claro/escuro (botão 🌙/☀️ no topo). O estado é **individual**: cada pessoa vê só os seus palpites no próprio aparelho.

---

## 🌐 Publicar no GitHub Pages (link para o grupo)

1. **Crie um repositório** no GitHub (ex.: `bolao-copa-2026`).
2. **Suba os arquivos** `index.html` e `dados.js` (e, se quiser, o resto do projeto):
   ```bash
   git init
   git add index.html dados.js
   git commit -m "Bolão Copa 2026 — site"
   git branch -M main
   git remote add origin https://github.com/SEU_USUARIO/bolao-copa-2026.git
   git push -u origin main
   ```
3. No GitHub: **Settings → Pages → Build and deployment → Branch: `main` / pasta `/ (root)`** → **Save**.
4. Aguarde ~1 min e copie o link público (algo como `https://SEU_USUARIO.github.io/bolao-copa-2026/`). **Mande no grupo.** ✅

**Alternativas:**
- **Abrir local:** basta dar duplo-clique em `index.html` (funciona offline, pois os dados estão em `dados.js`).
- **Netlify (drag-and-drop):** arraste a pasta com `index.html` + `dados.js` em https://app.netlify.com/drop — gera um link na hora.
- Qualquer hospedagem de site estático serve.

---

## ⏰ LEMBRETE IMPORTANTE — regenere antes da Copa

A base de resultados (`results.csv`, fonte martj42/international_results) **se atualiza todo dia** até a Copa. Para distribuir a versão "final" dos palpites:

> **Rode `./gerar_tudo.sh` (modelo + site) pouco antes do início da Copa e republique** — senão o link mostrará previsões desatualizadas.

Cada vez que regenerar, atualize o `dados.js` no repositório (`git add dados.js && git commit && git push`) e o GitHub Pages publica a versão nova automaticamente.

---

## 🔧 Notas técnicas

- **Modelo:** Elo (World Football Elo, K por torneio, vantagem de casa), métricas de 24 meses, score de força z-score (Elo 0.55 + aproveitamento 0.25 + saldo/jogo 0.20), probabilidades via Elo com curva de empate calibrada do próprio histórico, e placar via Poisson independente **condicionado ao resultado mais provável** (o placar nunca contradiz o palpite). Anfitriões (EUA, México, Canadá) recebem vantagem de casa.
- **Site:** 100% client-side, sem dependências externas nem imagens (bandeiras são emojis). Encoding UTF-8 tratado; campos vazios viram "—".
- As previsões são automáticas e **só para diversão**.
