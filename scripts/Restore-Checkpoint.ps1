param([Parameter(Mandatory)][string]$BackupDirectory, [Parameter(Mandatory)][string]$Destination, [int]$Port=55433)
$ErrorActionPreference = 'Stop'
$backup = [IO.Path]::GetFullPath($BackupDirectory)
$target = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $target) { throw 'Restore requires a new empty directory.' }
if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Invalid local test port.' }
$checksums = Get-Content -LiteralPath (Join-Path $backup 'checksums.json') -Raw | ConvertFrom-Json
foreach ($entry in $checksums) {
    $file = [IO.Path]::GetFullPath((Join-Path $backup $entry.Path))
    if (!$file.StartsWith($backup + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Archive path escapes the backup directory.' }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $entry.Hash) { throw "Backup checksum mismatch: $($entry.Path)" }
}
New-Item -ItemType Directory -Path $target | Out-Null
$backupMetaPath = Join-Path $backup 'backup.json'
$backupMeta = if (Test-Path -LiteralPath $backupMetaPath) { Get-Content -LiteralPath $backupMetaPath -Raw | ConvertFrom-Json } else { $null }
$isMetadataOnly = ($null -ne $backupMeta) -and ($null -ne $backupMeta.PSObject.Properties['metadataOnly']) -and ([bool]$backupMeta.metadataOnly)
Copy-Item -LiteralPath (Join-Path $backup 'state') -Destination (Join-Path $target 'state') -Recurse
foreach ($folder in @('videos','images')) {
    $sourceFolder = Join-Path $backup $folder
    if (Test-Path -LiteralPath $sourceFolder) {
        Copy-Item -LiteralPath $sourceFolder -Destination (Join-Path $target $folder) -Recurse
    } elseif ($isMetadataOnly) {
        New-Item -ItemType Directory -Path (Join-Path $target $folder) | Out-Null
    } else {
        throw "Backup folder missing: $folder"
    }
}
if (Test-Path -LiteralPath (Join-Path $backup 'credential-keys')) {
    Copy-Item -LiteralPath (Join-Path $backup 'credential-keys') -Destination (Join-Path $target 'credential-keys') -Recurse
}
$name = 'examguardian-restore-' + [Guid]::NewGuid().ToString('N').Substring(0,12)
$bytes=New-Object byte[] 32
$random=[Security.Cryptography.RandomNumberGenerator]::Create()
try { $random.GetBytes($bytes) } finally { $random.Dispose() }
$secret=[Convert]::ToBase64String($bytes)
$environment = Join-Path $target '.restore.env'
"POSTGRES_PASSWORD=$secret" | Set-Content -LiteralPath $environment -Encoding ascii
try {
    docker run --detach --name $name --env-file $environment -e POSTGRES_USER=restore -e POSTGRES_DB=examguardian_restore -p "127.0.0.1:${Port}:5432" --mount "type=volume,source=${name}-data,target=/var/lib/postgresql/data" postgres:16-alpine
    if ($LASTEXITCODE -ne 0) { throw 'Could not start isolated restore database.' }
} finally {
    Remove-Item -LiteralPath $environment -Force -ErrorAction SilentlyContinue
}
# The image starts a temporary Unix socket server during initialization.
# Only the final PostgreSQL process listens on TCP.
Write-Output "Isolated restore container: $name. To clean up after diagnosis, run docker rm -f $name and docker volume rm ${name}-data."
$ready=$false
for ($i=0;$i -lt 30;$i++) {
    docker exec $name pg_isready -h 127.0.0.1 -U restore -d examguardian_restore *> $null
    if ($LASTEXITCODE -eq 0) { $ready=$true; break }
    Start-Sleep -Seconds 1
}
if (!$ready) { throw 'Restore database did not become ready.' }
docker cp (Join-Path $backup 'database.dump') "${name}:/tmp/database.dump"
if ($LASTEXITCODE -ne 0) { throw 'Could not copy database archive.' }
docker exec $name pg_restore -U restore -d examguardian_restore --no-owner --no-privileges --exit-on-error /tmp/database.dump
if ($LASTEXITCODE -ne 0) { throw 'Restore failed. The isolated files and container are preserved for diagnosis.' }
docker exec $name rm -f /tmp/database.dump *> $null
@{container=$name; dataVolume="${name}-data"; port=$Port; database='examguardian_restore'; user='restore'; sourceBackup=$backup; metadataOnly=$isMetadataOnly} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $target 'restore.json') -Encoding utf8
Write-Output "Restored into isolated container $name on localhost:$Port. Media and inference state: $target. Original deployment is unchanged."
