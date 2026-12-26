# Hash the same source text on Windows developer machines and Linux CI.
$releaseInputs = @('CMakeLists.txt', 'installer.iss', 'build-release.ps1', 'release-inputs.ps1',
                   'test-portable.ps1', 'cmake', 'src', 'qml', 'assets')

function Get-ReleaseInputHash([string]$Path) {
    if ([IO.Path]::GetExtension($Path) -notin '.cpp','.h','.qml','.js','.ps1','.rc','.iss','.txt','.cmake','.md') {
        return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
    }
    $text = [IO.File]::ReadAllText($Path).Replace("`r`n", "`n")
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($text)
        return [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '')
    } finally { $sha.Dispose() }
}
