<#
  Instalacao do Abrigo em rede local (Windows 10/11, executar como Administrador).

  O que faz (e e seguro rodar de novo - cada etapa verifica antes de agir):
    1. Instala via winget: Python 3.12, Node.js LTS, PostgreSQL 17 (e Git, se faltar o frontend)
    2. Cria o banco "abrigo" e o usuario "abrigo" no PostgreSQL
    3. Gera o .env (senha do banco e JWT_SECRET_KEY aleatorios) - nunca sobrescreve um .env existente
    4. Cria o .venv e instala as dependencias Python
    5. Instala as dependencias do frontend e gera o build de producao
    6. Roda as migracoes (alembic upgrade head) e cria o usuario administrador
    7. Libera a porta no Firewall (somente perfil "Rede privada")
    8. Opcional: -AutoStart registra o sistema para subir sozinho com o Windows

  Uso:
    powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1 [-Porta 8000] [-AutoStart]
                [-SenhaAdmin <senha>] [-SenhaPostgres <senha do superusuario, se o Postgres ja existe>]
#>
[CmdletBinding()]
param(
    [int]$Porta = 8000,
    [switch]$AutoStart,
    [string]$SenhaAdmin,
    [string]$SenhaPostgres,
    [string]$FrontendRepo = "https://github.com/casa-de-apoio-amor-fraterno/abrigo-frontend.git"
)

$ErrorActionPreference = "Stop"
$Backend  = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path (Split-Path -Parent $Backend) "abrigo-frontend"

function Etapa($t) { Write-Host ""; Write-Host "==> $t" -ForegroundColor Cyan }
function Ok($t)    { Write-Host "    OK  $t" -ForegroundColor Green }
function Aviso($t) { Write-Host "    !!  $t" -ForegroundColor Yellow }

function Nova-Senha([int]$n = 20) {
    # Alfanumerica de proposito: vai dentro de uma URL de conexao, caracteres especiais exigiriam escape.
    $chars = ([char[]]'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789')
    -join (1..$n | ForEach-Object { $chars | Get-Random })
}

function Atualizar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Instalar-Winget($id, $nome, $extra = @()) {
    Etapa "Instalando $nome"
    winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements @extra
    # 0 = instalado; -1978335189 (0x8A15002B) = ja instalado / sem atualizacao aplicavel
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne -1978335189) {
        throw "winget falhou ao instalar $nome (codigo $LASTEXITCODE)."
    }
    Atualizar-Path
}

# --- 0. Pre-requisitos --------------------------------------------------------
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
         ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Execute este script como Administrador (botao direito > Executar como administrador)." }
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "winget nao encontrado. Instale o 'App Installer' pela Microsoft Store e rode de novo."
}
Atualizar-Path

# --- 1. Programas ---------------------------------------------------------------
# Python: o launcher "py" e confiavel; "python" pode ser o atalho da Microsoft Store.
function Achar-Python {
    foreach ($v in "3.13", "3.12") {
        $p = & py "-$v" -c "import sys;print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $p) { return $p }
    }
    return $null
}
$python = if (Get-Command py -ErrorAction SilentlyContinue) { Achar-Python } else { $null }
if (-not $python) {
    Instalar-Winget "Python.Python.3.12" "Python 3.12"
    $python = Achar-Python
    if (-not $python) { throw "Python instalado mas nao encontrado no PATH. Feche e reabra o terminal e rode de novo." }
}
Ok "Python: $python"

if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Instalar-Winget "OpenJS.NodeJS.LTS" "Node.js LTS" }
Ok "Node: $(node --version)"

# PostgreSQL
$pgBin = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\psql.exe" -ErrorAction SilentlyContinue |
         Sort-Object FullName -Descending | Select-Object -First 1
if (-not $pgBin) {
    $SenhaPostgres = if ($SenhaPostgres) { $SenhaPostgres } else { Nova-Senha }
    # O instalador da EDB aceita --superpassword; sem isso o superusuario fica sem senha definida.
    Instalar-Winget "PostgreSQL.PostgreSQL.17" "PostgreSQL 17" @(
        "--override", "--mode unattended --unattendedmodeui none --superpassword $SenhaPostgres --serverport 5432")
    $pgBin = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\psql.exe" | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $pgBin) { throw "PostgreSQL instalado mas psql.exe nao foi encontrado." }
    Aviso "Senha do superusuario 'postgres' (guarde): $SenhaPostgres"
} elseif (-not $SenhaPostgres) {
    Aviso "PostgreSQL ja instalado. Informe a senha do superusuario com -SenhaPostgres (ou digite agora)."
    $SenhaPostgres = Read-Host "Senha do usuario 'postgres'"
}
$psql = $pgBin.FullName
Ok "PostgreSQL: $psql"

Get-Service "postgresql*" -ErrorAction SilentlyContinue | Where-Object Status -ne "Running" | Start-Service

# Frontend (clona se a pasta irma nao existir)
if (-not (Test-Path $Frontend)) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Instalar-Winget "Git.Git" "Git" }
    Etapa "Clonando abrigo-frontend em $Frontend"
    git clone --depth 1 $FrontendRepo $Frontend
    if ($LASTEXITCODE -ne 0) { throw "Falha ao clonar o frontend." }
}

# --- 2. Banco e .env -------------------------------------------------------------
Etapa "Configurando .env e banco de dados"
$envFile = Join-Path $Backend ".env"
if (Test-Path $envFile) {
    Ok ".env ja existe - mantido (nao sera sobrescrito)"
} else {
    $senhaDb = Nova-Senha
    $jwt     = Nova-Senha 48
    $env:PGPASSWORD = $SenhaPostgres
    $existe = & $psql -h localhost -U postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname='abrigo'"
    if ($LASTEXITCODE -ne 0) { throw "Nao consegui conectar no PostgreSQL com a senha informada." }
    if ($existe -match "1") { & $psql -h localhost -U postgres -c "ALTER ROLE abrigo WITH LOGIN PASSWORD '$senhaDb'" | Out-Null }
    else                    { & $psql -h localhost -U postgres -c "CREATE ROLE abrigo WITH LOGIN PASSWORD '$senhaDb'" | Out-Null }
    $dbExiste = & $psql -h localhost -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='abrigo'"
    if ($dbExiste -notmatch "1") { & $psql -h localhost -U postgres -c "CREATE DATABASE abrigo OWNER abrigo ENCODING 'UTF8'" | Out-Null }
    Remove-Item Env:\PGPASSWORD

    # Sem BOM: pydantic-settings le .env como UTF-8 puro.
    $conteudo = @"
DATABASE_URL=postgresql+psycopg://abrigo:$senhaDb@localhost:5432/abrigo
CORS_ORIGINS=["http://localhost:$Porta"]
JWT_SECRET_KEY=$jwt
JWT_ALGORITHM=HS256
JWT_EXPIRES_MINUTES=480
"@
    [IO.File]::WriteAllText($envFile, $conteudo, (New-Object Text.UTF8Encoding $false))
    Ok ".env criado e banco 'abrigo' pronto"
}

# --- 3. Backend --------------------------------------------------------------------
Etapa "Instalando dependencias Python (.venv)"
Push-Location $Backend
try {
    if (-not (Test-Path ".venv\Scripts\python.exe")) { & $python -m venv .venv }
    & .venv\Scripts\python.exe -m pip install --upgrade pip --quiet
    & .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet
    if ($LASTEXITCODE -ne 0) { throw "pip install falhou." }
    Ok "Dependencias Python instaladas"

    # --- 4. Frontend ---------------------------------------------------------------
    Etapa "Gerando build do frontend (npm ci + build) - pode levar alguns minutos"
    Push-Location $Frontend
    try {
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw "npm ci falhou." }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build falhou." }
    } finally { Pop-Location }
    Ok "Frontend compilado"

    # --- 5. Migracoes e admin -----------------------------------------------------
    Etapa "Aplicando migracoes do banco"
    & .venv\Scripts\alembic.exe upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head falhou." }
    Ok "Banco atualizado"

    Etapa "Usuario administrador"
    $criou = $false
    if (-not $SenhaAdmin) { $SenhaAdmin = Nova-Senha 12; $criou = $true }
    # Perfil 'Assistente Social' e o unico com acesso a todas as telas (ver exigir_perfil no backend).
    & .venv\Scripts\python.exe -m app.scripts.criar_usuario admin $SenhaAdmin "Administrador" "Assistente Social"
    if ($LASTEXITCODE -ne 0) { throw "Falha ao criar o usuario admin." }
    if ($criou) { Aviso "Login: admin   Senha: $SenhaAdmin   (anote agora - nao sera mostrada de novo; troque depois)" }
} finally { Pop-Location }

# --- 6. Firewall ------------------------------------------------------------------
Etapa "Firewall (porta $Porta, somente Rede privada)"
$regra = "Abrigo (porta $Porta)"
if (-not (Get-NetFirewallRule -DisplayName $regra -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $regra -Direction Inbound -Protocol TCP -LocalPort $Porta `
        -Action Allow -Profile Private | Out-Null
}
Ok "Regra criada. Se a rede estiver como 'Publica', mude para 'Privada' (Configuracoes > Rede)."

# --- 7. Auto-start -------------------------------------------------------------------
if ($AutoStart) {
    Etapa "Registrando inicio automatico com o Windows"
    $iniciar = Join-Path $PSScriptRoot "iniciar.ps1"
    $acao = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$iniciar`" -Porta $Porta"
    $gatilho = New-ScheduledTaskTrigger -AtStartup
    $cfg = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName "Abrigo" -Action $acao -Trigger $gatilho -Settings $cfg `
        -User "SYSTEM" -RunLevel Highest -Force | Out-Null
    Ok "Tarefa 'Abrigo' registrada (sobe no boot). Para iniciar agora: Start-ScheduledTask Abrigo"
}

# --- Fim -------------------------------------------------------------------------------
$ips = Get-NetIPAddress -AddressFamily IPv4 |
       Where-Object { $_.IPAddress -notmatch '^(127|169\.254)\.' -and $_.PrefixOrigin -ne 'WellKnown' } |
       Select-Object -ExpandProperty IPAddress
Write-Host ""
Write-Host "Instalacao concluida." -ForegroundColor Green
Write-Host "Para iniciar:  scripts\iniciar.ps1   (ou iniciar.bat)"
Write-Host "Acesse de outros computadores da rede em:"
$ips | ForEach-Object { Write-Host "    http://${_}:$Porta" -ForegroundColor Cyan }
