[CmdletBinding()]
param([string]$Profile = 'sopm-demo')

$ErrorActionPreference = 'Stop'
$projectRoot = Resolve-Path (Join-Path $PSScriptRoot '../..')

function Invoke-SopmCommand {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program exited with status $LASTEXITCODE"
    }
}

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath '.env')) {
        throw 'Create .env with start-demo.ps1 before deploying, or supply the three secrets listed in .env.example.'
    }
    Invoke-SopmCommand minikube @('-p', $Profile, 'status')
    Invoke-SopmCommand docker @('compose', 'build')

    $manifests = (Invoke-SopmCommand kubectl @('kustomize', 'backend/infra/k8s')) -join [Environment]::NewLine
    foreach ($service in @('gateway', 'scheduler', 'worker')) {
        $localImage = "sopm-${service}:latest"
        $imageId = Invoke-SopmCommand docker @('image', 'inspect', '--format', '{{.Id}}', $localImage)
        if ($imageId -notmatch '^sha256:[0-9a-f]{64}$') {
            throw "Could not read the image ID for $localImage"
        }
        $deployedImage = "sopm-${service}:$($imageId.Substring(7, 16))"
        Invoke-SopmCommand docker @('tag', $localImage, $deployedImage)
        Invoke-SopmCommand minikube @('-p', $Profile, 'image', 'load', '--daemon', $deployedImage)
        $manifests = $manifests.Replace("image: $localImage", "image: $deployedImage")
    }

    $apply = @('--context', $Profile, 'apply')
    $inNamespace = @('--context', $Profile, '-n', 'sopm')
    Invoke-SopmCommand kubectl ($apply + @('-f', 'backend/infra/k8s/namespace.yaml'))

    # Serialize the Secret in memory so tokens never appear in process arguments.
    $values = @{}
    foreach ($line in Get-Content -LiteralPath '.env') {
        if ($line -match '^(SOPM_API_TOKEN|SOPM_INTERNAL_TOKEN|POSTGRES_PASSWORD|SOPM_API_TOKENS)=(.+)$') {
            $value = $Matches[2].Trim()
            if ($value.StartsWith("'") -and $value.EndsWith("'")) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$Matches[1]] = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($value))
        }
    }
    foreach ($key in @('SOPM_API_TOKEN', 'SOPM_INTERNAL_TOKEN', 'POSTGRES_PASSWORD')) {
        if (-not $values.ContainsKey($key)) {
            throw "Missing $key in .env"
        }
    }
    $secret = @{
        apiVersion = 'v1'
        kind = 'Secret'
        metadata = @{ name = 'sopm-demo-secrets'; namespace = 'sopm' }
        data = $values
    } | ConvertTo-Json -Depth 5 -Compress
    $secret | & kubectl @apply --server-side -f -
    if ($LASTEXITCODE -ne 0) { throw 'Could not apply the SOPM Secret' }

    $version = Invoke-SopmCommand kubectl ($inNamespace + @(
        'get', 'secret', 'sopm-demo-secrets', '-o', 'jsonpath={.metadata.resourceVersion}'
    ))
    if ($version -notmatch '^\d+$') { throw 'Could not read the Secret resource version' }
    $manifests = $manifests.Replace(
        'sopm.local/secret-version: deployment-placeholder',
        ('sopm.local/secret-version: "{0}"' -f $version)
    )
    $manifests | & kubectl @apply -f -
    if ($LASTEXITCODE -ne 0) { throw 'Could not apply the SOPM manifests' }

    foreach ($resource in @('statefulset/postgres', 'deployment/worker', 'deployment/scheduler', 'deployment/gateway')) {
        Invoke-SopmCommand kubectl ($inNamespace + @('rollout', 'status', $resource, '--timeout=180s'))
    }
    Write-Host "Run kubectl --context $Profile -n sopm port-forward svc/gateway-service 8081:80"
} finally {
    Pop-Location
}
