param(
    [ValidateSet('Create', 'Reset', 'Status')][string]$Action = 'Create',
    [ValidateSet('no_memory', 'reasoningbank', 'adaptive')][string]$Method,
    [string]$ArchivePath = 'D:\rb-images\postmill-populated-exposed-withimg.tar',
    [string]$MetadataPath = ''
)
$ErrorActionPreference = 'Stop'
if (-not $Method) { throw 'Specify -Method no_memory, reasoningbank, or adaptive.' }
$ports = @{ no_memory = 19021; reasoningbank = 19020; adaptive = 19022 }
$port = $ports[$Method]
$imageName = 'postmill-populated-exposed-withimg:latest'
$containerName = "rb-wa-reddit-$($Method.Replace('_', '-'))"
$labelValue = 'reasoningbank-original-reddit'
$projectDirectory = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $MetadataPath) {
    $MetadataPath = Join-Path $projectDirectory "experiment_results/reddit_qwen37_setup/environments/$Method.json"
}
$MetadataPath = [IO.Path]::GetFullPath($MetadataPath)
if (-not $MetadataPath.StartsWith($projectDirectory + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Metadata must be written inside this project.'
}

function Invoke-Docker {
    param([string[]]$DockerArgs)
    & docker @DockerArgs
    if ($LASTEXITCODE -ne 0) { throw "Docker failed: $($DockerArgs[0])" }
}

Invoke-Docker @('info', '--format', '{{.OSType}}') | Out-Null
$oldPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$imageId = & docker image inspect $imageName --format '{{.Id}}' 2>$null
$imageExists = $LASTEXITCODE -eq 0
$ErrorActionPreference = $oldPreference
if (-not $imageExists) {
    if ($Action -eq 'Status') { throw 'Reddit image has not been imported.' }
    if (-not (Test-Path -LiteralPath $ArchivePath -PathType Leaf)) { throw "Archive missing: $ArchivePath" }
    Invoke-Docker @('load', '--input', $ArchivePath)
    $imageId = & docker image inspect $imageName --format '{{.Id}}'
    if ($LASTEXITCODE -ne 0) { throw "Archive lacks expected image $imageName" }
}
$ErrorActionPreference = 'Continue'
$existingJson = & docker container inspect $containerName 2>$null
$containerExists = $LASTEXITCODE -eq 0
$ErrorActionPreference = $oldPreference
if ($containerExists) {
    $existing = ($existingJson | ConvertFrom-Json)[0]
    if ($existing.Config.Labels.'reasoningbank.project' -ne $labelValue -or $existing.Image -ne $imageId) {
        throw "Refusing to modify unrecognized container $containerName"
    }
    $portBinding = $existing.HostConfig.PortBindings.'80/tcp'[0].HostPort
    if ($portBinding -ne [string]$port) { throw "Container port mismatch: expected $port" }
}
if ($Action -eq 'Status') {
    if (-not $containerExists) { throw "Missing Reddit container $containerName" }
    Write-Host "$containerName $($existing.State.Status) http://localhost:$port"
    exit 0
}
if ($Action -eq 'Reset' -and $containerExists) {
    Invoke-Docker @('rm', '-f', $containerName)
    $containerExists = $false
}
if (-not $containerExists) {
    # Separate writable layers; no shared bind mounts or named database volumes.
    Invoke-Docker @('run', '-d', '--name', $containerName,
        '--label', "reasoningbank.project=$labelValue", '-p', "${port}:80", $imageName)
} elseif (-not $existing.State.Running) {
    Invoke-Docker @('start', $containerName)
}
$baseUrl = "http://localhost:$port"
$ready = $false
for ($attempt = 0; $attempt -lt 120; $attempt++) {
    # Windows PowerShell 5 Invoke-WebRequest can time out on this Postmill
    # response even when the same GET succeeds in curl and Chromium.
    $ErrorActionPreference = 'Continue'
    $httpCode = & curl.exe --noproxy '*' -sS -L -o NUL -w '%{http_code}' --max-time 10 $baseUrl 2>$null
    $curlOk = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $oldPreference
    if ($curlOk -and [int]$httpCode -ge 200 -and [int]$httpCode -lt 400) { $ready = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ready) { throw "Reddit website did not become ready at $baseUrl" }
$containerId = & docker container inspect $containerName --format '{{.Id}}'
$record = [ordered]@{
    website = 'reddit'; method = $Method; image = $imageName; image_id = $imageId
    container = $containerName; container_id = $containerId; base_url = $baseUrl
    host_port = $port; prepared_utc = [DateTime]::UtcNow.ToString('o')
}
[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($MetadataPath)) | Out-Null
$record | ConvertTo-Json | Set-Content -LiteralPath $MetadataPath -Encoding UTF8
Write-Host "Reddit ready: $containerName $baseUrl"
