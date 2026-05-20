"""
Agregador de Receitas DCA - SICONFI
Lê os CSVs extraídos e agrega contas selecionadas de receita em uma tabela Excel.

Saída: SICONFI_DCA_Receitas_2019_2025.xlsx  |  aba: SICONFI_BRUTO

Colunas de saída:
  ANO, COD_IBGE, ENTE, ESFERA
  + 7 métricas × 4 sufixos = 28 colunas de valor

Métricas:
  ICMS, ICMS_FECOP, ISS, ISS_FECOP,
  COTA_RECEBIDA, COMPENSACOES_FINANCEIRAS, COTA_COMPENSACOES_FIN

Sufixos (por tipo de valor da coluna "coluna"):
  _BRUTO              → Receitas Brutas Realizadas
  _DEDUCOES_CONST     → Deduções - Transferências Constitucionais
  _FUNDEB             → Deduções - FUNDEB
  _DEDUCOES_OUTRAS    → Outras Deduções da Receita

Nota COTA_COMPENSACOES_FIN: usa RO1.7.2.9.53.0.0 como valor principal;
se zero ou ausente, usa RO1.7.1.9.62.0.0 como fallback.

Nota ESFERA: derivada do campo 'esfera' da API (M→Municipio, E→Estado, D→DF).
"""

import sys
import io
import os
import glob

import pandas as pd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
CSV_DIR    = os.path.join(BASE_DIR, "DCAs")
OUTPUT     = os.path.join(BASE_DIR, "SICONFI_DCA_Receitas_2019_2025.xlsx")
SHEET_NAME = "SICONFI_BRUTO"

# Definição das métricas: metrica → [(ano_ini, ano_fim, cod_conta)]
# COTA_COMPENSACOES_FIN usa tupla (principal, fallback)
METRICAS = {
    "ICMS":                    [(2019, 2021, "RO1.1.1.8.02.1.0"),
                                (2022, 2025, "RO1.1.1.4.50.1.0")],
    "ICMS_FECOP":              [(2019, 2021, "RO1.1.1.8.02.2.0"),
                                (2022, 2025, "RO1.1.1.4.50.2.0")],
    "ISS":                     [(2019, 2021, "RO1.1.1.8.02.3.0"),
                                (2022, 2025, "RO1.1.1.4.51.1.0")],
    "ISS_FECOP":               [(2019, 2021, "RO1.1.1.8.02.4.0"),
                                (2022, 2025, "RO1.1.1.4.51.2.0")],
    "COTA_RECEBIDA":           [(2019, 2021, "RO1.7.2.8.01.1.0"),
                                (2022, 2025, "RO1.7.2.1.50.0.0")],
    "COMPENSACOES_FINANCEIRAS":[(2019, 2025, "RO1.7.1.9.62.0.0")],
    "COTA_COMPENSACOES_FIN":   [(2019, 2025, ("RO1.7.2.9.53.0.0", "RO1.7.1.9.62.0.0"))],
}

# Mapeamento da coluna "coluna" → sufixo
COLUNA_SUFIXO = {
    "Receitas Brutas Realizadas":               "_BRUTO",
    "Deduções - Transferências Constitucionais":"_DEDUCOES_CONST",
    "Deduções – Transferências Constitucionais": "_DEDUCOES_CONST",  # variante com travessão
    "Deduções - FUNDEB":                        "_FUNDEB",
    "Deduções – FUNDEB":                   "_FUNDEB",               # variante com travessão
    "Outras Deduções da Receita":               "_DEDUCOES_OUTRAS",
}

SUFIXOS_ORDEM = ["_BRUTO", "_DEDUCOES_CONST", "_FUNDEB", "_DEDUCOES_OUTRAS"]

def esfera_por_ibge(cod_ibge) -> str:
    """Deriva a esfera a partir do código IBGE.
    Municípios têm código IBGE de 7 dígitos (>100).
    DF = 53. Demais estados têm código de 2 dígitos (<100, != 53).
    """
    try:
        cod = int(cod_ibge)
    except (ValueError, TypeError):
        return "Desconhecido"
    if cod > 100:
        return "Municipio"
    if cod == 53:
        return "DF"
    return "Estado"


# ---------------------------------------------------------------------------
# Funções auxiliares
# ---------------------------------------------------------------------------
def coletar_codigos_alvo() -> set:
    """Retorna todos os cod_conta relevantes (incluindo fallbacks)."""
    codigos = set()
    for periodos in METRICAS.values():
        for _, _, cod in periodos:
            if isinstance(cod, tuple):
                codigos.update(cod)
            else:
                codigos.add(cod)
    return codigos


def construir_lookup_metrica() -> dict:
    """Retorna dict (cod_conta, ano) → metrica para métricas simples."""
    lookup = {}
    for metrica, periodos in METRICAS.items():
        if metrica == "COTA_COMPENSACOES_FIN":
            continue
        for ini, fim, cod in periodos:
            for ano in range(ini, fim + 1):
                lookup[(cod, ano)] = metrica
    return lookup


def ler_csvs(csv_dir: str, codigos_alvo: set) -> pd.DataFrame:
    """Lê todos os CSVs e filtra apenas as linhas das contas-alvo.

    Alguns CSVs possuem linhas corrompidas (campos com vírgulas não escapadas)
    que fazem o pandas interpretar cod_ibge como texto misto. A conversão
    explícita para numérico corrige isso e garante que todos os municípios
    entrem corretamente na agregação.
    """
    arquivos = [
        f for f in glob.glob(os.path.join(csv_dir, "*.csv"))
        if "_log" not in f and "_checkpoint" not in f
    ]
    dfs = []
    for f in arquivos:
        try:
            df = pd.read_csv(
                f, encoding="utf-8-sig", low_memory=False,
                encoding_errors="replace", on_bad_lines="skip",
            )
            # Garante cod_ibge sempre numérico (alguns CSVs ficam como object
            # devido a linhas com vírgulas não escapadas na coluna 'conta')
            df["cod_ibge"] = pd.to_numeric(df["cod_ibge"], errors="coerce")
            df["exercicio"] = pd.to_numeric(df["exercicio"], errors="coerce")
            df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
            df = df.dropna(subset=["cod_ibge", "exercicio"])
            # Remove duplicatas geradas por interrupções durante a extração:
            # o script gravava dados no CSV antes de atualizar o checkpoint,
            # então municípios podiam ser gravados mais de uma vez.
            df = df.drop_duplicates(subset=["exercicio", "cod_ibge", "cod_conta", "coluna"])
            filtrado = df[df["cod_conta"].isin(codigos_alvo)]
            if len(filtrado):
                dfs.append(
                    filtrado[["exercicio", "cod_ibge", "instituicao",
                               "cod_conta", "coluna", "valor"]]
                )
        except Exception as e:
            print(f"  ERRO ao ler {os.path.basename(f)}: {e}")

    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


# ---------------------------------------------------------------------------
# Cálculo da aba SICONFI (resumo das 6 métricas finais)
# ---------------------------------------------------------------------------
def calcular_siconfi(pivot: pd.DataFrame) -> pd.DataFrame:
    """Calcula as 6 métricas resumidas da aba SICONFI a partir da SICONFI_BRUTO.

    Todos os valores de coluna são tratados em valor absoluto antes dos cálculos,
    pois alguns entes registraram deduções com sinal negativo indevidamente.

    Estados (exceto DF):
      ICMS            = abs(ICMS_BRUTO) - abs(ICMS_DEDUCOES_OUTRAS)
                        + abs(ICMS_FECOP_BRUTO) - abs(ICMS_FECOP_DEDUCOES_OUTRAS)
      COTA_EST        = abs(ICMS_DEDUCOES_CONST);
                        se 0 -> 25% * (abs(ICMS_BRUTO) - abs(ICMS_DEDUCOES_OUTRAS))
      COMPEN_FIN      = abs(COMPENSACOES_FINANCEIRAS_BRUTO) - abs(COMPENSACOES_FINANCEIRAS_DEDUCOES_OUTRAS)
      COTA_COMPEN_FIN = abs(COMPENSACOES_FINANCEIRAS_DEDUCOES_CONST)

    DF (cod_ibge=53 — é Estado e Município simultaneamente):
      ICMS, COMPEN_FIN, COTA_COMPEN_FIN: igual aos demais Estados
      COTA_EST        = abs(ICMS_DEDUCOES_CONST) sem fallback de 25%
                        (DF não distribui cota parte; zero é o valor correto)
      ISS, COTA_MUN   = igual aos Municípios (DF também é Município)

    Municípios:
      ISS             = abs(ISS_BRUTO) - abs(ISS_DEDUCOES_OUTRAS)
                        + abs(ISS_FECOP_BRUTO) - abs(ISS_FECOP_DEDUCOES_OUTRAS)
                        se 0 -> abs(ICMS_BRUTO) - abs(ICMS_DEDUCOES_OUTRAS)
                               + abs(ICMS_FECOP_BRUTO) - abs(ICMS_FECOP_DEDUCOES_OUTRAS)
      COTA_MUN        = abs(COTA_RECEBIDA_BRUTO) - abs(COTA_RECEBIDA_DEDUCOES_OUTRAS)
      COTA_COMPEN_FIN = abs(COTA_COMPENSACOES_FIN_BRUTO) - abs(COTA_COMPENSACOES_FIN_DEDUCOES_OUTRAS)
    """

    def gc(name):
        """Retorna série da coluna em valor absoluto com NaN preenchido por zero.
        O abs() corrige entes que registraram deduções com sinal negativo indevidamente.
        """
        if name in pivot.columns:
            return pivot[name].fillna(0).abs()
        return pd.Series(0.0, index=pivot.index)

    mask_estado    = pivot["ESFERA"].isin(["Estado", "DF"])
    mask_mun       = pivot["ESFERA"] == "Municipio"
    mask_df        = pivot["ESFERA"] == "DF"
    mask_mun_ou_df = mask_mun | mask_df

    # ICMS (Estados/DF)
    icms_calc = (gc("ICMS_BRUTO") - gc("ICMS_DEDUCOES_OUTRAS")
                 + gc("ICMS_FECOP_BRUTO") - gc("ICMS_FECOP_DEDUCOES_OUTRAS"))

    # COTA_EST (Estados/DF): base = ICMS_DEDUCOES_CONST; fallback 25% de (ICMS liquido)
    # Exceto DF: mantém o valor da coluna sem aplicar o fallback (DF não distribui cota parte)
    cota_est_base = gc("ICMS_DEDUCOES_CONST")
    icms_liquido  = gc("ICMS_BRUTO") - gc("ICMS_DEDUCOES_OUTRAS")
    cota_est_calc = cota_est_base.where(
        (cota_est_base != 0) | mask_df,
        0.25 * icms_liquido
    )

    # ISS (Municípios e DF): principal; fallback se 0
    # DF é simultaneamente Estado e Município, portanto também recebe ISS
    iss_principal = (gc("ISS_BRUTO") - gc("ISS_DEDUCOES_OUTRAS")
                     + gc("ISS_FECOP_BRUTO") - gc("ISS_FECOP_DEDUCOES_OUTRAS"))
    iss_fallback  = (gc("ICMS_BRUTO") - gc("ICMS_DEDUCOES_OUTRAS")
                     + gc("ICMS_FECOP_BRUTO") - gc("ICMS_FECOP_DEDUCOES_OUTRAS"))
    iss_calc      = iss_principal.where(iss_principal != 0, iss_fallback)

    # COTA_MUN (Municípios e DF)
    # DF não recebe cota parte de estado (não há estado acima dele), ficará zero pelos dados
    cota_mun_calc = gc("COTA_RECEBIDA_BRUTO") - gc("COTA_RECEBIDA_DEDUCOES_OUTRAS")

    # COMPEN_FIN (Estados/DF)
    compen_fin_calc = (gc("COMPENSACOES_FINANCEIRAS_BRUTO")
                       - gc("COMPENSACOES_FINANCEIRAS_DEDUCOES_OUTRAS"))

    # COTA_COMPEN_FIN: Estados/DF -> COMPENSACOES_FINANCEIRAS_DEDUCOES_CONST
    #                  Municípios  -> COTA_COMPENSACOES_FIN_BRUTO - COTA_COMPENSACOES_FIN_DEDUCOES_OUTRAS
    ccf_estado = gc("COMPENSACOES_FINANCEIRAS_DEDUCOES_CONST")
    ccf_mun    = gc("COTA_COMPENSACOES_FIN_BRUTO") - gc("COTA_COMPENSACOES_FIN_DEDUCOES_OUTRAS")
    cota_compen_fin_calc = ccf_estado.where(
        mask_estado,
        ccf_mun.where(mask_mun, float("nan"))
    )

    df = pivot[["ANO", "COD_IBGE", "ENTE", "ESFERA"]].copy()
    df["ICMS"]            = icms_calc.where(mask_estado)
    df["COTA_EST"]        = cota_est_calc.where(mask_estado)
    df["ISS"]             = iss_calc.where(mask_mun_ou_df)
    df["COTA_MUN"]        = cota_mun_calc.where(mask_mun_ou_df)
    df["COMPEN_FIN"]      = compen_fin_calc.where(mask_estado)
    df["COTA_COMPEN_FIN"] = cota_compen_fin_calc

    return df.sort_values(["ANO", "COD_IBGE"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print("=" * 60)
    print("AGREGADOR DE RECEITAS DCA - SICONFI")
    print("=" * 60)

    # 1. Leitura e filtragem dos CSVs
    codigos_alvo  = coletar_codigos_alvo()
    lookup_metrica = construir_lookup_metrica()

    print(f"\nContas-alvo: {len(codigos_alvo)}")
    print("Lendo CSVs...")
    df = ler_csvs(CSV_DIR, codigos_alvo)

    if df.empty:
        print("Nenhum dado encontrado. Verifique os CSVs.")
        return

    print(f"Registros filtrados: {len(df):,}")

    # 2. Normaliza coluna → sufixo; descarta linhas sem mapeamento
    df["sufixo"] = df["coluna"].map(COLUNA_SUFIXO)
    df = df.dropna(subset=["sufixo"])

    # 3. Separa COTA_COMPENSACOES_FIN (tratamento especial)
    COD_CCFIN_PRINCIPAL = "RO1.7.2.9.53.0.0"
    COD_CCFIN_FALLBACK  = "RO1.7.1.9.62.0.0"
    df_ccfin = df[df["cod_conta"].isin([COD_CCFIN_PRINCIPAL, COD_CCFIN_FALLBACK])].copy()

    # 4. Atribui metrica às linhas restantes
    df["metrica"] = df.apply(
        lambda r: lookup_metrica.get((r["cod_conta"], r["exercicio"])), axis=1
    )
    df_metricas = df.dropna(subset=["metrica"]).copy()
    df_metricas["col_nome"] = df_metricas["metrica"] + df_metricas["sufixo"]

    # 5. Pivot das métricas simples
    print("Pivotando métricas...")
    pivot = df_metricas.pivot_table(
        index=["cod_ibge", "exercicio"],
        columns="col_nome",
        values="valor",
        aggfunc="sum",
    ).reset_index()
    pivot.columns.name = None

    # 6. COTA_COMPENSACOES_FIN: principal com fallback onde principal = 0 ou ausente
    ccfin_principal = df_ccfin[df_ccfin["cod_conta"] == COD_CCFIN_PRINCIPAL].copy()
    ccfin_fallback  = df_ccfin[df_ccfin["cod_conta"] == COD_CCFIN_FALLBACK].copy()

    ccfin_principal["col_nome"] = "COTA_COMPENSACOES_FIN" + ccfin_principal["sufixo"]
    ccfin_fallback["col_nome"]  = "COTA_COMPENSACOES_FIN" + ccfin_fallback["sufixo"]

    def pivot_ccfin(df_part):
        if df_part.empty:
            return pd.DataFrame(columns=["cod_ibge", "exercicio"])
        return df_part.pivot_table(
            index=["cod_ibge", "exercicio"],
            columns="col_nome",
            values="valor",
            aggfunc="sum",
        ).reset_index().rename(columns=lambda c: c)

    piv_principal = pivot_ccfin(ccfin_principal)
    piv_fallback  = pivot_ccfin(ccfin_fallback)

    ccfin_cols = ["COTA_COMPENSACOES_FIN" + s for s in SUFIXOS_ORDEM]

    if not piv_principal.empty and not piv_fallback.empty:
        piv_ccfin = piv_principal.merge(
            piv_fallback, on=["cod_ibge", "exercicio"], how="outer",
            suffixes=("_P", "_F")
        )
        for col in ccfin_cols:
            col_p = col + "_P"
            col_f = col + "_F"
            if col_p in piv_ccfin.columns and col_f in piv_ccfin.columns:
                piv_ccfin[col] = piv_ccfin[col_p].fillna(0)
                mascara_zero = piv_ccfin[col] == 0
                piv_ccfin.loc[mascara_zero, col] = piv_ccfin.loc[mascara_zero, col_f].fillna(0)
                piv_ccfin.drop(columns=[col_p, col_f], inplace=True)
            elif col_p in piv_ccfin.columns:
                piv_ccfin.rename(columns={col_p: col}, inplace=True)
                if col_f in piv_ccfin.columns:
                    piv_ccfin.drop(columns=[col_f], inplace=True)
            elif col_f in piv_ccfin.columns:
                piv_ccfin.rename(columns={col_f: col}, inplace=True)
    elif not piv_principal.empty:
        piv_ccfin = piv_principal
        piv_ccfin.columns = [c.replace("_P", "") for c in piv_ccfin.columns]
    else:
        piv_ccfin = piv_fallback
        piv_ccfin.columns = [c.replace("_F", "") for c in piv_ccfin.columns]

    # 7. Une pivot principal + COTA_COMPENSACOES_FIN
    if not piv_ccfin.empty:
        pivot = pivot.merge(piv_ccfin, on=["cod_ibge", "exercicio"], how="outer")

    # 8. Adiciona metadados: ENTE e ESFERA
    entes = (
        df[["cod_ibge", "instituicao"]]
        .drop_duplicates("cod_ibge")
        .rename(columns={"instituicao": "ENTE"})
    )
    entes["ESFERA"] = entes["cod_ibge"].apply(esfera_por_ibge)

    pivot = pivot.merge(entes, on="cod_ibge", how="left")
    pivot = pivot.rename(columns={"cod_ibge": "COD_IBGE", "exercicio": "ANO"})

    # 9. Ordena colunas e linhas
    todas_metricas = list(METRICAS.keys())
    metric_cols = [m + s for m in todas_metricas for s in SUFIXOS_ORDEM]
    id_cols     = ["ANO", "COD_IBGE", "ENTE", "ESFERA"]
    colunas_final = id_cols + [c for c in metric_cols if c in pivot.columns]

    # Adiciona colunas faltantes como NaN
    for c in colunas_final:
        if c not in pivot.columns:
            pivot[c] = float("nan")

    pivot = (
        pivot[colunas_final]
        .sort_values(["ANO", "COD_IBGE"])
        .reset_index(drop=True)
    )

    print(f"\nTabela final: {len(pivot):,} linhas x {len(pivot.columns)} colunas")

    # 10. Calcula aba SICONFI
    print("Calculando aba SICONFI...")
    df_siconfi = calcular_siconfi(pivot)
    print(f"Aba SICONFI: {len(df_siconfi):,} linhas x {len(df_siconfi.columns)} colunas")

    # 11. Exporta para Excel (SICONFI primeiro, depois SICONFI_BRUTO)
    from openpyxl.utils import get_column_letter
    print(f"\nExportando para {OUTPUT}...")
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        # Aba SICONFI (resumo — aparece primeiro)
        df_siconfi.to_excel(writer, sheet_name="SICONFI", index=False)
        ws_s = writer.sheets["SICONFI"]
        ws_s.freeze_panes = "A2"
        col_widths_s = {"ANO": 8, "COD_IBGE": 12, "ENTE": 40, "ESFERA": 12}
        for col_idx, col_name in enumerate(df_siconfi.columns, 1):
            largura = col_widths_s.get(col_name, 22)
            ws_s.column_dimensions[get_column_letter(col_idx)].width = largura

        # Aba SICONFI_BRUTO (detalhada — aparece em segundo)
        pivot.to_excel(writer, sheet_name=SHEET_NAME, index=False)
        ws = writer.sheets[SHEET_NAME]
        ws.freeze_panes = "A2"
        col_widths = {"ANO": 8, "COD_IBGE": 12, "ENTE": 40, "ESFERA": 12}
        for col_idx, col_name in enumerate(pivot.columns, 1):
            largura = col_widths.get(col_name, 22)
            ws.column_dimensions[get_column_letter(col_idx)].width = largura

    print(f"Arquivo salvo: {OUTPUT}")
    print(f"Abas: SICONFI (resumo) | {SHEET_NAME} (detalhado)")
    print("\nColunas SICONFI:")
    for c in df_siconfi.columns:
        print(f"  {c}")
    print(f"\nColunas {SHEET_NAME}:")
    for c in pivot.columns:
        print(f"  {c}")


if __name__ == "__main__":
    main()
