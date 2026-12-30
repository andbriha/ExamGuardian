param(
    [Parameter(Mandatory)][string]$BackupDirectory,
    [Parameter(Mandatory)][string]$Destination,
    [ValidateRange(1, 20)][int]$Runs = 1,
    [int]$Port = 56566
)
$ErrorActionPreference = 'Stop'
# Keep restored files for inspection. Only dispose of the isolated test database.
$backup = (Resolve-Path -LiteralPath $BackupDirectory).Path
$checksums = Get-Content -LiteralPath (Join-Path $backup 'checksums.json') -Raw | ConvertFrom-Json
$restore = Join-Path $PSScriptRoot '../scripts/Restore-Checkpoint.ps1'
for ($i = 1; $i -le $Runs; $i++) {
    $target = Join-Path $Destination "run-$i"
    & $restore -BackupDirectory $backup -Destination $target -Port $Port
    $meta = Get-Content -LiteralPath (Join-Path $target 'restore.json') -Raw | ConvertFrom-Json
    if ($meta.container -notmatch '^examguardian-restore-[a-f0-9]{12}$' -or
        $meta.dataVolume -ne "$($meta.container)-data") { throw 'Unexpected restore metadata.' }
    try {
        $count = docker exec $meta.container psql -U restore -d examguardian_restore -At -c 'SELECT COUNT(*) FROM "Exams"'
        if ($LASTEXITCODE -ne 0) { throw 'Restored exam table is unreadable.' }
        $verified = 0
        foreach ($entry in $checksums) {
            if ($entry.Path -notmatch '^(videos|images|state|credential-keys)[/\\]') { continue }
            $hash = (Get-FileHash -LiteralPath (Join-Path $target $entry.Path) -Algorithm SHA256).Hash
            if ($hash -ne $entry.Hash) { throw "Restored file differs: $($entry.Path)" }
            $verified++
        }
        Write-Output "PASS $i/$Runs. Restored $count exams. Matched $verified files."
    } finally {
        docker rm -f $meta.container | Out-Null
        docker volume rm $meta.dataVolume | Out-Null
    }
}
