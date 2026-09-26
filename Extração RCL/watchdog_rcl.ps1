# =============================================================================
# Watchdog - Extrator RCL (RREO-Anexo 03) SICONFI
# Reinicia o extrator se ele cair antes de concluir (exit code diferente de 0).
# O extrator retoma de onde parou a partir de _parcial/.
# Progresso detalhado: _log_rcl.txt (gravado pelo proprio extrator).
# =============================================================================

$PYTHON         = "C:\Users\danie\anaconda3\python.exe"
$SCRIPT         = "extrator_rcl_siconfi.py"
$DIR            = $PSScriptRoot
$ESPERA_RESTART = 30   # segundos antes de reiniciar apos queda
$MAX_TENTATIVAS = 50

Set-Location $DIR

$ARGS_EXTRA = @($args)

for ($tentativa = 1; $tentativa -le $MAX_TENTATIVAS; $tentativa++) {
    $hora = Get-Date -Format "HH:mm:ss"
    Write-Host "[$hora] Tentativa #$tentativa - iniciando extrator..."

    $proc = Start-Process -FilePath $PYTHON -ArgumentList "`"$SCRIPT`" $($ARGS_EXTRA -join ' ')" -WorkingDirectory $DIR -NoNewWindow -PassThru -Wait

    $hora = Get-Date -Format "HH:mm:ss"
    if ($proc.ExitCode -eq 0) {
        Write-Host "[$hora] Extrator concluido (exit 0). Watchdog encerrado."
        exit 0
    }
    Write-Host "[$hora] Extrator caiu (exit code $($proc.ExitCode)). Reiniciando em $ESPERA_RESTART s..."
    # --reiniciar so vale na primeira tentativa: repeti-lo arquivaria o progresso ja feito.
    $ARGS_EXTRA = @($ARGS_EXTRA | Where-Object { $_ -ne "--reiniciar" })
    Start-Sleep -Seconds $ESPERA_RESTART
}
Write-Host "Limite de $MAX_TENTATIVAS tentativas atingido. Verifique _log_rcl.txt."
exit 1
