$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $projectRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Instala Docker Desktop para Windows (contenedores Linux): https://docs.docker.com/desktop/setup/install/windows-install/ . Luego abre Docker Desktop y ejecuta este iniciador otra vez.'
}
& docker info --format '{{.OSType}}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Abre Docker Desktop y espera a que su motor este funcionando.' }
& docker compose version | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Se necesita Docker Desktop con Docker Compose v2.' }
$envFile = Join-Path $PSScriptRoot '.env'
$accountFile = Join-Path $PSScriptRoot 'Cuentas-locales.txt'
$names = @('DJANGO_SECRET_KEY', 'JWT_SIGNING_KEY', 'DB_OWNER_PASSWORD', 'DB_APP_PASSWORD',
    'DEMO_ADMIN_PASSWORD', 'DEMO_TEACHER_PASSWORD', 'DEMO_GUARDIAN_PASSWORD', 'DEMO_STUDENT_PASSWORD')
function New-LocalSecret {
    $bytes = New-Object byte[] 48
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
}
if (-not (Test-Path -LiteralPath $envFile)) {
    $values = @{}
    foreach ($name in $names) { $values[$name] = New-LocalSecret }
    $lines = @('DEMO_WEB_PORT=8787')
    foreach ($name in $names) { $lines += "$name=$($values[$name])" }
    $lines | Set-Content -LiteralPath $envFile -Encoding Ascii
    @('CUENTAS DE ESTA INSTALACION LOCAL. Datos ficticios; no sirven en Render.',
        "Administracion: admin_demo / $($values['DEMO_ADMIN_PASSWORD'])",
        "Docente: natalia.ferrada / $($values['DEMO_TEACHER_PASSWORD'])",
        "Apoderada: valentina.munoz / $($values['DEMO_GUARDIAN_PASSWORD'])",
        "Alumna: lucia.valdes / $($values['DEMO_STUDENT_PASSWORD'])",
        'Otros perfiles tienen claves aleatorias o requieren activacion desde Administracion.',
        'Conserva .env y este archivo fuera de repositorios publicos. No se regeneran al reiniciar.') |
        Set-Content -LiteralPath $accountFile -Encoding UTF8
}
$configuration = @{}
foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^([A-Z_]+)=([A-Za-z0-9_-]+)$') { $configuration[$matches[1]] = $matches[2] }
    else { throw 'El archivo local .env tiene un formato inesperado. No se reemplazara automaticamente.' }
}
foreach ($name in $names) {
    if (-not $configuration.ContainsKey($name) -or $configuration[$name].Length -lt 32) {
        throw 'El archivo local .env esta incompleto. Conserva los archivos y solicita revision.'
    }
}
$port = 0
if (-not [int]::TryParse($configuration['DEMO_WEB_PORT'], [ref]$port) -or $port -lt 1024 -or $port -gt 65535) {
    throw 'DEMO_WEB_PORT debe estar entre 1024 y 65535.'
}
# Compose environment has precedence over --env-file. Clear only these names
# in this launcher process, without changing user/system environment variables.
foreach ($name in @($names) + @('DEMO_WEB_PORT')) {
    [Environment]::SetEnvironmentVariable($name, $null, 'Process')
}
$composeArgs = @('compose', '--env-file', $envFile, '-f', (Join-Path $projectRoot 'compose.university.yml'))
& docker @composeArgs config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Docker no pudo validar la configuracion local.' }
Write-Host 'Preparando PostgreSQL, Django y la web. La primera descarga puede tardar varios minutos.'
& docker @composeArgs up -d --build
if ($LASTEXITCODE -ne 0) { throw 'La instalacion no termino. Consulta docker compose logs sin compartir claves.' }
$origin = "http://127.0.0.1:$port"
$ready = $false
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "$origin/healthz/" -TimeoutSec 3
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ready) { throw 'El sistema todavia no responde. Revisa el estado en Docker Desktop.' }
Write-Host "Sistema local listo: $origin"
Write-Host "Cuentas: $accountFile"
Start-Process $origin
