# Starts Gungye Wiki on Windows by one line that PowerShell, cmd.exe and Git Bash all take:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "C:/<folder of the program>/scripts/gye.ps1" <command>
# gye.cmd beside it does the rest. Without UTF-8 here Windows PowerShell would garble what is not ASCII on the way through.
$before = [Console]::OutputEncoding
try {
    try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch { }  # no console: nothing to set
    & "$PSScriptRoot\gye.cmd" @args
    exit $LASTEXITCODE
} finally {
    try { [Console]::OutputEncoding = $before } catch { }
}
