param(
    [ValidateSet('Create', 'Reset', 'Status')][string]$Action = 'Create',
    [string]$ArchivePath = 'D:\rb-images\shopping_admin_final_0719.tar',
    [ValidatePattern('^rb-wa-admin(?:-[a-z0-9-]+)?$')][string]$ContainerName = 'rb-wa-admin',
    [ValidateRange(18020,18029)][int]$HostPort = 18020,
    [string]$MetadataPath = ''
)
$ErrorActionPreference = 'Stop'
$imageName = 'shopping_admin_final_0719:latest'
$baseUrl = "http://localhost:$HostPort"
$labelValue = 'reasoningbank-original-admin'
if (-not $MetadataPath) { $MetadataPath = Join-Path $PSScriptRoot 'admin_environment.json' }
$projectDirectory = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$MetadataPath = [IO.Path]::GetFullPath($MetadataPath)
if (-not $MetadataPath.StartsWith($projectDirectory + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Metadata must be written inside this project.'
}
[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($MetadataPath)) | Out-Null

function Invoke-Docker {
    param([string[]]$DockerArgs)
    & docker @DockerArgs
    if ($LASTEXITCODE -ne 0) { throw "Docker failed: $($DockerArgs[0])" }
}

Invoke-Docker @('info', '--format', '{{.OSType}}')
$oldPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$imageId = & docker image inspect $imageName --format '{{.Id}}' 2>$null
$imageExists = $LASTEXITCODE -eq 0
$existing = & docker container inspect $containerName 2>$null
$containerExists = $LASTEXITCODE -eq 0
$ErrorActionPreference = $oldPreference
if ($Action -eq 'Status') {
    if (-not $containerExists) { throw 'Project Admin container is not created yet.' }
    $existing | ConvertFrom-Json | Select-Object Name, Image, State, NetworkSettings
    exit 0
}
if (-not $imageExists) {
    if (-not (Test-Path -LiteralPath $ArchivePath -PathType Leaf)) { throw "Archive missing: $ArchivePath" }
    Write-Host "Loading original image from $ArchivePath (can take several minutes)..."
    Invoke-Docker @('load', '--input', $ArchivePath)
    $imageId = & docker image inspect $imageName --format '{{.Id}}'
    if ($LASTEXITCODE -ne 0) { throw "Archive did not contain expected image $imageName" }
}
if ($containerExists) {
    $details = ($existing | ConvertFrom-Json)[0]
    if ($details.Config.Labels.'reasoningbank.project' -ne $labelValue -or $details.Image -ne $imageId) {
        throw "Refusing to modify unrecognized container $containerName"
    }
    if ($Action -eq 'Create') {
        Write-Host 'Project container already exists. Use -Action Reset for a fresh experiment.'
        exit 0
    }
    # This project's disposable website state must start fresh for each baseline.
    Invoke-Docker @('rm', '-f', $containerName)
}
Invoke-Docker @('run', '-d', '--name', $containerName,
    '--label', "reasoningbank.project=$labelValue", '-p', "${HostPort}:80", $imageName)
Write-Host 'Waiting for the Admin database...'
$ready = $false
for ($attempt = 0; $attempt -lt 120; $attempt++) {
    $ErrorActionPreference = 'Continue'
    & docker exec $containerName mysqladmin ping -u magentouser -pMyPassword --silent 2>$null | Out-Null
    $ready = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $oldPreference
    if ($ready) { break }
    Start-Sleep -Seconds 5
}
if (-not $ready) { throw 'Admin database did not become ready within 10 minutes.' }
$magento = '/var/www/magento2/bin/magento'
Invoke-Docker @('exec', $containerName, 'php', $magento, 'setup:store-config:set', "--base-url=$baseUrl")
$sql = "UPDATE core_config_data SET value='$baseUrl/' WHERE path='web/secure/base_url';"
Invoke-Docker @('exec', $containerName, 'mysql', '-u', 'magentouser', '-pMyPassword', 'magentodb', '-e', $sql)
Invoke-Docker @('exec', $containerName, 'php', $magento, 'config:set', 'admin/security/password_is_forced', '0')
Invoke-Docker @('exec', $containerName, 'php', $magento, 'config:set', 'admin/security/password_lifetime', '0')
Invoke-Docker @('exec', $containerName, 'php', $magento, 'cache:flush')
$containerId = & docker container inspect $containerName --format '{{.Id}}'
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the project Admin container.' }
$record = [ordered]@{
    image = $imageName; image_id = $imageId; container = $containerName
    container_id = $containerId; base_url = "$baseUrl/admin"
    prepared_utc = [DateTime]::UtcNow.ToString('o')
}
$record | ConvertTo-Json | Set-Content -LiteralPath $MetadataPath -Encoding UTF8
Write-Host "Admin ready: $baseUrl/admin"
