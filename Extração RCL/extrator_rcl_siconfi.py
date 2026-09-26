"""
Extrator RREO-Anexo 03 (Receita Corrente Líquida) - SICONFI
Rubricas extraídas (coluna "TOTAL (ÚLTIMOS 12 MESES)" do 6º bimestre = valor anual):
    Estados    -> ICMS
    DF         -> ICMS e ISS
    Municípios -> ISS e Cota-Parte do ICMS

Extração independente da DCA: nada fora da pasta "Extração RCL" é lido ou alterado.

Suporta retomada: se interrompido, basta rodar novamente. O progresso fica em
_parcial/ (status.csv = um registro por ente/ano; valores.csv = valores extraídos).

Saída: RCL_SICONFI_<ano_ini>_<ano_fim>.xlsx
    aba RCL          -> esfera | cod_ibge | ente | tipo_rec | ano | valor
    aba Sem_Valores  -> ente/ano/rubrica sem valor informado, com o motivo

Uso:
    python extrator_rcl_siconfi.py                      # todos os entes, 2019-2025
    python extrator_rcl_siconfi.py --teste              # só BA e Salvador
    python extrator_rcl_siconfi.py --entes 29 2927408   # entes específicos (cód. IBGE)
    python extrator_rcl_siconfi.py --anos 2019 2026     # outro intervalo de anos
    python extrator_rcl_siconfi.py --reiniciar          # arquiva a extração anterior em
                                                        # "Dados Antigos/" e reextrai tudo
"""

import sys
import io
import os
import time
import shutil
import argparse
from datetime import datetime

import requests
import pandas as pd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)

# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
BASE_URL      = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt/"
ANEXO         = "RREO-Anexo 03"
PERIODO       = 6            # 6º bimestre = relatório anual
TIPOS_DEMONSTRATIVO = ["RREO", "RREO Simplificado"]  # em ordem de preferência
ANO_INICIAL   = 2019
ANO_FINAL     = 2025         # 2026 entra quando o 6º bimestre estiver fechado
PASTA         = os.path.dirname(os.path.abspath(__file__))
LOG_ARQ       = os.path.join(PASTA, "_log_rcl.txt")
PASTA_ANTIGOS = os.path.join(PASTA, "Dados Antigos")
INTERVALO_MIN = 1.05         # segundos entre inícios de requisições (limite da API: 1 req/s)
MAX_RETRIES   = 3            # tentativas por requisição
RODADAS_ERRO  = 3            # rodadas extras para pares que terminaram em erro
PAUSA_QUEDA   = 300          # segundos de pausa após muitos erros seguidos (API/rede fora)
ERROS_SEGUIDOS_MAX = 10
INTERVALO_STATUS   = 200     # pares entre linhas de progresso no log

ENTES_TESTE = [29, 2927408]  # Estado da Bahia e Salvador

COD_ICMS       = "ICMSLiquidoExcetoTransferenciasEFUNDEB"
COD_ISS        = "ISSLiquidoExcetoTransferenciasEFUNDEB"
COD_COTA_ICMS  = "RREO3CotaParteDoICMS"

# Por esfera do cadastro /entes: (co_esfera na consulta RREO, rótulo de saída, rubricas)
# O DF é cadastrado como "D", mas publica o RREO como esfera "E", com ICMS e ISS.
ESFERAS = {
    "E": ("E", "Estado",    {COD_ICMS: "ICMS"}),
    "D": ("E", "DF",        {COD_ICMS: "ICMS", COD_ISS: "ISS"}),
    "M": ("M", "Municipio", {COD_ISS: "ISS", COD_COTA_ICMS: "Cota-Parte do ICMS"}),
}
ORDEM_ESFERA = {"Estado": 0, "DF": 1, "Municipio": 2}

# Status de cada par (ente, ano) em status.csv
ST_OK        = "OK"            # anexo retornado (rubricas podem estar ausentes; ver valores)
ST_VAZIO     = "SEM_RREO"      # API respondeu sem linhas — ainda não reconferido
ST_VAZIO_CONF = "SEM_RREO_CONF" # vazio confirmado por uma segunda consulta
ST_ERRO      = "ERRO"          # requisição falhou após MAX_RETRIES
CONCLUIDOS   = {ST_OK, ST_VAZIO_CONF}

_ultima_requisicao = 0.0


def log(msg: str) -> None:
    linha = f"[{datetime.now():%d/%m %H:%M:%S}] {msg}"
    print(linha)
    try:
        with open(LOG_ARQ, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except Exception:
        pass


def aguardar_vez() -> None:
    global _ultima_requisicao
    espera = INTERVALO_MIN - (time.monotonic() - _ultima_requisicao)
    if espera > 0:
        time.sleep(espera)
    _ultima_requisicao = time.monotonic()


# ---------------------------------------------------------------------------
# Chamadas à API
# ---------------------------------------------------------------------------
def get_paginado(url: str, params: dict) -> list[dict]:
    itens: list[dict] = []
    while url:
        for tentativa in range(1, MAX_RETRIES + 1):
            aguardar_vez()
            try:
                r = requests.get(url, params=params, timeout=60)
                r.raise_for_status()
                dados = r.json()
                break
            except Exception as e:
                if tentativa == MAX_RETRIES:
                    raise RuntimeError(str(e)[:300]) from e
                time.sleep(2 * tentativa)
        itens.extend(dados.get("items", []))
        links = dados.get("links", [])
        next_url = next((lk["href"] for lk in links if lk.get("rel") == "next"), None)
        url = next_url if dados.get("hasMore") else None
        params = {}  # já embutido no next_url
    return itens


def buscar_entes() -> pd.DataFrame:
    df = pd.DataFrame(get_paginado(BASE_URL + "entes", {}))
    df = df[df["esfera"].isin(ESFERAS)].copy()
    df["cod_ibge"] = df["cod_ibge"].astype(int)
    return df[["cod_ibge", "ente", "uf", "esfera"]]


def buscar_rreo(co_esfera: str, id_ente: int, ano: int) -> tuple[str, list[dict]]:
    """Retorna (tipo de demonstrativo, linhas do Anexo 03).

    Municípios com menos de 50 mil habitantes podem entregar o "RREO Simplificado",
    que também contém o Anexo 03 com os mesmos códigos de conta. Ele só é consultado
    quando o RREO completo não existe.
    """
    for tipo in TIPOS_DEMONSTRATIVO:
        params = {
            "an_exercicio": ano,
            "nr_periodo": PERIODO,
            "co_tipo_demonstrativo": tipo,
            "no_anexo": ANEXO,
            "co_esfera": co_esfera,
            "id_ente": id_ente,
        }
        itens = get_paginado(BASE_URL + "rreo", params)
        if itens:
            return tipo, itens
    return "", []


# ---------------------------------------------------------------------------
# Persistência do progresso (_parcial/)
# ---------------------------------------------------------------------------
class Progresso:
    def __init__(self, pasta: str):
        self.pasta = pasta
        os.makedirs(pasta, exist_ok=True)
        self.arq_status = os.path.join(pasta, "status.csv")
        self.arq_valores = os.path.join(pasta, "valores.csv")

    def _append(self, caminho: str, linhas: list[dict]) -> None:
        if not linhas:
            return
        df = pd.DataFrame(linhas)
        # O OneDrive bloqueia o arquivo por instantes enquanto sincroniza:
        # insiste por até ~2 min antes de desistir.
        for tentativa in range(1, 31):
            try:
                novo = not os.path.exists(caminho)
                df.to_csv(caminho, mode="a", header=novo, index=False, encoding="utf-8-sig")
                return
            except PermissionError:
                if tentativa == 30:
                    raise
                time.sleep(min(tentativa, 5))

    def gravar(self, status: dict, valores: list[dict]) -> None:
        # valores antes do status: se cair entre os dois, o par é refeito e as
        # duplicatas de valores são removidas na consolidação (keep="last").
        self._append(self.arq_valores, valores)
        self._append(self.arq_status, [status])

    def status_atual(self) -> dict:
        """(cod_ibge, ano) -> último status gravado."""
        if not os.path.exists(self.arq_status):
            return {}
        df = self._ler(self.arq_status)
        return {(int(r.cod_ibge), int(r.ano)): r.status for r in df.itertuples()}

    @staticmethod
    def _ler(caminho: str) -> pd.DataFrame:
        for tentativa in range(1, 31):
            try:
                return pd.read_csv(caminho, encoding="utf-8-sig")
            except PermissionError:
                if tentativa == 30:
                    raise
                time.sleep(min(tentativa, 5))

    def ler_status(self) -> pd.DataFrame:
        df = self._ler(self.arq_status)
        return df.drop_duplicates(["cod_ibge", "ano"], keep="last")

    def ler_valores(self) -> pd.DataFrame:
        cols = ["esfera", "cod_ibge", "ente", "tipo_rec", "ano", "valor"]
        if not os.path.exists(self.arq_valores):
            return pd.DataFrame(columns=cols)
        df = self._ler(self.arq_valores)
        return df.drop_duplicates(["cod_ibge", "ano", "tipo_rec"], keep="last")[cols]


# ---------------------------------------------------------------------------
# Processamento de um par (ente, ano)
# ---------------------------------------------------------------------------
def extrair_valores(itens: list[dict], rubricas: dict) -> tuple[str, list[tuple[str, float]]]:
    """Retorna (instituicao, [(tipo_rec, valor), ...]) da coluna TOTAL (ÚLTIMOS 12 MESES).

    Rubricas ausentes não entram na lista; valor None indica linha sem valor.
    """
    df = pd.DataFrame(itens)
    # Alguns entes publicam mais de um rótulo; o "Padrão" é o demonstrativo principal.
    if "Padrão" in df["rotulo"].unique():
        df = df[df["rotulo"] == "Padrão"]
    instituicao = df["instituicao"].iloc[0]
    df = df[df["cod_conta"].isin(rubricas)
            & df["coluna"].str.upper().str.startswith("TOTAL (ÚLTIMOS 12 MESES")]
    saida = []
    for cod, nome in rubricas.items():
        linhas = df[df["cod_conta"] == cod]
        if not linhas.empty:
            v = linhas["valor"].iloc[0]
            saida.append((nome, None if pd.isna(v) else float(v)))
    return instituicao, saida


def processar_par(ente: pd.Series, ano: int, prog: Progresso, reconferencia: bool) -> str:
    co_esfera, rotulo, rubricas = ESFERAS[ente.esfera]
    agora = datetime.now().isoformat(timespec="seconds")
    base = {"esfera": rotulo, "cod_ibge": ente.cod_ibge, "ano": ano, "consultado_em": agora}
    try:
        tipo, itens = buscar_rreo(co_esfera, ente.cod_ibge, ano)
    except Exception as e:
        prog.gravar({**base, "status": ST_ERRO, "demonstrativo": "", "instituicao": "",
                     "n_itens": 0, "detalhe": str(e)}, [])
        return ST_ERRO

    if not itens:
        st = ST_VAZIO_CONF if reconferencia else ST_VAZIO
        prog.gravar({**base, "status": st, "demonstrativo": "", "instituicao": "",
                     "n_itens": 0, "detalhe": ""}, [])
        return st

    instituicao, vals = extrair_valores(itens, rubricas)
    valores = [{"esfera": rotulo, "cod_ibge": ente.cod_ibge, "ente": instituicao,
                "tipo_rec": nome, "ano": ano, "valor": v} for nome, v in vals]
    prog.gravar({**base, "status": ST_OK, "demonstrativo": tipo, "instituicao": instituicao,
                 "n_itens": len(itens), "detalhe": ""}, valores)
    return ST_OK


def rodada(pares: list, prog: Progresso, titulo: str, reconferencia: bool = False) -> None:
    if not pares:
        return
    log(f"{titulo}: {len(pares)} pares ente/ano")
    t0 = time.monotonic()
    erros_seguidos = 0
    cont = {ST_OK: 0, ST_VAZIO: 0, ST_VAZIO_CONF: 0, ST_ERRO: 0}
    for i, (ente, ano) in enumerate(pares, 1):
        st = processar_par(ente, ano, prog, reconferencia)
        cont[st] += 1
        erros_seguidos = erros_seguidos + 1 if st == ST_ERRO else 0
        if erros_seguidos >= ERROS_SEGUIDOS_MAX:
            log(f"  {erros_seguidos} erros seguidos (último: {ente.cod_ibge}/{ano}). "
                f"Pausa de {PAUSA_QUEDA}s — API ou rede indisponível?")
            time.sleep(PAUSA_QUEDA)
            erros_seguidos = 0
        if i % INTERVALO_STATUS == 0 or i == len(pares):
            dec = time.monotonic() - t0
            rest = dec / i * (len(pares) - i)
            log(f"  {i}/{len(pares)} ({i / len(pares):.1%}) | OK {cont[ST_OK]} | "
                f"vazios {cont[ST_VAZIO] + cont[ST_VAZIO_CONF]} | erros {cont[ST_ERRO]} | "
                f"restante ~{rest / 3600:.1f}h")


# ---------------------------------------------------------------------------
# Consolidação
# ---------------------------------------------------------------------------
def consolidar(prog: Progresso, entes: pd.DataFrame, anos: list[int], saida: str) -> None:
    status = prog.ler_status()
    valores = prog.ler_valores()
    valores = valores[valores["ano"].isin(anos) & valores["cod_ibge"].isin(entes["cod_ibge"])]

    # Nome da instituição para entes sem RREO num ano: usa o de outro ano; senão o cadastro.
    nomes = (status[status["instituicao"].fillna("") != ""]
             .sort_values("ano").groupby("cod_ibge")["instituicao"].last())

    def nome(e) -> str:
        if e.cod_ibge in nomes.index:
            return nomes[e.cod_ibge]
        return e.ente if e.esfera != "M" else f"{e.ente} - {e.uf}"

    idx_status = {(int(r.cod_ibge), int(r.ano)): r for r in status.itertuples()}
    idx_valor = {(int(r.cod_ibge), int(r.ano), r.tipo_rec): r.valor for r in valores.itertuples()}

    pend = []
    for e in entes.itertuples():
        _, rotulo, rubricas = ESFERAS[e.esfera]
        for ano in anos:
            s = idx_status.get((e.cod_ibge, ano))
            st = s.status if s is not None else None
            for tipo in rubricas.values():
                if st in (ST_VAZIO, ST_VAZIO_CONF):
                    motivo = "RREO-Anexo 03 do 6º bimestre não disponível na API (nem RREO Simplificado)"
                elif st == ST_OK:
                    if (e.cod_ibge, ano, tipo) not in idx_valor:
                        motivo = "Rubrica não informada no demonstrativo"
                    elif pd.isna(idx_valor[(e.cod_ibge, ano, tipo)]):
                        motivo = "Rubrica sem valor"
                    elif idx_valor[(e.cod_ibge, ano, tipo)] == 0:
                        motivo = "Valor informado igual a zero"
                    else:
                        continue
                else:
                    motivo = "Erro na extração — rodar o script novamente"
                pend.append({"esfera": rotulo, "cod_ibge": e.cod_ibge, "ente": nome(e),
                             "uf": e.uf if e.esfera == "M" else "", "tipo_rec": tipo,
                             "ano": ano, "motivo": motivo})

    rcl = valores.dropna(subset=["valor"]).copy()
    rcl["_o"] = rcl["esfera"].map(ORDEM_ESFERA)
    rcl = rcl.sort_values(["_o", "cod_ibge", "tipo_rec", "ano"]).drop(columns="_o")
    rcl["cod_ibge"] = rcl["cod_ibge"].astype(int)
    rcl["ano"] = rcl["ano"].astype(int)

    cols_pend = ["esfera", "cod_ibge", "ente", "uf", "tipo_rec", "ano", "motivo"]
    pend = pd.DataFrame(pend, columns=cols_pend)
    if not pend.empty:
        pend["_o"] = pend["esfera"].map(ORDEM_ESFERA)
        pend = pend.sort_values(["_o", "cod_ibge", "tipo_rec", "ano"]).drop(columns="_o")

    with pd.ExcelWriter(saida, engine="openpyxl") as xw:
        rcl.to_excel(xw, sheet_name="RCL", index=False)
        pend.to_excel(xw, sheet_name="Sem_Valores", index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for col in ws.columns:
                larg = max(len(str(c.value)) if c.value is not None else 0 for c in col[:500])
                ws.column_dimensions[col[0].column_letter].width = min(max(larg + 2, 10), 60)
        for c in xw.book["RCL"]["F"][1:]:
            c.number_format = "#,##0.00"

    log(f"Planilha gerada: {saida}")
    log(f"  RCL: {len(rcl)} linhas | Sem_Valores: {len(pend)} linhas")
    if not pend.empty:
        for motivo, n in pend["motivo"].value_counts().items():
            log(f"    {motivo}: {n}")


# ---------------------------------------------------------------------------
# Histórico
# ---------------------------------------------------------------------------
def arquivar_extracao_anterior(pasta_parcial: str) -> None:
    """Move a extração anterior para "Dados Antigos/Extração DD-MM-AA/".

    Leva o progresso (_parcial/), as planilhas consolidadas e o log. A data é a
    da extração arquivada (última gravação da planilha ou do progresso), não a de hoje.
    """
    itens = [pasta_parcial, LOG_ARQ] + [
        os.path.join(PASTA, f) for f in os.listdir(PASTA)
        if f.startswith("RCL_SICONFI_") and f.endswith(".xlsx") and "_teste" not in f
    ]
    itens = [i for i in itens if os.path.exists(i)]
    if not itens:
        return
    data = datetime.fromtimestamp(max(os.path.getmtime(i) for i in itens))
    destino = os.path.join(PASTA_ANTIGOS, f"Extração {data:%d-%m-%y}")
    if os.path.exists(destino):
        destino += f" {data:%H%M}"
    os.makedirs(destino)
    for i in itens:
        shutil.move(i, os.path.join(destino, os.path.basename(i)))
    log(f"Extração anterior arquivada em: {destino}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anos", nargs=2, type=int, default=[ANO_INICIAL, ANO_FINAL],
                    metavar=("INICIO", "FIM"))
    ap.add_argument("--teste", action="store_true", help="apenas Estado da Bahia e Salvador")
    ap.add_argument("--entes", nargs="+", type=int, help="códigos IBGE específicos")
    ap.add_argument("--reiniciar", action="store_true",
                    help="arquiva o progresso atual e reextrai tudo do zero")
    args = ap.parse_args()
    anos = list(range(args.anos[0], args.anos[1] + 1))

    filtro = ENTES_TESTE if args.teste else args.entes
    sufixo = "_teste" if filtro else ""
    pasta_parcial = os.path.join(PASTA, f"_parcial{sufixo}")
    saida = os.path.join(PASTA, f"RCL_SICONFI{sufixo}_{anos[0]}_{anos[-1]}.xlsx")

    if args.reiniciar:
        if filtro:
            if os.path.exists(pasta_parcial):
                shutil.rmtree(pasta_parcial)
        else:
            arquivar_extracao_anterior(pasta_parcial)

    prog = Progresso(pasta_parcial)
    log(f"=== Extração RREO-Anexo 03 | 6º bimestre | {anos[0]}-{anos[-1]} ===")

    entes = buscar_entes()
    if filtro:
        entes = entes[entes["cod_ibge"].isin(filtro)]
    entes["_o"] = entes["esfera"].map({"E": 0, "D": 1, "M": 2})
    entes = entes.sort_values(["_o", "uf", "cod_ibge"]).drop(columns="_o").reset_index(drop=True)
    log(f"Entes: {len(entes)} ({(entes.esfera == 'E').sum()} estados, "
        f"{(entes.esfera == 'D').sum()} DF, {(entes.esfera == 'M').sum()} municípios)")

    todos = [(e, ano) for _, e in entes.iterrows() for ano in anos]

    def pendentes(aceitos: set) -> list:
        st = prog.status_atual()
        return [(e, a) for e, a in todos if st.get((e.cod_ibge, a)) not in aceitos]

    # 1) Extração principal (pula o que já foi concluído ou aguarda reconferência)
    rodada(pendentes(CONCLUIDOS | {ST_VAZIO}), prog, "Extração principal")

    # 2) Reprocessa erros e pares sem registro (a sincronização do OneDrive já
    #    descartou linhas recém-gravadas em status.csv)
    for n in range(1, RODADAS_ERRO + 1):
        erros = pendentes(CONCLUIDOS | {ST_VAZIO})
        if not erros:
            break
        time.sleep(30)
        rodada(erros, prog, f"Reprocessamento de erros ({n}/{RODADAS_ERRO})")

    # 3) Reconsulta os vazios: um vazio só é aceito depois de confirmado duas vezes,
    #    para que uma falha momentânea da API não pareça "RREO não entregue".
    st = prog.status_atual()
    vazios = [(e, a) for e, a in todos if st.get((e.cod_ibge, a)) == ST_VAZIO]
    rodada(vazios, prog, "Reconferência dos vazios", reconferencia=True)

    # 4) Reconsulta os pares entregues com rubrica ausente: a sincronização do
    #    OneDrive já descartou linhas recém-gravadas em valores.csv.
    st = prog.status_atual()
    vals = prog.ler_valores()
    tem = set(zip(vals["cod_ibge"].astype(int), vals["ano"].astype(int), vals["tipo_rec"]))
    incompletos = [(e, a) for e, a in todos if st.get((e.cod_ibge, a)) == ST_OK
                   and any((e.cod_ibge, a, t) not in tem for t in ESFERAS[e.esfera][2].values())]
    rodada(incompletos, prog, "Reconferência das rubricas ausentes")

    consolidar(prog, entes, anos, saida)

    st = prog.status_atual()
    restantes = [p for p in todos if st.get((p[0].cod_ibge, p[1])) not in CONCLUIDOS]
    if restantes:
        log(f"ATENÇÃO: {len(restantes)} pares ainda com erro. Rode o script novamente para reprocessá-los.")
    log("=== Fim ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
