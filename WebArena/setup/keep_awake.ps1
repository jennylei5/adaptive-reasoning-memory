param([Parameter(Mandatory=$true)][DateTimeOffset]$Until,
      [Parameter(Mandatory=$true)][string]$LogPath,
      [string]$StopFlag = '')
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ReasoningBankPower {
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern uint SetThreadExecutionState(uint flags);
}
'@
try {
    $result = [ReasoningBankPower]::SetThreadExecutionState([uint32]2147483649)
    if ($result -eq 0) { throw 'Could not acquire the temporary system-awake request.' }
    "Started temporary system-awake request at $([DateTimeOffset]::Now.ToString('o')); PID=$PID" | Add-Content -LiteralPath $LogPath
    while ([DateTimeOffset]::UtcNow -lt $Until.ToUniversalTime()) {
        if ($StopFlag -and (Test-Path -LiteralPath $StopFlag)) { break }
        Start-Sleep -Seconds 20
    }
} finally {
    [ReasoningBankPower]::SetThreadExecutionState([uint32]2147483648) | Out-Null
    "Released system-awake request at $([DateTimeOffset]::Now.ToString('o'))" | Add-Content -LiteralPath $LogPath
}
