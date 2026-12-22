<#
  Sobe o Abrigo (API + frontend na mesma porta), escutando na rede local.
  Uso: scripts\iniciar.ps1 [-Porta 8000]
#>
param([int]$Porta = 8000)

$Backend = Split-Path -Parent $PSScriptRoot
Set-Location $Backend

# Garante o PostgreSQL de pe (normalmente ja sobe sozinho com o Windows).
Get-Service "postgresql*" -ErrorAction SilentlyContinue | Where-Object Status -ne "Running" |
    ForEach-Object { try { Start-Service $_ } catch { Write-Warning "Nao consegui iniciar $($_.Name): execute como Administrador." } }

# Aplica migracoes pendentes (no-op se ja estiver atualizado) - util apos atualizar o codigo.
& .venv\Scripts\alembic.exe upgrade head
if ($LASTEXITCODE -ne 0) { Write-Error "Migracao falhou - veja a mensagem acima."; exit 1 }

# Sem --reload: e uso "de producao" na rede local.
& .venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port $Porta
