# =============================================================================
# Watchdog - Extrator DCA SICONFI
# Reinicia automaticamente o extrator se ele morrer antes de concluir.
# So encerra quando todos os entes estiverem no checkpoint.
# =============================================================================

$PYTHON      = "C:\Users\danie\anaconda3\python.exe"
$SCRIPT      = "extrator_dca_siconfi.py"
$DIR         = $PSScriptRoot
$CHECKPOINT  = "$DIR\DCAs\_checkpoint.json"
$LOG_OUT     = "$DIR\_log_extracao.txt"
$LOG_ERR     = "$DIR\_log_erro.txt"
$TOTAL_ENTES = 5597
$ESPERA_RESTART = 30  # segundos antes de reiniciar apos queda

Set-Location $DIR

function Get-EntesConcluidos {
    if (-not (Test-Path $CHECKPOINT)) { return 0 }
    try {
        $cp = Get-Content $CHECKPOINT -Raw | ConvertFrom-Json
        return $cp.concluidos.Count
    } catch { return 0 }
}

$tentativa = 0

while ($true) {
    $concluidos = Get-EntesConcluidos
    if ($concluidos -ge $TOTAL_ENTES) {
        Write-Host ""
        Write-Host "============================================"
        Write-Host "  EXTRACAO CONCLUIDA - $concluidos / $TOTAL_ENTES entes"
        Write-Host "  Watchdog encerrado com sucesso."
        Write-Host "============================================"
        break
    }

    $tentativa++
    $hora = Get-Date -Format "HH:mm:ss"
    Write-Host ""
    Write-Host "[$hora] Tentativa #$tentativa - Iniciando extrator ($concluidos / $TOTAL_ENTES concluidos)..."

    # Inicia o extrator e aguarda ele terminar (bloqueante)
    $proc = Start-Process -FilePath $PYTHON -ArgumentList $SCRIPT -WorkingDirectory $DIR -RedirectStandardOutput $LOG_OUT -RedirectStandardError $LOG_ERR -PassThru -Wait

    $hora = Get-Date -Format "HH:mm:ss"
    $concluidos = Get-EntesConcluidos

    if ($proc.ExitCode -eq 0) {
        Write-Host "[$hora] Extrator encerrou normalmente (exit 0). Entes: $concluidos / $TOTAL_ENTES."
        if ($concluidos -ge $TOTAL_ENTES) { break }
        Write-Host "[$hora] Ainda faltam entes. Reiniciando em $ESPERA_RESTART s..."
    } else {
        Write-Host "[$hora] Extrator caiu (exit code: $($proc.ExitCode)). Entes concluidos: $concluidos / $TOTAL_ENTES."
        Write-Host "[$hora] Reiniciando em $ESPERA_RESTART s..."
    }

    Start-Sleep -Seconds $ESPERA_RESTART
}
