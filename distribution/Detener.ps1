$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $projectRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker no esta instalado.' }
$envFile = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path -LiteralPath $envFile)) { Write-Host 'Esta copia aun no se ha iniciado.'; exit 0 }
& docker compose --env-file $envFile -f (Join-Path $projectRoot 'compose.university.yml') stop
if ($LASTEXITCODE -ne 0) { throw 'No se pudo detener el sistema local.' }
Write-Host 'Contenedores detenidos. La base de datos y las cuentas se conservan.'
