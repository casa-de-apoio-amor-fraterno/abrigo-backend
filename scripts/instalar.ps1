<#
  Instalacao do CAAF e do Abrigo em rede local (Windows 10/11, executar como Administrador).
  O login do Abrigo e feito no CAAF: sem ele, ninguem entra. Por isso os dois sao instalados juntos.

  O que faz (e e seguro rodar de novo - cada etapa verifica antes de agir):
    1. Instala via winget: Python 3.12, Node.js LTS, PostgreSQL 17 (e Git, se faltar alguma pasta)
    2. Cria os bancos "caaf" e "abrigo", cada um com o seu usuario
    3. Gera o .env de cada sistema - num .env existente, so acrescenta o que falta
    4. Instala as dependencias, gera o build das telas e roda as migracoes
    5. Cria o primeiro administrador do CAAF, que recebe um codigo para definir a propria senha
    6. Libera as duas portas no Firewall (somente perfil "Rede privada")
    7. Opcional: -AutoStart registra os sistemas para subirem sozinhos com o Windows

  Uso:
    powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1 [-AutoStart]
                [-Endereco <IP ou nome deste computador na rede>] [-Porta 8000] [-PortaCaaf 8001]
                [-LoginAdmin <login>] [-NomeAdmin "<nome>"]
                [-SenhaPostgres <senha do superusuario, se o Postgres ja existe>]
#>
[CmdletBinding()]
param(
    [string]$Endereco,
    [int]$Porta = 8000,
    [int]$PortaCaaf = 8001,
    [switch]$AutoStart,
    [string]$LoginAdmin,
    [string]$NomeAdmin,
    [string]$SenhaPostgres,
    [int]$PortaPostgres = 5432,
    [string]$Repositorios = "https://github.com/casa-de-apoio-amor-fraterno"
)

$ErrorActionPreference = "Stop"
$Backend  = Split-Path -Parent $PSScriptRoot
$Raiz     = Split-Path -Parent $Backend
$Frontend = Join-Path $Raiz "abrigo-frontend"
$CaafBackend  = Join-Path $Raiz "caaf-backend"
$CaafFrontend = Join-Path $Raiz "caaf-frontend"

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
        # Sem a versao, o py escreve no stderr, e o PowerShell 5.1 trataria isso como erro fatal.
        $ErrorActionPreference = "SilentlyContinue"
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
        "--override", "--mode unattended --unattendedmodeui none --superpassword $SenhaPostgres --serverport $PortaPostgres")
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

# Pastas irmas (clona as que faltam)
foreach ($pasta in $Frontend, $CaafBackend, $CaafFrontend) {
    if (Test-Path $pasta) { continue }
    $nome = Split-Path -Leaf $pasta
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Instalar-Winget "Git.Git" "Git" }
    Etapa "Clonando $nome em $pasta"
    git clone --depth 1 "$Repositorios/$nome.git" $pasta
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao clonar $nome. Os repositorios do CAAF sao privados: entre com uma conta do GitHub que tenha acesso, ou copie a pasta $nome para $Raiz e rode de novo."
    }
}

# --- 2. Bancos e .env ------------------------------------------------------------
if (-not $Endereco) {
    # A placa que tem saida para a rede; ignora as virtuais (Hyper-V, WSL).
    $Endereco = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.IPv4Address } |
                Select-Object -First 1 | ForEach-Object { @($_.IPv4Address)[0].IPAddress }
    if (-not $Endereco) { throw "Nao achei o IP deste computador. Informe com -Endereco." }
}
$UrlCaaf   = "http://${Endereco}:$PortaCaaf"
$UrlAbrigo = "http://${Endereco}:$Porta"

function Executar-Sql($sql, $banco = "postgres") {
    $env:PGPASSWORD = $SenhaPostgres
    try { $saida = & $psql -h localhost -p $PortaPostgres -U postgres -d $banco -v ON_ERROR_STOP=1 -tAc $sql }
    finally { Remove-Item Env:\PGPASSWORD }
    if ($LASTEXITCODE -ne 0) { throw "O PostgreSQL recusou o comando. Confira a senha do usuario 'postgres'." }
    return $saida
}

function Criar-Banco($nome) {
    # O banco e o usuario dele tem o mesmo nome. Devolve a senha nova.
    $senhaDb = Nova-Senha
    $acao = if ((Executar-Sql "SELECT 1 FROM pg_roles WHERE rolname='$nome'") -match "1") { "ALTER" } else { "CREATE" }
    Executar-Sql "$acao ROLE $nome WITH LOGIN PASSWORD '$senhaDb'" | Out-Null
    # Sem o banco, a resposta e vazia, e "-notmatch" sobre o vazio nao da verdadeiro.
    if (-not ((Executar-Sql "SELECT 1 FROM pg_database WHERE datname='$nome'") -match "1")) {
        Executar-Sql "CREATE DATABASE $nome OWNER $nome ENCODING 'UTF8'" | Out-Null
    }
    # Se o pgvector estiver instalado, a primeira migracao do Abrigo ativa a extensao, e so o superusuario pode.
    if ($nome -eq "abrigo" -and (Executar-Sql "SELECT 1 FROM pg_available_extensions WHERE name='vector'") -match "1") {
        Executar-Sql "CREATE EXTENSION IF NOT EXISTS vector" $nome | Out-Null
    }
    return $senhaDb
}

function Configurar-Env($pasta, $banco, $valores) {
    # Acrescenta so o que falta: nada do que ja esta no .env e trocado.
    $arquivo = Join-Path $pasta ".env"
    $linhas = @(if (Test-Path $arquivo) { [IO.File]::ReadAllLines($arquivo) })
    $faltam = @($valores.Keys | Where-Object { $chave = $_; -not ($linhas -match "^\s*$chave\s*=") })
    if (-not ($linhas -match "^\s*DATABASE_URL\s*=")) {
        $linhas += "DATABASE_URL=postgresql+psycopg://${banco}:$(Criar-Banco $banco)@localhost:$PortaPostgres/$banco"
    }
    foreach ($chave in $faltam) { $linhas += "$chave=$($valores[$chave])" }
    # Sem BOM: pydantic-settings le .env como UTF-8 puro.
    [IO.File]::WriteAllLines($arquivo, [string[]]$linhas, (New-Object Text.UTF8Encoding $false))
    if (-not ($linhas -match "^\s*URL_CAAF\s*=\s*$([regex]::Escape($UrlCaaf))/?\s*$")) {
        Aviso "O URL_CAAF de $arquivo e diferente de $UrlCaaf. Se o endereco do computador mudou, corrija nos dois .env."
    }
    Ok "$arquivo pronto"
}

Etapa "Configurando .env e bancos de dados"
Configurar-Env $CaafBackend "caaf" ([ordered]@{
    URL_CAAF = $UrlCaaf
    URLS_SETORES = "{`"abrigo`":`"$UrlAbrigo`"}"
    APIS_SETORES = "{`"abrigo`":`"http://127.0.0.1:$Porta`"}"
    CHAVE_PRIVADA_ARQUIVO = "chaves/caaf.pem"
    # Rede local sem HTTPS: com o cookie "seguro", o navegador nao guardaria o login.
    COOKIE_SEGURO = "false"
})
Configurar-Env $Backend "abrigo" ([ordered]@{
    CORS_ORIGINS = "[`"$UrlAbrigo`"]"
    URL_CAAF = $UrlCaaf
    CAAF_JWKS_URL = "http://127.0.0.1:$PortaCaaf/api/auth/jwks"
})

# --- 3. Dependencias, telas e migracoes -------------------------------------------
function Rodar($descricao, [scriptblock]$comando) {
    & $comando
    if ($LASTEXITCODE -ne 0) { throw "$descricao falhou." }
}

function Preparar($nome, $pastaBackend, $pastaFrontend, [scriptblock]$antesDeMigrar = {}) {
    Etapa "${nome}: dependencias Python"
    Push-Location $pastaBackend
    try {
        if (-not (Test-Path ".venv\Scripts\python.exe")) { Rodar "Criar o .venv" { & $python -m venv .venv } }
        Rodar "pip install" { & .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet --disable-pip-version-check }
    } finally { Pop-Location }

    Etapa "${nome}: telas (npm ci + build) - pode levar alguns minutos"
    Push-Location $pastaFrontend
    try {
        Rodar "npm ci" { npm ci --no-audit --no-fund }
        Rodar "npm run build" { npm run build }
    } finally { Pop-Location }

    Etapa "${nome}: migracoes do banco"
    Push-Location $pastaBackend
    try {
        & $antesDeMigrar
        Rodar "alembic upgrade head" { & .venv\Scripts\alembic.exe upgrade head }
    } finally { Pop-Location }
    Ok "$nome pronto"
}
Preparar "CAAF" $CaafBackend $CaafFrontend {
    # O CAAF nao liga, nem para migrar, sem a chave que assina o login.
    if (-not (Test-Path "chaves\caaf.pem")) { Rodar "Gerar a chave do login" { & .venv\Scripts\python.exe -m app.scripts.gerar_chave } }
    if (-not (Test-Path "chaves\ia.key"))   { Rodar "Gerar a chave da IA" { & .venv\Scripts\python.exe -m app.scripts.gerar_chave_ia } }
}
Preparar "Abrigo" $Backend $Frontend

# --- 4. Primeiro administrador do CAAF --------------------------------------------
Etapa "CAAF: primeiro administrador"
Push-Location $CaafBackend
try {
    $contar = "from sqlalchemy import text; from app.core.database import engine; print(engine.connect().execute(text('SELECT count(*) FROM usuario')).scalar())"
    $quantos = Rodar "Consultar os usuarios do CAAF" { & .venv\Scripts\python.exe -c $contar }
    if ([int]$quantos -eq 0) {
        if (-not $LoginAdmin) { $LoginAdmin = Read-Host "Login do primeiro administrador (ex.: maria.silva)" }
        if (-not $NomeAdmin)  { $NomeAdmin  = Read-Host "Nome do primeiro administrador" }
        Rodar "Criar o administrador" { & .venv\Scripts\python.exe -m app.scripts.criar_administrador $LoginAdmin $NomeAdmin }
        Aviso "Anote o codigo acima. Com ele, a pessoa define a senha em $UrlCaaf/primeiro-acesso"
    } else {
        Ok "O CAAF ja tem usuarios - nenhum foi criado"
    }
} finally { Pop-Location }

# --- 5. Firewall ------------------------------------------------------------------
Etapa "Firewall (portas $PortaCaaf e $Porta, somente Rede privada)"
foreach ($regra in @{ Nome = "CAAF"; Porta = $PortaCaaf }, @{ Nome = "Abrigo"; Porta = $Porta }) {
    $titulo = "$($regra.Nome) (porta $($regra.Porta))"
    if (-not (Get-NetFirewallRule -DisplayName $titulo -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $titulo -Direction Inbound -Protocol TCP -LocalPort $regra.Porta `
            -Action Allow -Profile Private | Out-Null
    }
}
Ok "Portas liberadas. Se a rede estiver como 'Publica', mude para 'Privada' (Configuracoes > Rede)."

# --- 6. Auto-start -------------------------------------------------------------------
if ($AutoStart) {
    Etapa "Registrando inicio automatico com o Windows"
    $iniciar = Join-Path $PSScriptRoot "iniciar.ps1"
    # Uma tarefa por sistema: se um cair, o Windows reinicia so ele.
    foreach ($sistema in "CAAF", "Abrigo") {
        $acao = New-ScheduledTaskAction -Execute "powershell.exe" `
            -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$iniciar`" -Sistema $sistema -Porta $Porta -PortaCaaf $PortaCaaf"
        $gatilho = New-ScheduledTaskTrigger -AtStartup
        $cfg = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
        Register-ScheduledTask -TaskName $sistema -Action $acao -Trigger $gatilho -Settings $cfg `
            -User "SYSTEM" -RunLevel Highest -Force | Out-Null
    }
    Ok "Tarefas 'CAAF' e 'Abrigo' registradas (sobem no boot). Para iniciar agora: Start-ScheduledTask CAAF; Start-ScheduledTask Abrigo"
}

# --- Fim -------------------------------------------------------------------------------
Write-Host ""
Write-Host "Instalacao concluida." -ForegroundColor Green
Write-Host "Para iniciar:  scripts\iniciar.ps1   (ou iniciar.bat)"
Write-Host "Acesse de qualquer computador da rede, sempre por estes enderecos:"
Write-Host "    CAAF (login e usuarios):  $UrlCaaf" -ForegroundColor Cyan
Write-Host "    Abrigo:                   $UrlAbrigo" -ForegroundColor Cyan
Write-Host "Crie os usuarios da equipe no CAAF e de a cada um, inclusive ao administrador, o acesso ao Abrigo."
