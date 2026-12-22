<#
  Migra os dados do MySQL legado (Argos/sgf_abrigo) para o PostgreSQL novo, usando o ETL do projeto
  (app\scripts\etl_migracao.py). O MySQL e SOMENTE LIDO - nada e gravado nele.

  Padrao: DRY-RUN (le e transforma, mas nao grava no Postgres). Para gravar de verdade: -Confirmar.

  Uso:
    scripts\migrar-dados.ps1                       # dry-run, pergunta host/porta/usuario/banco/senha do MySQL
    scripts\migrar-dados.ps1 -Confirmar            # grava no Postgres + hasheia as senhas dos usuarios
    scripts\migrar-dados.ps1 -MysqlHost localhost -MysqlPorta 3306 -MysqlBanco sgf_abrigo -MysqlUsuario root

  Pre-requisitos: instalar.ps1 ja executado; Postgres do Abrigo ainda sem dados (o ETL so insere).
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

# O .env nao pode estar apontando pra outro banco que nao o do Abrigo novo.
$checa = @'
from sqlalchemy import text
from app.core.database import engine
with engine.connect() as c:
    pessoas = c.execute(text("SELECT count(*) FROM pessoa")).scalar()
    logins = [r[0] for r in c.execute(text("SELECT login FROM usuario"))]
print(pessoas, ",".join(logins))
'@
$estado = ($checa | & $py -).Trim() -split " ", 2
$qtdPessoas = [int]$estado[0]
$logins = if ($estado.Count -gt 1 -and $estado[1]) { $estado[1] -split "," } else { @() }

if ($Confirmar) {
    if ($qtdPessoas -gt 0) { throw "O Postgres ja tem $qtdPessoas pessoas. O ETL so funciona em banco vazio - abortando para nao duplicar/colidir." }
    if ($logins.Count -gt 1 -or ($logins.Count -eq 1 -and $logins[0] -ne "admin")) {
        throw "A tabela usuario ja tem dados alem do 'admin' do instalador ($($logins -join ', ')). Abortando."
    }
    Write-Host "ATENCAO: vai gravar no Postgres do Abrigo. Antes, faca backup do MySQL (mysqldump) por precaucao." -ForegroundColor Yellow
    if ((Read-Host "Digite SIM para continuar") -ne "SIM") { Write-Host "Cancelado."; exit 0 }

    # Os ids dos usuarios legados colidiriam com o 'admin' criado pelo instalador: remove-o e recria no fim.
    $removeuAdmin = $logins -contains "admin"
    if ($removeuAdmin) {
        "from sqlalchemy import text`nfrom app.core.database import engine`nwith engine.begin() as c: c.execute(text(`"DELETE FROM usuario WHERE login='admin'`"))" | & $py -
    }
    & $py -m app.scripts.etl_migracao --mysql-url $url --confirmar
    if ($LASTEXITCODE -ne 0) { throw "ETL falhou. Pode ter carregado parte das tabelas: nao repita sem limpar o banco (veja docs\migracao-postgres.md)." }
    & $py -m app.scripts.hash_senhas_pendentes --confirmar
    if ($removeuAdmin) {
        $chars = ([char[]]'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789')
        $nova = -join (1..12 | ForEach-Object { $chars | Get-Random })
        & $py -m app.scripts.criar_usuario admin $nova "Administrador" "Assistente Social"
        Write-Host "Admin recriado. Login: admin  Senha: $nova  (anote; os usuarios do sistema antigo continuam com as senhas deles)" -ForegroundColor Yellow
    }
    Write-Host "Migracao concluida. Compare as contagens acima com o MySQL de origem." -ForegroundColor Green
} else {
    & $py -m app.scripts.etl_migracao --mysql-url $url
    Write-Host "`nDRY-RUN: nada foi gravado. Se as contagens estiverem coerentes, rode de novo com -Confirmar." -ForegroundColor Cyan
}
