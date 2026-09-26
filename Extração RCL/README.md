# Extração RCL — RREO-Anexo 03 (SICONFI)

Extração automatizada do **RREO-Anexo 03 – Demonstrativo da Receita Corrente Líquida** via API do SICONFI (Tesouro Nacional), para **todos os Estados, DF e Municípios**.
Projeto **independente** da extração da DCA (pasta-mãe): não lê nem altera nenhum arquivo fora desta pasta.

## Escopo

| Esfera | Rubrica (`tipo_rec`) | `cod_conta` no SICONFI |
|---|---|---|
| Estado | ICMS | `ICMSLiquidoExcetoTransferenciasEFUNDEB` |
| DF | ICMS e ISS | idem ICMS / `ISSLiquidoExcetoTransferenciasEFUNDEB` |
| Municipio | ISS | `ISSLiquidoExcetoTransferenciasEFUNDEB` |
| Municipio | Cota-Parte do ICMS | `RREO3CotaParteDoICMS` |

- **Período:** 6º bimestre (relatório anual) de 2019 a 2025. Para incluir 2026, depois que o 6º bimestre fechar: `--anos 2019 2026` (ou alterar `ANO_FINAL` no script).
- **Valor:** coluna `TOTAL (ÚLTIMOS 12 MESES)` do 6º bimestre = acumulado de janeiro a dezembro. Validado contra o publicado (BA e Salvador, 2019–2025).
- **Rótulo:** quando o ente publica mais de um rótulo, usa-se o `Padrão`.
- **RREO Simplificado:** municípios com menos de 50 mil habitantes podem entregar o "RREO Simplificado", que também tem o Anexo 03 com os mesmos códigos de conta. O script consulta primeiro o `RREO` e, se ele vier vazio, o `RREO Simplificado`.
- **DF:** cadastrado como esfera `D`, mas publica o RREO como esfera `E`, com ICMS e ISS na mesma tabela.

## Saída — `RCL_SICONFI_2019_2025.xlsx`

**Aba `RCL`**

| esfera | cod_ibge | ente | tipo_rec | ano | valor |
|---|---|---|---|---|---|
| Estado | 29 | Governo do Estado da Bahia | ICMS | 2025 | 41.998.968.646,68 |
| Municipio | 2927408 | Prefeitura Municipal de Salvador - BA | ISS | 2025 | 2.155.158.960,61 |

`ente` = campo `instituicao` da API.

**Aba `Sem_Valores`** — cada ente/ano/rubrica sem valor, com o motivo:

| Motivo | Significado |
|---|---|
| RREO-Anexo 03 do 6º bimestre não disponível na API (nem RREO Simplificado) | Nenhum dos dois demonstrativos foi encontrado. O vazio é **confirmado por uma segunda consulta** antes de ser aceito, para que uma falha momentânea da API não pareça "não entregue". |
| Rubrica não informada no demonstrativo | O Anexo 03 existe, mas sem a linha da rubrica |
| Rubrica sem valor | A linha existe, mas o valor está vazio |
| Valor informado igual a zero | O ente declarou 0 (a linha **também** aparece na aba RCL, com valor 0) |
| Erro na extração — rodar o script novamente | A requisição falhou em todas as tentativas; rodar o script de novo reprocessa só esses pares |

## Como executar

Extração completa (~12 h: 5.597 entes × 7 anos, com limite de 1 req/s na API), com reinício automático se cair:

```
powershell -ExecutionPolicy Bypass -File watchdog_rcl.ps1
```

Ou direto pelo Python:

```
"C:\Users\danie\anaconda3\python.exe" extrator_rcl_siconfi.py                     # todos os entes
"C:\Users\danie\anaconda3\python.exe" extrator_rcl_siconfi.py --teste             # só BA e Salvador
"C:\Users\danie\anaconda3\python.exe" extrator_rcl_siconfi.py --entes 29 2927408  # entes específicos
"C:\Users\danie\anaconda3\python.exe" extrator_rcl_siconfi.py --reiniciar         # reextrai tudo do zero
```

`--teste` e `--entes` gravam em `_parcial_teste/` e `RCL_SICONFI_teste_*.xlsx`, sem misturar com a base completa.

Requisitos: `requests`, `pandas`, `openpyxl`.

## Retomada e reextração

- O progresso é gravado a cada ente/ano em `_parcial/status.csv` e `_parcial/valores.csv`. Se o processo cair, basta rodar de novo: os pares concluídos são pulados.
- Ordem de execução: extração principal → até 3 rodadas de reprocessamento de erros e de pares sem registro → reconferência dos vazios → reconferência dos pares com rubrica ausente → geração da planilha.
- **Atenção ao OneDrive:** na extração de 25–26/09/2026, a sincronização descartou 10 gravações recentes em `_parcial/` (6 linhas de status e 4 pares de valores, de ~78 mil). As duas últimas etapas de reconferência existem para isso: elas recuperam essas perdas automaticamente.
- Resultado da extração de 26/09/2026: 77.379 valores; 797 sem valor (588 com demonstrativo não disponível na API e 209 com rubrica não informada, todos reconferidos na API); 5 valores negativos, informados assim pelos próprios entes.
- **Para atualizar a base** (entes retificam relatórios já entregues), rodar com `--reiniciar`:

  ```
  powershell -ExecutionPolicy Bypass -File watchdog_rcl.ps1 --reiniciar
  ```

  Antes de extrair, o script move a extração anterior inteira para `Dados Antigos/Extração DD-MM-AA/`: a planilha `RCL_SICONFI_*.xlsx`, a pasta `_parcial/` e o `_log_rcl.txt`. A data do nome é a da extração arquivada, não a do dia da atualização.

## Histórico e versionamento

| Onde | O que guarda |
|---|---|
| `Dados Antigos/Extração DD-MM-AA/` | Cópia local completa de cada extração anterior (planilha, progresso e log). Fica fora do git. |
| Git — tag `rcl-AAAA-MM-DD` | Versão do script e da planilha final de cada extração. Ex.: `rcl-2026-09-26`. |

Rotina a cada atualização:
1. `watchdog_rcl.ps1 --reiniciar`: arquiva a extração anterior e reextrai (~17 h).
2. Conferir o `_log_rcl.txt`: a linha final não deve ter "ATENÇÃO: pares ainda com erro".
3. Versionar a nova planilha com commit e tag `rcl-AAAA-MM-DD` da data da extração.
- Log de andamento: `_log_rcl.txt` (progresso e tempo restante estimado a cada 200 pares).

## Endpoint

```
GET https://apidatalake.tesouro.gov.br/ords/siconfi/tt/rreo
    ?an_exercicio=2025&nr_periodo=6&co_tipo_demonstrativo=RREO   (ou "RREO Simplificado")
    &no_anexo=RREO-Anexo 03&co_esfera=E|M&id_ente=<cod_ibge>
```

A API não aceita consulta sem `id_ente`, por isso a extração é feita ente a ente.
