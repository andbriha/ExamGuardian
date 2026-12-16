param(
    [ValidateSet('development','production')][string]$Flavor = 'production',
    [string]$Landing = (Join-Path $PSScriptRoot '../Landing')
)
$ErrorActionPreference = 'Stop'
$client = (Resolve-Path (Join-Path $PSScriptRoot '../Client')).Path
$suffix = if ($Flavor -eq 'production') { 'Prod' } else { 'Dev' }
$manifest = Get-Content -LiteralPath (Join-Path $Landing "release-manifest_$suffix.json") -Raw | ConvertFrom-Json
if ($manifest.flavor -ne $Flavor) { throw "Expected a $Flavor manifest." }

foreach ($name in "ExamGuardian_Setup_$suffix.exe", "ExamGuardian_Client_$suffix.zip") {
    $entry = @($manifest.files | Where-Object path -eq $name)
    if ($entry.Count -ne 1 -or (Get-FileHash -LiteralPath (Join-Path $Landing $name)).Hash -ne $entry[0].sha256) {
        throw "Package does not match the manifest: $name"
    }
}

# Compare both directions to detect new files and removed resources.
$inputs = @('CMakeLists.txt', 'installer.iss', 'build-release.ps1', 'src', 'qml', 'assets')
$current = @(git -C $client ls-files --cached --others --exclude-standard -- $inputs)
if ($LASTEXITCODE -ne 0 -or !$current.Count) { throw 'Cannot enumerate client sources.' }
$recorded = $manifest.sources.PSObject.Properties.Name | Where-Object {
    ($_ -split '/', 2)[0] -in $inputs
}
$changes = foreach ($path in (($current + $recorded) | Sort-Object -Unique)) {
    $file = Join-Path $client $path
    if ($path -notin $current -or !(Test-Path -LiteralPath $file -PathType Leaf) -or
        (Get-FileHash -LiteralPath $file).Hash -ne $manifest.sources.$path) {
        $path
    }
}
if ($changes) { throw "Rebuild the $Flavor client. Changed inputs: $($changes -join ', ')" }
Write-Output "Verified $Flavor installer, ZIP and $($current.Count) client inputs."
