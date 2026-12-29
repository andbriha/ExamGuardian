param(
    [Parameter(Mandatory)][string]$Destination,
    [string]$Database = 'examguardian_db',
    [string]$DatabaseUser = 'postgres',
    [string]$ProjectName,
    [string]$EnvFile,
    [string[]]$ComposeFile,
    [switch]$MetadataOnly
)
$ErrorActionPreference = 'Stop'
if ($Database -notmatch '^[a-zA-Z0-9_]+$' -or $DatabaseUser -notmatch '^[a-zA-Z0-9_]+$') { throw 'Invalid database identifier.' }
$target = [System.IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $target) { throw 'Choose a new empty backup directory.' }
New-Item -ItemType Directory -Path $target | Out-Null

$composeArgs = @()
if ($ProjectName) {
    $composeArgs += @('--project-name', $ProjectName)
}
if ($EnvFile) {
    $composeArgs += @('--env-file', $EnvFile)
}
if ($ComposeFile) {
    foreach ($entry in $ComposeFile) {
        foreach ($file in ($entry -split ',')) {
            $trimmed = $file.Trim()
            if ($trimmed) { $composeArgs += @('-f', $trimmed) }
        }
    }
}
function Invoke-Compose {
    param([Parameter(ValueFromRemainingArguments)]$Args)
    & docker compose @composeArgs @Args
}

$archive = '/tmp/examguardian-' + [Guid]::NewGuid().ToString('N') + '.dump'
try {
    Invoke-Compose exec -T db pg_dump -U $DatabaseUser -d $Database -Fc -f $archive
    if ($LASTEXITCODE -ne 0) { throw 'Database backup failed.' }
    Invoke-Compose cp "db:$archive" (Join-Path $target 'database.dump')
    if ($LASTEXITCODE -ne 0) { throw 'Database archive copy failed.' }
} finally {
    Invoke-Compose exec -T db rm -f $archive 2>$null | Out-Null
}

if (-not $MetadataOnly) {
    Invoke-Compose cp 'api:/app/ExamVideos' (Join-Path $target 'videos')
    if ($LASTEXITCODE -ne 0) { throw 'Video backup failed.' }
    Invoke-Compose cp 'api:/app/InferenceImages' (Join-Path $target 'images')
    if ($LASTEXITCODE -ne 0) { throw 'Image backup failed.' }
}
Invoke-Compose cp 'api:/app/credential-keys' (Join-Path $target 'credential-keys')
if ($LASTEXITCODE -ne 0) { throw 'Credential key backup failed. Password documents need both the database and these keys.' }

$stateArchive = '/tmp/backup-' + [Guid]::NewGuid().ToString('N')
# Keep Python free of embedded quotes so Windows PowerShell 5.1 preserves the script argument verbatim.
$backupCode = 'import sqlite3,pathlib,sys; p=pathlib.Path(sys.argv[1]); p.mkdir(); files=list(pathlib.Path(sys.argv[2]).glob(sys.argv[3])); [sqlite3.connect(str(f)).backup(sqlite3.connect(str(p/f.name))) for f in files]'
$cleanupCode = 'import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)'
try {
    Invoke-Compose exec -T ai_service python -c $backupCode $stateArchive '/app/state' '*.sqlite3'
    if ($LASTEXITCODE -ne 0) { throw 'Inference state backup failed.' }
    Invoke-Compose cp "ai_service:$stateArchive" (Join-Path $target 'state')
    if ($LASTEXITCODE -ne 0) { throw 'Inference state archive copy failed.' }
} finally {
    Invoke-Compose exec -T ai_service python -c $cleanupCode $stateArchive 2>$null | Out-Null
}

@{database=$Database; databaseUser=$DatabaseUser; createdUtc=[DateTime]::UtcNow.ToString('O'); format=1; metadataOnly=[bool]$MetadataOnly} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $target 'backup.json') -Encoding utf8
$checksums = @(Get-ChildItem -LiteralPath $target -Recurse -File | ForEach-Object {
    @{Path=$_.FullName.Substring($target.TrimEnd([IO.Path]::DirectorySeparatorChar).Length+1); Hash=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash}
})
$checksums | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $target 'checksums.json') -Encoding UTF8
Write-Output "Backup created: $target. For a coherent checkpoint, run after active attempts and outboxes have drained."
