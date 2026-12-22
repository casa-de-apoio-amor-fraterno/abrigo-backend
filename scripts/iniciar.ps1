<#
  Sobe o CAAF (login) e o Abrigo, cada um com a API e as telas na mesma porta, escutando na rede local.
  Uso: scripts\iniciar.ps1 [-Porta 8000] [-PortaCaaf 8001]
  Com -Sistema CAAF ou -Sistema Abrigo, sobe so aquele (e o que o inicio automatico usa).
#>
param(
    [int]$Porta = 8000,
    [int]$PortaCaaf = 8001,
    [ValidateSet("Todos", "CAAF", "Abrigo")][string]$Sistema = "Todos"
)

$Backend = Split-Path -Parent $PSScriptRoot

if ($Sistema -eq "Todos") {
    $caaf = Start-Process powershell.exe -NoNewWindow -PassThru -ArgumentList `
        "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Sistema CAAF -PortaCaaf $PortaCaaf"
    try { & $PSCommandPath -Sistema Abrigo -Porta $Porta }
    finally { if (-not $caaf.HasExited) { taskkill.exe /PID $caaf.Id /T /F | Out-Null } }
    exit $LASTEXITCODE
}

if ($Sistema -eq "CAAF") {
    $pasta = Join-Path (Split-Path -Parent $Backend) "caaf-backend"
    $Porta = $PortaCaaf
} else {
    $pasta = $Backend
}
if (-not (Test-Path "$pasta\.venv\Scripts\uvicorn.exe")) { Write-Error "$Sistema nao instalado. Rode scripts\instalar.bat antes."; exit 1 }
Set-Location $pasta

# Garante o PostgreSQL de pe (normalmente ja sobe sozinho com o Windows).
Get-Service "postgresql*" -ErrorAction SilentlyContinue | Where-Object Status -ne "Running" |
    ForEach-Object { try { Start-Service $_ } catch { Write-Warning "Nao consegui iniciar $($_.Name): execute como Administrador." } }

# Aplica migracoes pendentes (no-op se ja estiver atualizado) - util apos atualizar o codigo.
& .venv\Scripts\alembic.exe upgrade head
if ($LASTEXITCODE -ne 0) { Write-Error "$Sistema`: a migracao falhou - veja a mensagem acima."; exit 1 }

# Sem --reload: e uso "de producao" na rede local.
& .venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port $Porta
exit $LASTEXITCODE
