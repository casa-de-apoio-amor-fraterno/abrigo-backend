<#
  Backup do banco "abrigo" (pg_dump formato custom, restauravel com pg_restore).
  Uso: scripts\backup.ps1 [-Destino C:\Backups\abrigo] [-Manter 30]
  Mantem os ultimos N arquivos. Para agendar diariamente:
    schtasks /Create /TN "Abrigo Backup" /SC DAILY /ST 22:00 /RU SYSTEM /TR "powershell -NoProfile -ExecutionPolicy Bypass -File <caminho>\backup.ps1"
#>
param(
    [string]$Destino = "C:\Backups\abrigo",
    [int]$Manter = 30
)
$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot

$linha = Get-Content (Join-Path $Backend ".env") | Where-Object { $_ -like "DATABASE_URL=*" }
if ($linha -notmatch 'postgresql\+psycopg://([^:]+):([^@]+)@([^:/]+):(\d+)/(.+)$') { throw "DATABASE_URL fora do padrao esperado no .env" }
$usuario, $senha, $dbHost, $porta, $banco = $Matches[1..5]

$pgDump = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\pg_dump.exe" | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $pgDump) { throw "pg_dump.exe nao encontrado." }

New-Item -ItemType Directory -Force $Destino | Out-Null
$arquivo = Join-Path $Destino ("abrigo_{0:yyyyMMdd_HHmmss}.dump" -f (Get-Date))

$env:PGPASSWORD = $senha
try { & $pgDump.FullName -h $dbHost -p $porta -U $usuario -Fc -f $arquivo $banco }
finally { Remove-Item Env:\PGPASSWORD }
if ($LASTEXITCODE -ne 0) { throw "pg_dump falhou." }

Get-ChildItem $Destino -Filter "abrigo_*.dump" | Sort-Object LastWriteTime -Descending |
    Select-Object -Skip $Manter | Remove-Item
Write-Host "Backup salvo em $arquivo"
