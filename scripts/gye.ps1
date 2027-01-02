# Starts Gungye Wiki on Windows by one line that PowerShell, cmd.exe and Git Bash all take:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "C:/<folder of the program>/scripts/gye.ps1" <command>
# The user's arguments never go through cmd.exe, which would read `>`, `|`, `&` and `%` in them again.
# gye.cmd beside it only says which Python to take and which PATH is safe; Python is started from here.
$ErrorActionPreference = 'Stop'

# One argument, written as Windows programs read their command line.
function Quoted([string] $text) {
    $text = $text -replace '(\\*)"', '$1$1\"'
    $text = $text -replace '(\\+)$', '$1$1'
    return '"' + $text + '"'
}

# `powershell -File gye.ps1 ...`: the raw arguments, because PowerShell splits `-a:b` into two. Called inside a session: $args.
$raw = [Environment]::GetCommandLineArgs()
$passed = $args
$inside = $true
for ($at = 0; $at + 1 -lt $raw.Count; $at++) {
    if ($raw[$at] -match '^[-/]f(i(le?)?)?$' -and [IO.Path]::GetFullPath($raw[$at + 1]) -eq $PSCommandPath) {
        $passed = @($raw | Select-Object -Skip ($at + 2))
        $inside = $false
        break
    }
}

$utf8 = New-Object Text.UTF8Encoding $false
$before = [Console]::OutputEncoding
$ambient = $env:GUNGYE_WIKI_SAY_PYTHON
try {
    try { [Console]::OutputEncoding = $utf8 } catch { }  # no console: nothing to set
    $env:GUNGYE_WIKI_SAY_PYTHON = '1'
    $ErrorActionPreference = 'Continue'  # what gye.cmd says on stderr is not a fault of this script
    $found = @(& "$PSScriptRoot\gye.cmd")
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $found[0]
    $info.Arguments = (@('-I', '-X', 'utf8', "$PSScriptRoot\gye.py") + $passed | ForEach-Object { Quoted $_ }) -join ' '
    $info.UseShellExecute = $false
    $info.EnvironmentVariables['PATH'] = $found[1]
    $info.EnvironmentVariables['PYTHONUTF8'] = '1'
    $info.EnvironmentVariables['NoDefaultCurrentDirectoryInExePath'] = '1'
    $info.EnvironmentVariables.Remove('ERRORLEVEL')
    $info.EnvironmentVariables.Remove('GUNGYE_WIKI_SAY_PYTHON')
    if ($inside) {  # or `$x = & gye.ps1 ...` would take nothing
        $info.RedirectStandardOutput = $true
        $info.StandardOutputEncoding = $utf8
    }
    $child = [Diagnostics.Process]::Start($info)
    if ($inside) { while ($null -ne ($line = $child.StandardOutput.ReadLine())) { $line } }
    $child.WaitForExit()
    exit $child.ExitCode
} finally {
    $env:GUNGYE_WIKI_SAY_PYTHON = $ambient
    try { [Console]::OutputEncoding = $before } catch { }
}
