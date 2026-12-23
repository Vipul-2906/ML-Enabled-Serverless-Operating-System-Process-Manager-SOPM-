[CmdletBinding()]
param([ValidateRange(1024, 65535)][int]$Port = 8080)

$ErrorActionPreference = 'Stop'
$projectRoot = Resolve-Path (Join-Path $PSScriptRoot '../..')
$envPath = Join-Path $projectRoot '.env'

function New-SopmSecret {
    $bytes = New-Object byte[] 32
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
        return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $generator.Dispose()
    }
}

if (-not (Test-Path -LiteralPath $envPath)) {
    $config = @(
        "SOPM_API_TOKEN=$(New-SopmSecret)"
        "SOPM_INTERNAL_TOKEN=$(New-SopmSecret)"
        "POSTGRES_PASSWORD=$(New-SopmSecret)"
        "SOPM_PORT=$Port"
    )
    [IO.File]::WriteAllLines($envPath, $config, [Text.UTF8Encoding]::new($false))
}

Push-Location $projectRoot
try {
    docker compose up --build --detach --wait
    if ($LASTEXITCODE -ne 0) {
        throw 'SOPM did not become ready. Check docker compose logs.'
    }
    $portMapping = docker compose port gateway 8080
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker could not report the gateway address.'
    }
    Write-Host "Dashboard http://$portMapping"
    Write-Host "Use the SOPM_API_TOKEN from $envPath to connect."
} finally {
    Pop-Location
}
