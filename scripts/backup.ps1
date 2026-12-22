<#
  Backup dos bancos "caaf" (usuarios e pessoas) e "abrigo" (pg_dump formato custom, restauravel com pg_restore).
  Uso: scripts\backup.ps1 [-Destino C:\Backups\abrigo] [-Manter 30]
  Mantem os ultimos N arquivos de cada banco. Para agendar diariamente:
    schtasks /Create /TN "Abrigo Backup" /SC DAILY /ST 22:00 /RU SYSTEM /TR "powershell -NoProfile -ExecutionPolicy Bypass -File <caminho>\backup.ps1"
#>
param(
    [string]$Destino = "C:\Backups\abrigo",
    [int]$Manter = 30
)
$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot

$pgDump = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\pg_dump.exe" | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $pgDump) { throw "pg_dump.exe nao encontrado." }
New-Item -ItemType Directory -Force $Destino | Out-Null

foreach ($sistema in "caaf", "abrigo") {
    $envFile = Join-Path (Split-Path -Parent $Backend) "$sistema-backend\.env"
    $linha = @(Get-Content $envFile | Where-Object { $_ -like "DATABASE_URL=*" })[0]
    if ($linha -notmatch 'postgresql\+psycopg://([^:]+):([^@]+)@([^:/]+):(\d+)/(.+)$') { throw "DATABASE_URL fora do padrao esperado em $envFile" }
    $usuario, $senha, $dbHost, $porta, $banco = $Matches[1..5]
    $arquivo = Join-Path $Destino ("${sistema}_{0:yyyyMMdd_HHmmss}.dump" -f (Get-Date))

    $env:PGPASSWORD = $senha
    try { & $pgDump.FullName -h $dbHost -p $porta -U $usuario -Fc -f $arquivo $banco }
    finally { Remove-Item Env:\PGPASSWORD }
    if ($LASTEXITCODE -ne 0) { throw "pg_dump do $sistema falhou." }

    Get-ChildItem $Destino -Filter "${sistema}_*.dump" | Sort-Object LastWriteTime -Descending |
        Select-Object -Skip $Manter | Remove-Item
    Write-Host "Backup salvo em $arquivo"
}
