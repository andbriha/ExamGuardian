# WSL and Hyper-V can reserve different TCP ranges after a reboot. Probe only
# loopback, and keep explicit port overrides unchanged for external test tools.
function Resolve-DisposablePort {
    param([int]$Preferred, [int[]]$Excluded, [switch]$Explicit)

    if ($Explicit) { return $Preferred }
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $port = if ($attempt -eq 0) { $Preferred } else { 0 }
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
        try {
            $listener.ExclusiveAddressUse = $true
            $listener.Start()
            $bound = $listener.LocalEndpoint.Port
            if ($bound -ge 1024 -and $bound -notin $Excluded) {
                if ($bound -ne $Preferred) {
                    Write-Host "Using loopback port $bound instead of unavailable test port $Preferred."
                }
                return $bound
            }
        } catch [System.Net.Sockets.SocketException] {
            if ($attempt -gt 0) { throw }
        } finally {
            $listener.Stop()
        }
    }
    throw "Could not select a disposable loopback port for $Preferred."
}
