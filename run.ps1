# Arranca toda la plataforma con un comando: .\run.ps1
# Prepara el .env si falta (con un JWT_SECRET aleatorio) y levanta Docker Compose.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Falta Docker: https://docs.docker.com/get-docker/'
}

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host 'Se creó .env a partir de .env.example.'
}

$lines = Get-Content .env
if ($lines -contains 'JWT_SECRET=') {
    $bytes = New-Object byte[] 36
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = [Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x'
    $lines = $lines | ForEach-Object { if ($_ -eq 'JWT_SECRET=') { "JWT_SECRET=$secret" } else { $_ } }
    [IO.File]::WriteAllLines((Join-Path $PWD '.env'), $lines, (New-Object Text.UTF8Encoding $false))
    Write-Host 'Se generó un JWT_SECRET aleatorio.'
}

$missing = 'OPENAI_API_KEY', 'PINECONE_API_KEY' | Where-Object { -not ($lines -match "^$_=.+") }
if ($missing) {
    throw "Completa en .env: $($missing -join ', ') y vuelve a ejecutar .\run.ps1"
}

# Docker escribe su progreso por stderr; en Windows PowerShell 5.1 eso no es un error.
$ErrorActionPreference = 'Continue'
docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw 'docker compose falló.' }
$ErrorActionPreference = 'Stop'

Write-Host 'Esperando a que la API esté lista...'
foreach ($i in 1..90) {
    try {
        Invoke-WebRequest http://localhost:8000/health -UseBasicParsing -TimeoutSec 2 | Out-Null
        Write-Host ''
        Write-Host 'Listo:'
        Write-Host '  Interfaz   http://localhost:8000/        (cuentas demo en la pantalla de acceso)'
        Write-Host '  API docs   http://localhost:8000/docs'
        Write-Host '  Trazas     http://localhost:6006'
        Write-Host 'Detener: docker compose down'
        exit 0
    } catch { Start-Sleep -Seconds 2 }
}
throw 'La API no respondió a tiempo. Revisa: docker compose logs api worker ingest'