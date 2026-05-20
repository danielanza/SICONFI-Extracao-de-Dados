# SICONFI - Extração de Dados DCA

Aplicação Python para extração automática de dados da **Declaração das Contas Anuais (DCA)** publicados no SICONFI (Sistema de Informações Contábeis e Fiscais do Setor Público Brasileiro), disponibilizados pela Secretaria do Tesouro Nacional (STN) via API pública.

---

## Sumário

- [Objetivo](#objetivo)
- [Estrutura do Projeto](#estrutura-do-projeto)
- [Pré-requisitos](#pré-requisitos)
- [Como Executar](#como-executar)
- [Sobre a API SICONFI](#sobre-a-api-siconfi)
- [Descrição dos Scripts](#descrição-dos-scripts)
- [Formato dos Dados Extraídos](#formato-dos-dados-extraídos)
- [Aba SICONFI — Métricas Finais](#aba-siconfi--métricas-finais)
- [Histórico de Versões](#histórico-de-versões)

---

## Objetivo

Baixar automaticamente os dados do **DCA-Anexo I-C** (Receitas) para todos os **Estados** e **Municípios** brasileiros entre os exercícios de **2019 a 2025**, salvando os resultados em arquivos CSV organizados na pasta `DCAs/`.

---

## Estrutura do Projeto

```
SICONFI - Extração de Dados/
│
├── DCAs/                                        # CSVs gerados pela extração
│   ├── _checkpoint.json                         # Progresso da extração (retomada automática)
│   ├── Estados_DCA_AnexoIC_2019_2025.csv        # Todos os estados em um único CSV
│   ├── Municipios_AC_DCA_AnexoIC_2019_2025.csv  # Municípios por UF (um arquivo por estado)
│   ├── Municipios_AL_DCA_AnexoIC_2019_2025.csv
│   └── ... (27 arquivos de municípios)
│
├── extrator_dca_siconfi.py                          # Script de extração completa (todos os entes)
├── agregador_receitas_siconfi.py                    # Script de agregação de contas de receita
├── SICONFI_DCA_Receitas_2019_2025.xlsx              # Excel com abas SICONFI e SICONFI_BRUTO
├── Contas de Receitas da DCA.docx                   # Regras de cod_conta para a aba SICONFI_BRUTO
├── Regra - Definição das Receitas dos Coeficientes.docx  # Regras de cálculo para a aba SICONFI
├── Documentação API SICONFI.pdf                     # Documentação de referência da API
└── README.md                                        # Este arquivo
```

---

## Pré-requisitos

- **Python**: `C:\Users\danie\anaconda3\python.exe` (Anaconda 3.13.5)
- **Bibliotecas necessárias** (já disponíveis no ambiente Anaconda):
  - `requests` — chamadas HTTP à API
  - `pandas` — manipulação e exportação dos dados em CSV

Não é necessário instalar pacotes adicionais para os scripts de extração.

---

## Como Executar

### Extração completa (todos os estados e municípios)

```bash
"C:\Users\danie\anaconda3\python.exe" extrator_dca_siconfi.py
```

**Estimativa de tempo total**: ~12 horas (estados ~7 min + ~5570 municípios × 7 anos a 1 req/s).

O script suporta **retomada automática**: se interrompido, basta rodar novamente. O arquivo `DCAs/_checkpoint.json` registra os entes já concluídos e o script os pula automaticamente.

Para extrair apenas os estados (rápido, ~7 min):

```bash
"C:\Users\danie\anaconda3\python.exe" extrator_dca_siconfi.py --apenas-estados
```

---

## Sobre a API SICONFI

- **URL base**: `https://apidatalake.tesouro.gov.br/ords/siconfi/tt/`
- **Documentação oficial**: http://apidatalake.tesouro.gov.br/docs/siconfi/
- **Limite de requisições**: 1 requisição por segundo (respeitado pelos scripts)
- **Paginação**: respostas retornam até 5.000 registros por página; o script verifica o campo `hasMore` e segue o link `next` automaticamente
- **Formato de resposta**: JSON

### Endpoints utilizados

| Endpoint | Descrição |
|----------|-----------|
| `GET /dca` | Dados DCA/QDCC para um ente e exercício específicos |
| `GET /entes` | Cadastro dos entes da federação (código IBGE, UF, esfera) |

### Parâmetros do endpoint `/dca`

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|------|-------------|-----------|
| `an_exercicio` | integer | Sim | Ano do exercício (ex: 2023) |
| `no_anexo` | string | Não | Nome do anexo (ex: `DCA-Anexo I-C`) |
| `id_ente` | integer | Sim | Código IBGE do ente |

### Códigos IBGE relevantes

- **Estados**: código IBGE de 2 dígitos (ex: Bahia = `29`, São Paulo = `35`)
- **Municípios**: código IBGE de 7 dígitos (ex: Salvador = `2927408`)
- **Esfera**: `E` = Estado (inclusive DF), `M` = Município

---

## Descrição dos Scripts

### `agregador_receitas_siconfi.py`

**Finalidade**: Lê todos os CSVs extraídos, agrega contas selecionadas de receita e gera duas abas Excel: `SICONFI` (métricas resumidas) e `SICONFI_BRUTO` (dados detalhados por conta).

**Executar:**
```bash
"C:\Users\danie\anaconda3\python.exe" agregador_receitas_siconfi.py
```

**Saída:** `SICONFI_DCA_Receitas_2019_2025.xlsx` — abas `SICONFI` (resumo, aparece primeiro) e `SICONFI_BRUTO` (detalhado)

**Estrutura da tabela de saída (32 colunas):**

| Coluna | Descrição |
|--------|-----------|
| `ANO` | Exercício (2019–2025) |
| `COD_IBGE` | Código IBGE do ente |
| `ENTE` | Nome do ente |
| `ESFERA` | Estado / Municipio / DF (derivado do COD_IBGE: >100 = Municipio, =53 = DF) |
| `ICMS_*` | Imposto sobre Circulação de Mercadorias e Serviços |
| `ICMS_FECOP_*` | Adicional ICMS – Fundo Estadual de Combate à Pobreza |
| `ISS_*` | Imposto sobre Serviços de Qualquer Natureza |
| `ISS_FECOP_*` | Adicional ISS – Fundo Municipal de Combate à Pobreza |
| `COTA_RECEBIDA_*` | Cota-Parte do ICMS recebida pelos municípios |
| `COMPENSACOES_FINANCEIRAS_*` | Transferência de Compensação Financeira (LC 194/2022) |
| `COTA_COMPENSACOES_FIN_*` | Cota-Parte da Compensação Financeira (fallback automático) |

Cada métrica desdobra em 4 sufixos:

| Sufixo | Coluna de origem |
|--------|-----------------|
| `_BRUTO` | Receitas Brutas Realizadas |
| `_DEDUCOES_CONST` | Deduções – Transferências Constitucionais |
| `_FUNDEB` | Deduções – FUNDEB |
| `_DEDUCOES_OUTRAS` | Outras Deduções da Receita |

**Regras de cod_conta por período:**

| Métrica | 2019–2021 | 2022–2025 |
|---------|-----------|-----------|
| ICMS | RO1.1.1.8.02.1.0 | RO1.1.1.4.50.1.0 |
| ICMS_FECOP | RO1.1.1.8.02.2.0 | RO1.1.1.4.50.2.0 |
| ISS | RO1.1.1.8.02.3.0 | RO1.1.1.4.51.1.0 |
| ISS_FECOP | RO1.1.1.8.02.4.0 | RO1.1.1.4.51.2.0 |
| COTA_RECEBIDA | RO1.7.2.8.01.1.0 | RO1.7.2.1.50.0.0 |
| COMPENSACOES_FINANCEIRAS | RO1.7.1.9.62.0.0 | RO1.7.1.9.62.0.0 |
| COTA_COMPENSACOES_FIN | RO1.7.2.9.53.0.0 *(fallback: RO1.7.1.9.62.0.0)* | idem |

**Nota COTA_COMPENSACOES_FIN:** usa `RO1.7.2.9.53.0.0` como valor principal; se zero ou ausente, utiliza automaticamente `RO1.7.1.9.62.0.0` como fallback.

**Valores ausentes:** entes sem dado para uma métrica/ano ficam com célula em branco no Excel.

**Tratamento de qualidade aplicado na leitura dos CSVs (`ler_csvs`):**

| Problema | Causa | Solução |
|----------|-------|---------|
| `cod_ibge` lido como texto em 9 CSVs (PI, PR, RJ, RN, RO, RR, RS, SP, TO) | Linhas corrompidas com vírgulas não escapadas no campo `conta` | `pd.to_numeric()` forçado após leitura |
| Municípios gravados 2–3× nos CSVs | Interrupções da extração: dados escritos antes do checkpoint ser atualizado | `drop_duplicates` por `(exercicio, cod_ibge, cod_conta, coluna)` |

---

### `extrator_dca_siconfi.py`

**Finalidade**: Extração completa — todos os 27 estados (incluindo DF) e 5.570 municípios, anos 2019-2025.

**Saída:**
- `DCAs/Estados_DCA_AnexoIC_2019_2025.csv` — todos os estados em um único arquivo (52.938 registros)
- `DCAs/Municipios_{UF}_DCA_AnexoIC_2019_2025.csv` — um arquivo por UF com todos os municípios daquele estado

**Funcionamento:**
1. Busca a lista completa de entes via `GET /entes` (com paginação automática)
2. Separa estados (`esfera = E` ou `D`) de municípios (`esfera = M`)
3. Processa estados primeiro (rápido, ~7 min); salva todos em um único CSV
4. Processa municípios agrupados por UF; salva um CSV por estado
5. Para cada ente, itera sobre todos os anos (2019-2025) com delay de 1,1s entre requisições
6. Paginação automática via campo `hasMore` + link `next` da resposta JSON
7. Retentativas automáticas (até 3×) em caso de erro HTTP
8. Checkpoint salvo em `DCAs/_checkpoint.json` após cada ente concluído

**Argumentos:**
- `--apenas-estados`: extrai somente os 27 estados (ignora municípios)

**Retomada:** executar o script novamente após uma interrupção retoma do ponto em que parou. Para reiniciar do zero, delete `DCAs/_checkpoint.json`.

**Variáveis configuráveis no topo do script:**

```python
ANEXO            = "DCA-Anexo I-C"        # Anexo a extrair
ANOS             = list(range(2019, 2026)) # 2019 a 2025 inclusive
DELAY            = 1.1                     # segundos entre requisições
MAX_RETRIES      = 3                       # tentativas em caso de erro
INTERVALO_STATUS = 20                      # minutos entre relatórios de progresso
```

**Relatório de progresso automático (a cada 20 minutos):**

```
############################################################
  PROGRESSO — 14:19:13
  Tempo decorrido   : 00h 43min 00s
  Entes concluidos  : 1,850 / 5,570  (33.2%)
  Registros salvos  : 278,432
  Processando agora : Campinas (SP)
  Tempo restante    : ~1h 26min
############################################################
```

---


## Formato dos Dados Extraídos

Cada CSV gerado contém as seguintes colunas (retornadas diretamente pela API):

| Coluna | Tipo | Descrição |
|--------|------|-----------|
| `exercicio` | int | Ano do exercício |
| `instituicao` | str | Nome do ente/órgão |
| `cod_ibge` | int | Código IBGE do ente |
| `uf` | str | UF do ente |
| `anexo` | str | Nome do anexo (ex: `DCA-Anexo I-C`) |
| `rotulo` | str | Rótulo da tabela dentro do anexo |
| `coluna` | str | Coluna do quadro (ex: `Receitas Brutas Realizadas`) |
| `cod_conta` | str | Código textual da conta contábil |
| `conta` | str | Nome/rótulo da conta contábil |
| `valor` | float | Valor monetário em reais |
| `populacao` | int | Estimativa populacional do exercício |

**Encoding**: `utf-8-sig` (com BOM — abre corretamente no Excel)

**Exemplo de registros (Salvador, 2025):**

| conta | coluna | valor |
|-------|--------|-------|
| RECEITAS (EXCETO INTRA-ORÇAMENTÁRIAS) (I) | Receitas Brutas Realizadas | 1.306e+10 |
| 1.1.0.0.00.0.0 - Impostos, Taxas e Contribuições... | Receitas Brutas Realizadas | 5.289e+09 |

---

## Aba SICONFI — Métricas Finais

A aba **SICONFI** resume a SICONFI_BRUTO em **6 métricas finais** (10 colunas no total: ANO, COD_IBGE, ENTE, ESFERA + 6 métricas). Ela aparece **antes** da aba SICONFI_BRUTO no Excel.

> **Nota sobre valores absolutos:** todos os valores de coluna são convertidos para valor absoluto (`abs()`) antes dos cálculos. Alguns entes registraram deduções com sinal negativo indevidamente no sistema; o uso de `abs()` garante que a subtração `BRUTO − DEDUCOES` sempre produza um resultado igual ou menor que o BRUTO, como esperado.

**Colunas de saída:**

| Coluna | Aplica-se a | Descrição |
|--------|------------|-----------|
| `ICMS` | Estado / DF | `abs(ICMS_BRUTO) − abs(ICMS_DEDUCOES_OUTRAS) + abs(ICMS_FECOP_BRUTO) − abs(ICMS_FECOP_DEDUCOES_OUTRAS)` |
| `COTA_EST` | Estado / DF | `abs(ICMS_DEDUCOES_CONST)`; se zero → `25% × (abs(ICMS_BRUTO) − abs(ICMS_DEDUCOES_OUTRAS))` |
| `ISS` | Município | `abs(ISS_BRUTO) − abs(ISS_DEDUCOES_OUTRAS) + abs(ISS_FECOP_BRUTO) − abs(ISS_FECOP_DEDUCOES_OUTRAS)`; se zero → mesmo cálculo usando ICMS/ICMS_FECOP |
| `COTA_MUN` | Município | `abs(COTA_RECEBIDA_BRUTO) − abs(COTA_RECEBIDA_DEDUCOES_OUTRAS)` |
| `COMPEN_FIN` | Estado / DF | `abs(COMPENSACOES_FINANCEIRAS_BRUTO) − abs(COMPENSACOES_FINANCEIRAS_DEDUCOES_OUTRAS)` |
| `COTA_COMPEN_FIN` | Estado/DF e Município | Estado/DF: `abs(COMPENSACOES_FINANCEIRAS_DEDUCOES_CONST)`; Município: `abs(COTA_COMPENSACOES_FIN_BRUTO) − abs(COTA_COMPENSACOES_FIN_DEDUCOES_OUTRAS)` |

**Obs.:** colunas que não se aplicam à esfera do ente ficam em branco (ex.: `ISS` e `COTA_MUN` são blank para estados).

---

## Histórico de Versões

| Data | Versão | Descrição |
|------|--------|-----------|
| 2026-05-15 | 0.1.0 | Criação do projeto. Script de teste (`teste_dca.py`) com extração do DCA-Anexo I-C para Salvador e Bahia (2019-2025). Paginação automática. Saída em CSV UTF-8-sig. |
| 2026-05-15 | 0.2.0 | Script de extração completa (`extrator_dca_siconfi.py`). Todos os 27 estados (CSV único) e 5.570 municípios (CSV por UF). Checkpoint para retomada automática. Retentativas automáticas. Argumento `--apenas-estados`. |
| 2026-05-15 | 0.2.1 | Relatório de progresso automático a cada 20 minutos no console: tempo decorrido, % concluído, registros salvos, município atual e estimativa de término. Intervalo configurável via `INTERVALO_STATUS`. |
| 2026-05-19 | 0.2.2 | Renomeação do script de `extrator_dca.py` para `extrator_dca_siconfi.py`. Remoção do script de teste (`teste_dca.py`). README atualizado. |
| 2026-05-19 | 0.3.0 | Script `agregador_receitas_siconfi.py`: agrega 7 métricas × 4 sufixos = 28 colunas de receita para todos os entes (2019–2025). Saída em Excel (`SICONFI_DCA_Receitas_2019_2025.xlsx`, aba `SICONFI_BRUTO`). Regras de cod_conta com mudança de período (2019–2021 vs 2022–2025) e fallback automático para COTA_COMPENSACOES_FIN. |
| 2026-05-19 | 0.3.1 | Entes sem dado em alguma métrica passam a ter célula em branco (antes eram zero). |
| 2026-05-19 | 0.4.0 | Nova aba `SICONFI` no Excel: resume a SICONFI_BRUTO em 6 métricas finais (ICMS, COTA_EST, ISS, COTA_MUN, COMPEN_FIN, COTA_COMPEN_FIN). Regras diferenciadas por esfera (Estado/DF vs Município), com fallbacks automáticos. Aba SICONFI aparece antes da SICONFI_BRUTO. |
| 2026-05-19 | 0.4.1 | Aplicação de `abs()` em todos os valores de coluna antes dos cálculos da aba SICONFI. Corrige entes que registraram deduções com sinal negativo indevidamente, garantindo que `BRUTO − DEDUCOES` sempre resulte em valor igual ou menor ao BRUTO. |
| 2026-05-19 | 0.4.2 | Correção crítica na função `ler_csvs`: conversão explícita de `cod_ibge`, `exercicio` e `valor` para numérico após leitura. 8 CSVs (PI, PR, RJ, RN, RO, RS, SP, TO) tinham linhas corrompidas que faziam o pandas interpretar `cod_ibge` como texto, excluindo ~13.950 linhas de municípios da agregação. SICONFI_BRUTO passa de 24.566 para 38.516 linhas. |
| 2026-05-19 | 0.4.3 | Correção de duplicatas nos CSVs: interrupções durante a extração faziam alguns municípios serem gravados 2–3× no CSV (dados escritos antes do checkpoint ser atualizado). Adicionado `drop_duplicates` por `(exercicio, cod_ibge, cod_conta, coluna)` em `ler_csvs`. Removidos 48.702 registros duplicados; ISS_BRUTO de SP 2019 corrigido de R$ 51,4 bi para R$ 17,1 bi. |
