# Run commands in the mini shell over USB serial and print the output.
# Usage: serial.ps1 [-Wait SECONDS] [-Timeout SECONDS] "command" ["command" ...]
[CmdletBinding(PositionalBinding = $false)]
param([int]$Wait = 0, [int]$Timeout = 20, [Parameter(ValueFromRemainingArguments)][string[]]$Command)
$ErrorActionPreference = 'Stop'

$until = (Get-Date).AddSeconds($Wait)
do {
    $dev = Get-CimInstance Win32_PnPEntity -Filter "DeviceID LIKE 'USB\\VID_0525&PID_A4A7%' AND Name LIKE '%(COM%'" |
        Select-Object -First 1
    if (-not $dev) { Start-Sleep -Milliseconds 700 }
} while (-not $dev -and (Get-Date) -lt $until)
if (-not $dev) { Write-Output 'no mini shell on USB'; exit 2 }
$name = [regex]::Match($dev.Name, 'COM\d+').Value

$port = New-Object IO.Ports.SerialPort $name, 115200
$port.DtrEnable = $true
$port.ReadTimeout = 500
$port.NewLine = "`n"
$port.Open()
try {
    Start-Sleep -Milliseconds 300
    $null = $port.ReadExisting()
    foreach ($c in $Command) {
        # The marker is split in the command so that its echo does not match.
        $id = Get-Random
        $port.WriteLine("$c; echo END''$id")
        $text = ''
        $end = (Get-Date).AddSeconds($Timeout)
        while ($text -notmatch "END$id" -and (Get-Date) -lt $end) {
            Start-Sleep -Milliseconds 50
            $text += $port.ReadExisting()
        }
        $lines = ($text -replace "`r", '') -split "`n" | Where-Object { $_ -notmatch "END('')?$id" }
        Write-Output ($lines -join "`n")
        if ($text -notmatch "END$id") { Write-Output "(timeout after $Timeout s)"; exit 3 }
    }
} finally { $port.Close() }
