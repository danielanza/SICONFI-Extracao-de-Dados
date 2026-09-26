"""
Compara duas versões da planilha de agregação do SICONFI (aba SICONFI).

Mostra quantos entes retificaram valores entre duas extrações, o delta por
métrica, por ano e por esfera, e lista as linhas que apareceram ou sumiram.

Critério para "alterado": diferença acima de 1 centavo OU o dado ter aparecido /
desaparecido. Célula vazia significa que o ente não declarou aquela receita, e
não zero — por isso vazio↔número conta como alteração e não é tratado como 0.

Uso (padrão: compara a versão atual com a mais recente do histórico):
    "C:\\Users\\danie\\anaconda3\\python.exe" comparar_versoes_siconfi.py

    "C:\\Users\\danie\\anaconda3\\python.exe" comparar_versoes_siconfi.py \\
        --antiga "Siconfi Compilado(Antigos)/SICONFI_DCA_Receitas_2019_2025 (09-09-26).xlsx" \\
        --nova   "SICONFI_DCA_Receitas_2019_2025.xlsx"
"""

import argparse
import glob
import io
import os
import re
import sys
from datetime import date

import pandas as pd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HISTORICO = os.path.join(BASE_DIR, "Siconfi Compilado(Antigos)")
ATUAL = os.path.join(BASE_DIR, "SICONFI_DCA_Receitas_2019_2025.xlsx")

METRICAS = ["ICMS", "COTA_EST", "ISS", "COTA_MUN", "COMPEN_FIN", "COTA_COMPEN_FIN"]
CHAVE = ["ANO", "COD_IBGE"]
TOL = 0.01


def versao_mais_recente() -> str | None:
    """Pega a planilha arquivada com a data mais recente no nome (DD-MM-AA)."""
    cands = glob.glob(os.path.join(HISTORICO, "SICONFI_DCA_Receitas_2019_2025 (*).xlsx"))
    def chave(p):
        m = re.search(r"\((\d{2})-(\d{2})-(\d{2})\)", os.path.basename(p))
        return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (0, 0, 0)
    return max(cands, key=chave) if cands else None


def rotulo(caminho: str) -> str:
    m = re.search(r"\((\d{2}-\d{2}-\d{2})\)", os.path.basename(caminho))
    return m.group(1) if m else "atual"


def carregar(caminho: str, sufixo: str) -> pd.DataFrame:
    df = pd.read_excel(caminho, sheet_name="SICONFI")
    df = df[CHAVE + ["ENTE", "ESFERA"] + METRICAS].copy()
    return df.rename(columns={m: f"{m}{sufixo}" for m in METRICAS})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--antiga", default=None)
    ap.add_argument("--nova", default=None)
    ap.add_argument("--saida", default=None)
    args = ap.parse_args()

    p_ant = os.path.join(BASE_DIR, args.antiga) if args.antiga else versao_mais_recente()
    p_nov = os.path.join(BASE_DIR, args.nova) if args.nova else ATUAL
    if not p_ant or not os.path.exists(p_ant):
        sys.exit("Versão antiga não encontrada. Use --antiga.")
    if not os.path.exists(p_nov):
        sys.exit(f"Versão nova não encontrada: {p_nov}")

    r_ant, r_nov = rotulo(p_ant), rotulo(p_nov)
    if r_nov == "atual":
        r_nov = date.today().strftime("%d-%m-%y")
    saida = args.saida or os.path.join(
        HISTORICO, f"Comparativo_SICONFI ({r_ant}) x ({r_nov}).xlsx")

    print(f"Antiga : {os.path.basename(p_ant)}")
    print(f"Nova   : {os.path.basename(p_nov)}\n")

    ant = carregar(p_ant, "_ANT")
    nov = carregar(p_nov, "_NOV")
    print(f"  antiga: {len(ant):,} linhas")
    print(f"  nova  : {len(nov):,} linhas")

    m = ant.merge(nov, on=CHAVE, how="outer", suffixes=("_a", "_b"), indicator=True)
    so_antigo = m[m["_merge"] == "left_only"].copy()
    so_novo = m[m["_merge"] == "right_only"].copy()
    ambos = m[m["_merge"] == "both"].copy()
    ambos["ENTE"] = ambos["ENTE_b"].fillna(ambos["ENTE_a"])
    ambos["ESFERA"] = ambos["ESFERA_b"].fillna(ambos["ESFERA_a"])

    alteradas = pd.Series(False, index=ambos.index)
    resumo = []
    for met in METRICAS:
        a, b = ambos[f"{met}_ANT"], ambos[f"{met}_NOV"]
        dif = b.fillna(0) - a.fillna(0)
        mudou = (dif.abs() > TOL) | (a.isna() != b.isna())
        ambos[f"{met}_DIF"] = dif.where(mudou)
        alteradas |= mudou
        resumo.append({
            "METRICA": met, "ENTES_ANO_ALTERADOS": int(mudou.sum()),
            "SOMA_ANTIGA": a.sum(), "SOMA_NOVA": b.sum(),
            "DELTA": b.sum() - a.sum(),
            "DELTA_%": (100 * (b.sum() - a.sum()) / a.sum()) if a.sum() else float("nan"),
        })

    alt = ambos[alteradas].copy()

    print("\n" + "=" * 78)
    print(f"COMPARAÇÃO — {r_ant} x {r_nov}")
    print("=" * 78)
    print(f"  linhas só na versão antiga : {len(so_antigo):,}")
    print(f"  linhas só na versão nova   : {len(so_novo):,}")
    print(f"  linhas em ambas            : {len(ambos):,}")
    print(f"  linhas com valor alterado  : {len(alt):,} "
          f"({100 * len(alt) / len(ambos):.2f}%)" if len(ambos) else "")
    print(f"  entes distintos afetados   : {alt['COD_IBGE'].nunique():,}")

    res = pd.DataFrame(resumo)
    fmt = res.copy()
    for c in ("SOMA_ANTIGA", "SOMA_NOVA", "DELTA"):
        fmt[c] = fmt[c].map(lambda v: f"{v:,.0f}")
    fmt["DELTA_%"] = fmt["DELTA_%"].map(lambda v: f"{v:+.3f}%")
    print("\n--- Por métrica ---")
    print(fmt.to_string(index=False))

    por_ano = pd.DataFrame()
    if len(alt):
        por_ano = alt.groupby("ANO").agg(LINHAS_ALTERADAS=("COD_IBGE", "size"),
                                        ENTES=("COD_IBGE", "nunique")).reset_index()
        print("\n--- Por ano ---")
        print(por_ano.to_string(index=False))
        print("\n--- Por esfera ---")
        print(alt.groupby("ESFERA").size().to_string())

    cols = CHAVE + ["ENTE", "ESFERA"] + [f"{m}{s}" for m in METRICAS
                                         for s in ("_ANT", "_NOV", "_DIF")]
    os.makedirs(HISTORICO, exist_ok=True)
    print(f"\nGravando {os.path.basename(saida)}...")
    with pd.ExcelWriter(saida, engine="openpyxl") as w:
        res.to_excel(w, sheet_name="RESUMO_METRICAS", index=False)
        if len(por_ano):
            por_ano.to_excel(w, sheet_name="RESUMO_ANO", index=False)
        alt[cols].sort_values(CHAVE).to_excel(w, sheet_name="ALTERADOS", index=False)
        if len(so_novo):
            so_novo[CHAVE + ["ENTE_b", "ESFERA_b"]].rename(
                columns={"ENTE_b": "ENTE", "ESFERA_b": "ESFERA"}).to_excel(
                w, sheet_name="SO_NA_VERSAO_NOVA", index=False)
        if len(so_antigo):
            so_antigo[CHAVE + ["ENTE_a", "ESFERA_a"]].rename(
                columns={"ENTE_a": "ENTE", "ESFERA_a": "ESFERA"}).to_excel(
                w, sheet_name="SO_NA_VERSAO_ANTIGA", index=False)
    print("Concluído.")


if __name__ == "__main__":
    main()
