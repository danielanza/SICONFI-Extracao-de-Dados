"""
Validação da extração DCA antes de agregar.

Resolve um problema que o resultado da extração, isolado, não distingue: um ente
sem linhas no CSV pode não ter declarado ao SICONFI (vazio legítimo, deve ficar
vazio na tabela final) ou a requisição pode ter falhado (o dado existe e não foi
baixado). Comparar com a extração anterior não basta — se o ente já era vazio
antes e a extração falha agora, os dois casos ficam idênticos.

A única prova é reconsultar a API para cada par (ente, ano) vazio. São poucos
(~170 de 39.179), o que torna a conferência exaustiva viável em ~4 min.

Etapas:
  1. Comparação estrutural com a extração anterior (regressões: entes que
     sumiram, pares que zeraram, quedas bruscas no volume de linhas).
  2. Reconsulta na API de TODOS os pares (ente, ano) vazios.
  3. Com --corrigir: reextrai os pares em que a API tem dado e a extração não.

Uso:
    "C:\\Users\\danie\\anaconda3\\python.exe" validar_extracao_siconfi.py
    "C:\\Users\\danie\\anaconda3\\python.exe" validar_extracao_siconfi.py --corrigir
    "C:\\Users\\danie\\anaconda3\\python.exe" validar_extracao_siconfi.py --anterior "DCAs (Dados Antigos - 08-09-26)"
"""

import argparse
import glob
import io
import json
import os
import re
import sys
import time
from datetime import date

import pandas as pd
import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DIR = os.path.join(BASE_DIR, "DCAs")
CHECKPOINT = os.path.join(CSV_DIR, "_checkpoint.json")
FALHAS = os.path.join(CSV_DIR, "_falhas.json")
HISTORICO = os.path.join(BASE_DIR, "Siconfi Compilado(Antigos)")

BASE_URL = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt/"
ANEXO = "DCA-Anexo I-C"
ANOS = list(range(2019, 2026))
TOTAL_ENTES = 5597

INTERVALO_MIN = 1.05  # segundos entre inícios de requisições (limite: 1 req/s)
MAX_RETRIES = 5       # mais alto que na extração: aqui o custo de errar é alto
QUEDA_LIMITE = 0.50   # queda de mais de 50% nas linhas é suspeita

_ultima_requisicao = 0.0


def aguardar_vez() -> None:
    global _ultima_requisicao
    espera = INTERVALO_MIN - (time.monotonic() - _ultima_requisicao)
    if espera > 0:
        time.sleep(espera)
    _ultima_requisicao = time.monotonic()


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def buscar_entes() -> list[dict]:
    url, todos = BASE_URL + "entes", []
    while url:
        aguardar_vez()
        d = requests.get(url, timeout=60).json()
        todos += d.get("items", [])
        nx = next((l["href"] for l in d.get("links", []) if l.get("rel") == "next"), None)
        url = nx if d.get("hasMore") else None
    return [e for e in todos if e["esfera"] in ("E", "D", "M")]


def buscar_dca(id_ente: int, ano: int) -> list[dict]:
    """Busca com paginação. Levanta exceção se não conseguir completar."""
    params = {"an_exercicio": ano, "no_anexo": ANEXO, "id_ente": id_ente}
    url, registros = BASE_URL + "dca", []
    while url:
        for tentativa in range(1, MAX_RETRIES + 1):
            try:
                aguardar_vez()
                r = requests.get(url, params=params, timeout=60)
                r.raise_for_status()
                dados = r.json()
                break
            except Exception as e:
                if tentativa == MAX_RETRIES:
                    raise RuntimeError(f"falhou após {MAX_RETRIES} tentativas: {e}") from e
                time.sleep(1.5 * tentativa)
        registros.extend(dados.get("items", []))
        nx = next((l["href"] for l in dados.get("links", []) if l.get("rel") == "next"), None)
        url = nx if dados.get("hasMore") else None
        params = {}
    return registros


# ---------------------------------------------------------------------------
# Leitura dos CSVs
# ---------------------------------------------------------------------------
def ler_pasta(pasta: str, colunas: list[str]) -> pd.DataFrame:
    dfs = []
    for f in sorted(glob.glob(os.path.join(pasta, "*.csv"))):
        d = pd.read_csv(f, encoding="utf-8-sig", low_memory=False, usecols=colunas)
        for c in ("exercicio", "cod_ibge"):
            if c in d.columns:
                d[c] = pd.to_numeric(d[c], errors="coerce")
        dfs.append(d.dropna(subset=[c for c in ("exercicio", "cod_ibge") if c in d.columns]))
    if not dfs:
        return pd.DataFrame(columns=colunas)
    return pd.concat(dfs, ignore_index=True).drop_duplicates()


def caminho_uf(uf: str) -> str:
    return os.path.join(CSV_DIR, f"Municipios_{uf}_DCA_AnexoIC_2019_2025.csv")


def _chave_data(p: str) -> tuple[int, int, int]:
    """Ordena por data interpretada, não pelo nome: em DD-MM-AA a ordem
    alfabética coloca '25-09-26' à frente de '08-10-26', que é mais novo.
    A data vem depois de '- ', então não ancorar o regex no parêntese."""
    m = re.search(r"(\d{2})-(\d{2})-(\d{2})", os.path.basename(p))
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (0, 0, 0)


def resumo_mais_recente() -> str | None:
    """Resumo da extração anterior: 'Resumo_extracao (DD-MM-AA).csv'.

    Guarda só a contagem de linhas por (ente, ano) — ~680 KB contra ~1 GB dos
    CSVs brutos. Os CSVs históricos não são preservados, mas a comparação
    estrutural continua possível a partir daqui.
    """
    cands = glob.glob(os.path.join(HISTORICO, "Resumo_extracao (*).csv"))
    return max(cands, key=_chave_data) if cands else None


def pasta_anterior_mais_recente() -> str | None:
    """Pasta 'DCAs (Dados Antigos - DD-MM-AA)' com a data mais recente, se
    alguma tiver sido preservada (não é mais o padrão)."""
    cands = glob.glob(os.path.join(BASE_DIR, "DCAs (Dados Antigos - *)"))
    return max(cands, key=_chave_data) if cands else None


def gravar_resumo(nov: pd.DataFrame, rotulo: str) -> str:
    """Grava o resumo da extração atual, baseline da próxima rodada."""
    os.makedirs(HISTORICO, exist_ok=True)
    destino = os.path.join(HISTORICO, f"Resumo_extracao ({rotulo}).csv")
    (nov.groupby(["cod_ibge", "exercicio"]).size().rename("n_linhas").reset_index()
        .astype({"cod_ibge": int, "exercicio": int})
        .to_csv(destino, index=False, encoding="utf-8-sig"))
    return destino


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anterior", default=None,
                    help="Pasta da extração anterior para a comparação estrutural. "
                         "Padrão: a pasta 'DCAs (Dados Antigos - *)' mais recente.")
    ap.add_argument("--corrigir", action="store_true",
                    help="Reextrai os pares em que a API tem dado e a extração não")
    ap.add_argument("--apenas-estrutural", action="store_true",
                    help="Só a etapa 1 (não toca na API). Use enquanto a extração roda.")
    args = ap.parse_args()

    # O checkpoint é lido ANTES dos CSVs: o extrator grava o CSV antes de marcar
    # o ente como concluído, então um checkpoint mais antigo que os CSVs é sempre
    # um subconjunto seguro. Na ordem inversa, entes que concluem durante a
    # leitura aparecem no checkpoint sem estar nos CSVs já carregados.
    with open(CHECKPOINT, encoding="utf-8") as f:
        checkpoint = set(json.load(f)["concluidos"])
    completa = len(checkpoint) >= TOTAL_ENTES
    print(f"Checkpoint: {len(checkpoint):,}/{TOTAL_ENTES} entes"
          f"{'' if completa else '  [extração em curso]'}")

    if os.path.exists(FALHAS):
        with open(FALHAS, encoding="utf-8") as f:
            falhas_log = json.load(f)
        print(f"_falhas.json: {len(falhas_log)} requisições falharam durante a extração")
    else:
        print("_falhas.json: ausente => nenhuma falha registrada na extração")

    # -----------------------------------------------------------------------
    # Etapa 1 — comparação estrutural com a extração anterior
    # -----------------------------------------------------------------------
    if args.anterior:
        pasta_ant = os.path.join(BASE_DIR, args.anterior)
    else:
        pasta_ant = pasta_anterior_mais_recente()

    cols = ["exercicio", "cod_ibge", "cod_conta", "coluna"]
    print("\nLendo extração nova...")
    nov = ler_pasta(CSV_DIR, cols)
    print(f"  {len(nov):,} registros | {nov.cod_ibge.nunique():,} entes")

    suspeitos, zerados, quedas = set(), pd.DataFrame(), pd.DataFrame()
    entes_nov = set(nov.cod_ibge.astype(int))
    sem_dado = sorted(checkpoint - entes_nov)
    suspeitos |= set(sem_dado)

    # Baseline: a pasta bruta anterior, se preservada; senão o resumo de
    # contagens da rodada passada, que é o padrão (os CSVs históricos não são
    # mantidos — ver "Ciclo de Atualização Periódica" no README).
    resumo_ant = None if (pasta_ant and os.path.isdir(pasta_ant)) else resumo_mais_recente()

    if (pasta_ant and os.path.isdir(pasta_ant)) or resumo_ant:
        if resumo_ant:
            print(f"Lendo resumo da extração anterior "
                  f"({os.path.basename(resumo_ant)})...")
            r = pd.read_csv(resumo_ant, encoding="utf-8-sig")
            a = r.set_index(["cod_ibge", "exercicio"])["n_linhas"].rename("ANT")
            print(f"  {a.sum():,} registros | {r.cod_ibge.nunique():,} entes")
            entes_ant = set(r.cod_ibge.astype(int))
        else:
            print(f"Lendo extração anterior ({os.path.basename(pasta_ant)})...")
            ant = ler_pasta(pasta_ant, cols)
            print(f"  {len(ant):,} registros | {ant.cod_ibge.nunique():,} entes")
            entes_ant = set(ant.cod_ibge.astype(int))
            a = ant.groupby(["cod_ibge", "exercicio"]).size().rename("ANT")

        # só faz sentido com a extração concluída, senão acusa os pendentes
        sumiram = sorted(entes_ant - entes_nov) if completa else []
        suspeitos |= set(sumiram)

        b = nov.groupby(["cod_ibge", "exercicio"]).size().rename("NOV")
        m = pd.concat([a, b], axis=1).fillna(0).astype(int).reset_index()
        m = m[m.cod_ibge.isin(entes_nov)]
        zerados = m[(m.ANT > 0) & (m.NOV == 0)]
        quedas = m[(m.ANT > 0) & (m.NOV > 0) & (m.NOV < m.ANT * (1 - QUEDA_LIMITE))]
        novos_dados = m[(m.ANT == 0) & (m.NOV > 0)]

        print("\n" + "=" * 72)
        print("ETAPA 1 — COMPARAÇÃO ESTRUTURAL COM A EXTRAÇÃO ANTERIOR")
        print("=" * 72)
        print(f"  concluídos sem nenhuma linha        : {len(sem_dado):,}")
        print(f"  existiam na anterior e sumiram      : {len(sumiram):,}"
              f"{'' if completa else '   [checagem adiada]'}")
        print(f"  pares (ente,ano) que zeraram        : {len(zerados):,}")
        print(f"  pares com queda > {QUEDA_LIMITE:.0%}              : {len(quedas):,}")
        print(f"  pares com dado novo (não é falha)   : {len(novos_dados):,}")
        if len(zerados):
            print("\n  Zerados — confirmar na etapa 2 se a API também devolve vazio:")
            print(zerados.head(30).to_string(index=False))
        if len(quedas):
            q = quedas.copy()
            q["QUEDA_%"] = (100 * (1 - q.NOV / q.ANT)).round(1)
            print("\n  Quedas:")
            print(q.head(30).to_string(index=False))
    else:
        print("\n[etapa 1 ignorada: nenhuma extração anterior encontrada]")

    # -----------------------------------------------------------------------
    # Etapa 2 — reconsulta na API de todos os pares vazios
    # -----------------------------------------------------------------------
    if args.apenas_estrutural:
        print("\n[etapas 2 e 3 ignoradas: --apenas-estrutural]")
        return

    # As etapas 2 e 3 consomem o mesmo orçamento de 1 req/s do extrator. Rodar
    # as duas em paralelo dobraria a taxa e estouraria o limite da API.
    if not completa:
        print("\n" + "!" * 72)
        print("A extração ainda está em curso "
              f"({len(checkpoint):,}/{TOTAL_ENTES} entes).")
        print("As etapas 2 e 3 consultam a API e dividiriam o limite de 1 req/s")
        print("com o extrator. Espere a extração terminar, ou use")
        print("--apenas-estrutural para rodar só a etapa 1 agora.")
        print("!" * 72)
        return

    print("\nLendo cadastro de entes na API...")
    entes = buscar_entes()
    nomes = {int(e["cod_ibge"]): (e["ente"], e["uf"]) for e in entes}
    print(f"  {len(entes)} entes")

    pares_ok = set(map(tuple, nov[["cod_ibge", "exercicio"]].astype(int)
                       .drop_duplicates().values))
    # um ente ainda não processado não é "vazio", é "pendente"
    vazios = [(cod, ano) for cod in sorted(nomes) if cod in checkpoint
              for ano in ANOS if (cod, ano) not in pares_ok]

    print("\n" + "=" * 72)
    print("ETAPA 2 — RECONSULTA DOS VAZIOS NA API")
    print("=" * 72)
    print(f"  pares vazios a conferir: {len(vazios):,}"
          f"  (~{len(vazios) * INTERVALO_MIN / 60:.0f} min)\n")

    confirmados, com_dado, indecisos = [], [], []
    for i, (cod, ano) in enumerate(vazios, 1):
        nome, uf = nomes.get(cod, ("?", "?"))
        try:
            n_itens = len(buscar_dca(cod, ano))
            erro = ""
        except Exception as e:
            n_itens, erro = -1, str(e)
        reg = {"cod_ibge": cod, "ente": nome, "uf": uf, "exercicio": ano,
               "itens_api": n_itens, "erro": erro}
        if n_itens == 0:
            confirmados.append(reg)
        elif n_itens > 0:
            com_dado.append(reg)
            print(f"  [{i}/{len(vazios)}] FALHA: {nome}/{uf} {ano} -> API tem {n_itens} itens")
        else:
            indecisos.append(reg)
            print(f"  [{i}/{len(vazios)}] INDECISO: {nome}/{uf} {ano} -> {erro[:70]}")
        if i % 50 == 0:
            print(f"  ... {i}/{len(vazios)} ({len(com_dado)} falhas, {len(indecisos)} indecisos)")

    print(f"\n  vazios confirmados pela API (não declarou) : {len(confirmados):,}")
    print(f"  vazios que a API TEM dado (falha)          : {len(com_dado):,}")
    print(f"  indecisos (API não respondeu)              : {len(indecisos):,}")

    pendentes = com_dado + indecisos
    rel = os.path.join(BASE_DIR, "_validacao_vazios.csv")
    pd.DataFrame(confirmados + pendentes).to_csv(rel, index=False, encoding="utf-8-sig")
    print(f"\n  relatório: {os.path.basename(rel)}")

    # -----------------------------------------------------------------------
    # Etapa 3 — correção
    # -----------------------------------------------------------------------
    if not pendentes:
        destino = gravar_resumo(nov, date.today().strftime("%d-%m-%y"))
        print(f"  baseline da próxima rodada: {os.path.basename(destino)}")
        print("\n" + "=" * 72)
        print("RESULTADO: todos os vazios são legítimos. Pode agregar.")
        print("=" * 72)
        return

    if not args.corrigir:
        print("\n" + "=" * 72)
        print(f"RESULTADO: {len(pendentes)} pares precisam de reextração.")
        print("Rode de novo com --corrigir para reextrair antes de agregar.")
        print("=" * 72)
        return

    print("\n" + "=" * 72)
    print("ETAPA 3 — REEXTRAÇÃO DOS PARES COM FALHA")
    print("=" * 72)
    ok = 0
    for reg in pendentes:
        cod, ano, uf = reg["cod_ibge"], reg["exercicio"], reg["uf"]
        destino = caminho_uf(uf)
        print(f"  {reg['ente']}/{uf} {ano}...", end=" ", flush=True)
        try:
            regs = buscar_dca(cod, ano)
        except Exception as e:
            print(f"ERRO: {e}")
            continue
        if not regs:
            print("API devolveu vazio agora — não gravado")
            continue
        if not os.path.exists(destino):
            print(f"ERRO: CSV de destino não existe ({os.path.basename(destino)})")
            continue
        # anexar sem cabeçalho só é seguro com as colunas na mesma ordem do
        # arquivo — a ordem das chaves do JSON não é garantida
        cabecalho = list(pd.read_csv(destino, nrows=0, encoding="utf-8-sig").columns)
        df = pd.DataFrame(regs)
        if set(df.columns) != set(cabecalho):
            print(f"ERRO: colunas divergem (extra={set(df.columns) - set(cabecalho)}, "
                  f"faltando={set(cabecalho) - set(df.columns)})")
            continue
        df[cabecalho].to_csv(destino, mode="a", header=False, index=False,
                            encoding="utf-8-sig")
        print(f"{len(regs)} registros anexados")
        ok += 1

    print(f"\n  reextraídos: {ok}/{len(pendentes)}")
    print("  Rode este script de novo (sem --corrigir) para confirmar que zerou.")


if __name__ == "__main__":
    main()
