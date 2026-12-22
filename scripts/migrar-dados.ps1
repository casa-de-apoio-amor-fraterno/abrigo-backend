<#
  Migra os dados do MySQL legado (Argos/sgf_abrigo) para o PostgreSQL novo, usando o ETL do projeto
  (app\scripts\etl_migracao.py). O MySQL e SOMENTE LIDO - nada e gravado nele.

  Os usuarios antigos NAO sao migrados: a tabela nem e lida. A equipe usa o login do CAAF, e os registros
  antigos aparecem como feitos por "Usuario antigo".

  Padrao: DRY-RUN (le e transforma, mas nao grava no Postgres). Para gravar de verdade: -Confirmar.

  Uso:
    scripts\migrar-dados.ps1                       # dry-run, pergunta host/porta/usuario/banco/senha do MySQL
    scripts\migrar-dados.ps1 -Confirmar            # grava no Postgres
    scripts\migrar-dados.ps1 -MysqlHost localhost -MysqlPorta 3306 -MysqlBanco sgf_abrigo -MysqlUsuario root

  Pre-requisitos: instalar.ps1 ja executado; Postgres do Abrigo ainda sem cadastros (o ETL confere antes de gravar).
#>
[CmdletBinding()]
param(
    [string]$MysqlHost = "localhost",
    [int]$MysqlPorta = 3306,
    [string]$MysqlBanco,
    [string]$MysqlUsuario,
    [switch]$Confirmar
)
$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
Set-Location $Backend
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Rode scripts\instalar.ps1 antes." }

# Driver MySQL (so usado na migracao, por isso nao esta no requirements.txt)
& $py -m pip install "pymysql>=1.1" --quiet

if (-not $MysqlBanco)   { $MysqlBanco   = Read-Host "Nome do banco MySQL (ex.: sgf_abrigo)" }
if (-not $MysqlUsuario) { $MysqlUsuario = Read-Host "Usuario do MySQL" }
$sec = Read-Host "Senha do MySQL" -AsSecureString
$senha = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$url = "mysql+pymysql://{0}:{1}@{2}:{3}/{4}" -f [uri]::EscapeDataString($MysqlUsuario),
        [uri]::EscapeDataString($senha), $MysqlHost, $MysqlPorta, $MysqlBanco

if ($Confirmar) {
    Write-Host "ATENCAO: vai gravar no Postgres do Abrigo. Antes, faca backup do MySQL (mysqldump) por precaucao." -ForegroundColor Yellow
    if ((Read-Host "Digite SIM para continuar") -ne "SIM") { Write-Host "Cancelado."; exit 0 }
    & $py -m app.scripts.etl_migracao --mysql-url $url --confirmar
    if ($LASTEXITCODE -ne 0) { throw "A migracao parou - veja a mensagem acima. Se alguma tabela ja tinha sido carregada, nao repita sem limpar o banco (veja docs\migracao-postgres.md)." }
    Write-Host "Migracao concluida. Compare as contagens acima com o MySQL de origem." -ForegroundColor Green
} else {
    & $py -m app.scripts.etl_migracao --mysql-url $url
    if ($LASTEXITCODE -ne 0) { throw "A simulacao falhou - veja a mensagem acima." }
    Write-Host "`nDRY-RUN: nada foi gravado. Se as contagens estiverem coerentes, rode de novo com -Confirmar." -ForegroundColor Cyan
}
