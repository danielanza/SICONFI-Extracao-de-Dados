"""
Extrator completo DCA-Anexo I-C - SICONFI
Estados (todos em um CSV) e Municípios (um CSV por UF), anos 2019-2025.

Suporta retomada: se interrompido, basta rodar novamente.
O arquivo _checkpoint.json em DCAs/ registra os entes já concluídos.

Estimativa de tempo: ~12 horas para municípios + ~3 min para estados.

Uso:
    "C:\\Users\\danie\\anaconda3\\python.exe" extrator_dca.py
    "C:\\Users\\danie\\anaconda3\\python.exe" extrator_dca.py --apenas-estados
"""

import sys
import io
import os
import shutil
import json
import time
import argparse
from datetime import datetime

import requests
import pandas as pd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
BASE_URL    = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt/"
ANEXO       = "DCA-Anexo I-C"
ANOS        = list(range(2019, 2026))
OUTPUT_DIR  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "DCAs")
CHECKPOINT  = os.path.join(OUTPUT_DIR, "_checkpoint.json")
FALHAS      = os.path.join(OUTPUT_DIR, "_falhas.json")
INTERVALO_MIN    = 1.05  # segundos entre os INÍCIOS de duas requisições (rate limit: 1 req/s)
DELAY            = 1.1   # segundos de espera extra entre retentativas após erro
MAX_RETRIES      = 3     # tentativas em caso de erro HTTP
INTERVALO_STATUS = 20    # minutos entre relatórios de progresso automáticos

_ultima_requisicao = 0.0

# Pares (ente, ano) cuja requisição não completou após MAX_RETRIES. Sem esse
# registro, um erro de rede é indistinguível de "o ente não declarou": ambos
# resultam em zero linhas no CSV. Persistido em _falhas.json para reextração.
_falhas: list[dict] = []


def registrar_falha(id_ente: int, ano: int, erro: str) -> None:
    _falhas.append({"cod_ibge": id_ente, "exercicio": ano, "erro": erro})
    try:
        with open(FALHAS, "w", encoding="utf-8") as f:
            json.dump(_falhas, f, ensure_ascii=False, indent=2)
    except Exception:
        pass  # nunca interromper a extração por causa do log de falhas


def carregar_falhas() -> None:
    """Preserva as falhas de execuções anteriores (o watchdog reinicia o script)."""
    global _falhas
    if os.path.exists(FALHAS):
        try:
            with open(FALHAS, encoding="utf-8") as f:
                _falhas = json.load(f)
        except Exception:
            _falhas = []


def aguardar_vez() -> None:
    """Espaça as requisições respeitando o limite da API.

    Dorme apenas o tempo que falta para completar INTERVALO_MIN desde o início
    da requisição anterior. Como o tempo de resposta já conta como espaçamento,
    isso mantém a taxa logo abaixo de 1 req/s sem desperdiçar folga — um
    `sleep` fixo após cada resposta somava ao tempo de rede e derrubava a taxa
    efetiva para ~0,5 req/s.
    """
    global _ultima_requisicao
    espera = INTERVALO_MIN - (time.monotonic() - _ultima_requisicao)
    if espera > 0:
        time.sleep(espera)
    _ultima_requisicao = time.monotonic()


# ---------------------------------------------------------------------------
# Utilitários de I/O
# ---------------------------------------------------------------------------
def carregar_checkpoint() -> dict:
    if os.path.exists(CHECKPOINT):
        with open(CHECKPOINT, encoding="utf-8") as f:
            return json.load(f)
    return {"concluidos": [], "inicio": datetime.now().isoformat(), "ultima_atualizacao": None}


def salvar_checkpoint(cp: dict) -> None:
    cp["ultima_atualizacao"] = datetime.now().isoformat()
    with open(CHECKPOINT, "w", encoding="utf-8") as f:
        json.dump(cp, f, ensure_ascii=False, indent=2)


def arquivar_dados_antigos() -> None:
    """Renomeia a pasta DCAs/ para 'DCAs (Dados Antigos - DD-MM-AA)' usando a
    data de início registrada no checkpoint. Se não houver checkpoint ou CSVs,
    não faz nada. Chamada apenas com --reiniciar."""
    if not os.path.isdir(OUTPUT_DIR):
        return
    csvs = [f for f in os.listdir(OUTPUT_DIR) if f.endswith(".csv")]
    if not csvs:
        return

    data_str = "data-desconhecida"
    if os.path.exists(CHECKPOINT):
        try:
            with open(CHECKPOINT, encoding="utf-8") as f:
                cp = json.load(f)
            inicio = datetime.fromisoformat(cp.get("inicio", ""))
            data_str = inicio.strftime("%d-%m-%y")
        except Exception:
            pass

    pasta_pai = os.path.dirname(OUTPUT_DIR)
    nome_arquivo = f"DCAs (Dados Antigos - {data_str})"
    destino = os.path.join(pasta_pai, nome_arquivo)

    # Garante nome único se a pasta destino já existir
    sufixo = 1
    destino_final = destino
    while os.path.exists(destino_final):
        destino_final = f"{destino} ({sufixo})"
        sufixo += 1

    shutil.move(OUTPUT_DIR, destino_final)
    print(f"Dados anteriores arquivados em: {os.path.basename(destino_final)}")


def caminho_estados() -> str:
    return os.path.join(OUTPUT_DIR, "Estados_DCA_AnexoIC_2019_2025.csv")


def caminho_municipios(uf: str) -> str:
    return os.path.join(OUTPUT_DIR, f"Municipios_{uf}_DCA_AnexoIC_2019_2025.csv")


def salvar_csv(df: pd.DataFrame, caminho: str) -> None:
    """Cria o arquivo com cabeçalho na primeira vez; depois só acrescenta linhas."""
    modo    = "a" if os.path.exists(caminho) else "w"
    header  = not os.path.exists(caminho)
    df.to_csv(caminho, mode=modo, header=header, index=False, encoding="utf-8-sig")


# ---------------------------------------------------------------------------
# Chamadas à API
# ---------------------------------------------------------------------------
def buscar_entes() -> pd.DataFrame:
    """Retorna todos os entes da federação (com paginação por segurança)."""
    url = BASE_URL + "entes"
    todos = []
    while url:
        aguardar_vez()
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        dados = r.json()
        todos.extend(dados.get("items", []))
        links = dados.get("links", [])
        next_url = next((lk["href"] for lk in links if lk.get("rel") == "next"), None)
        url = next_url if dados.get("hasMore") else None
    return pd.DataFrame(todos)


def buscar_dca(id_ente: int, ano: int) -> list[dict]:
    """Busca dados DCA para um ente/ano com paginação e retentativas."""
    params = {"an_exercicio": ano, "no_anexo": ANEXO, "id_ente": id_ente}
    url = BASE_URL + "dca"
    registros = []

    while url:
        for tentativa in range(1, MAX_RETRIES + 1):
            try:
                aguardar_vez()
                r = requests.get(url, params=params, timeout=30)
                r.raise_for_status()
                dados = r.json()
                break
            except Exception as e:
                if tentativa == MAX_RETRIES:
                    print(f"      ERRO após {MAX_RETRIES} tentativas "
                          f"(ente {id_ente}, ano {ano}): {e}")
                    registrar_falha(id_ente, ano, str(e))
                    return registros
                time.sleep(DELAY * tentativa)
        else:
            registrar_falha(id_ente, ano, "retentativas esgotadas")
            return registros

        registros.extend(dados.get("items", []))
        links = dados.get("links", [])
        next_url = next((lk["href"] for lk in links if lk.get("rel") == "next"), None)
        url = next_url if dados.get("hasMore") else None
        params = {}  # já embutido no next_url

    return registros


# ---------------------------------------------------------------------------
# Processamento de um ente (todos os anos)
# ---------------------------------------------------------------------------
def processar_ente(id_ente: int, nome: str, caminho: str) -> int:
    """Busca todos os anos de um ente e salva no CSV indicado. Retorna total de registros."""
    todos = []
    for ano in ANOS:
        registros = buscar_dca(id_ente, ano)
        todos.extend(registros)
    if todos:
        salvar_csv(pd.DataFrame(todos), caminho)
    return len(todos)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apenas-estados", action="store_true",
                        help="Extrai somente os estados (ignora municípios)")
    parser.add_argument("--reiniciar", action="store_true",
                        help="Arquiva os dados anteriores e começa extração do zero")
    args = parser.parse_args()

    if args.reiniciar:
        arquivar_dados_antigos()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    carregar_falhas()
    cp = carregar_checkpoint()
    concluidos = set(cp["concluidos"])

    inicio_geral = datetime.now()
    print(f"Inicio: {inicio_geral.strftime('%Y-%m-%d %H:%M:%S')}")
    if concluidos:
        print(f"Retomando — {len(concluidos)} entes já concluídos anteriormente.")

    # -----------------------------------------------------------------------
    # Busca lista de entes
    # -----------------------------------------------------------------------
    print("\nBuscando lista de entes da federação...")
    df_entes = buscar_entes()

    estados    = df_entes[df_entes["esfera"].isin(["E", "D"])].copy()
    municipios = df_entes[df_entes["esfera"] == "M"].copy()

    print(f"  Estados (E+DF): {len(estados)}")
    print(f"  Municípios:     {len(municipios)}")

    total_registros = 0
    total_entes_processados = 0
    ultimo_relatorio = datetime.now()

    # -----------------------------------------------------------------------
    # Estados
    # -----------------------------------------------------------------------
    print(f"\n{'='*60}")
    print(f"ESTADOS — {len(estados)} entes × {len(ANOS)} anos")
    print(f"{'='*60}")

    caminho_est = caminho_estados()
    for i, row in enumerate(estados.itertuples(), 1):
        id_ente = int(row.cod_ibge)
        nome    = row.ente
        if id_ente in concluidos:
            print(f"  [{i:02d}/{len(estados)}] {nome} — já concluído, pulando.")
            continue
        print(f"  [{i:02d}/{len(estados)}] {nome} (IBGE {id_ente})...", end=" ", flush=True)
        n = processar_ente(id_ente, nome, caminho_est)
        print(f"{n} registros")
        total_registros += n
        total_entes_processados += 1
        concluidos.add(id_ente)
        cp["concluidos"] = list(concluidos)
        salvar_checkpoint(cp)

    print(f"\nEstados concluídos. Arquivo: {caminho_est}")

    if args.apenas_estados:
        print("\nModo --apenas-estados ativo. Encerrando sem processar municípios.")
        _imprimir_resumo(inicio_geral, total_entes_processados, total_registros)
        return

    # -----------------------------------------------------------------------
    # Municípios (agrupados por UF)
    # -----------------------------------------------------------------------
    ufs = sorted(municipios["uf"].unique())
    total_municipios = len(municipios)
    idx_global = 0
    intervalo_seg = INTERVALO_STATUS * 60

    print(f"\n{'='*60}")
    print(f"MUNICIPIOS — {total_municipios} entes x {len(ANOS)} anos, agrupados por UF")
    print(f"Estimativa de tempo restante: ~{_estimar_horas(municipios, concluidos)}")
    print(f"Relatorio de progresso a cada {INTERVALO_STATUS} minutos.")
    print(f"{'='*60}")

    for uf in ufs:
        df_uf = municipios[municipios["uf"] == uf]
        caminho_mun = caminho_municipios(uf)
        pendentes_uf = [r for r in df_uf.itertuples() if int(r.cod_ibge) not in concluidos]

        print(f"\n  UF: {uf} — {len(df_uf)} municipios ({len(pendentes_uf)} pendentes)")

        for row in df_uf.itertuples():
            idx_global += 1
            id_ente = int(row.cod_ibge)
            nome    = row.ente
            if id_ente in concluidos:
                continue
            pct = 100 * idx_global / total_municipios
            print(f"    [{idx_global:5d}/{total_municipios}] {pct:5.1f}% {nome[:35]:<35}...",
                  end=" ", flush=True)
            n = processar_ente(id_ente, nome, caminho_mun)
            print(f"{n} reg")
            total_registros += n
            total_entes_processados += 1
            concluidos.add(id_ente)
            cp["concluidos"] = list(concluidos)
            salvar_checkpoint(cp)

            # Relatorio a cada INTERVALO_STATUS minutos
            if (datetime.now() - ultimo_relatorio).total_seconds() >= intervalo_seg:
                ultimo_relatorio = _relatorio_progresso(
                    inicio_geral, ultimo_relatorio,
                    total_entes_processados, total_municipios,
                    total_registros, uf, nome,
                )

        if os.path.exists(caminho_mun):
            linhas_uf = sum(1 for _ in open(caminho_mun, encoding="utf-8-sig", errors="replace")) - 1
            print(f"  -> {caminho_mun}  ({linhas_uf} linhas)")

    _imprimir_resumo(inicio_geral, total_entes_processados, total_registros)


def _estimar_horas(municipios: pd.DataFrame, concluidos: set) -> str:
    pendentes = len([r for r in municipios.itertuples() if int(r.cod_ibge) not in concluidos])
    segundos  = pendentes * len(ANOS) * INTERVALO_MIN
    horas     = int(segundos // 3600)
    minutos   = int((segundos % 3600) // 60)
    return f"~{horas}h {minutos}min ({pendentes} municípios pendentes)"


def _relatorio_progresso(
    inicio: datetime,
    ultimo_relatorio: datetime,
    entes_processados: int,
    total_entes: int,
    registros: int,
    uf_atual: str,
    municipio_atual: str,
) -> datetime:
    agora   = datetime.now()
    decorrido = agora - inicio
    h, rem  = divmod(int(decorrido.total_seconds()), 3600)
    m, s    = divmod(rem, 60)

    pct = 100 * entes_processados / total_entes if total_entes else 0

    # Estima tempo restante com base na velocidade atual
    segundos_por_ente = decorrido.total_seconds() / entes_processados if entes_processados else 0
    restantes = total_entes - entes_processados
    eta_seg   = int(segundos_por_ente * restantes)
    eh, erem  = divmod(eta_seg, 3600)
    em, _     = divmod(erem, 60)
    eta_str   = f"{eh}h {em:02d}min" if eta_seg > 0 else "calculando..."

    print(f"\n{'#'*60}")
    print(f"  PROGRESSO — {agora.strftime('%H:%M:%S')}")
    print(f"  Tempo decorrido   : {h:02d}h {m:02d}min {s:02d}s")
    print(f"  Entes concluídos  : {entes_processados:,} / {total_entes:,}  ({pct:.1f}%)")
    print(f"  Registros salvos  : {registros:,}")
    print(f"  Processando agora : {municipio_atual} ({uf_atual})")
    print(f"  Tempo restante    : ~{eta_str}")
    print(f"{'#'*60}\n")

    return agora


def _imprimir_resumo(inicio: datetime, entes: int, registros: int) -> None:
    duracao = datetime.now() - inicio
    h, rem  = divmod(int(duracao.total_seconds()), 3600)
    m, s    = divmod(rem, 60)
    print(f"\n{'='*60}")
    print(f"EXTRAÇÃO CONCLUÍDA")
    print(f"  Entes processados nesta execução : {entes}")
    print(f"  Registros salvos nesta execução  : {registros:,}")
    print(f"  Tempo decorrido                  : {h:02d}h {m:02d}min {s:02d}s")
    print(f"  Arquivos em: {OUTPUT_DIR}")
    if _falhas:
        print(f"  ATENÇÃO — requisições falhas     : {len(_falhas)} "
              f"(ver {os.path.basename(FALHAS)}; reextrair antes de agregar)")
    else:
        print(f"  Requisições falhas               : nenhuma")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
