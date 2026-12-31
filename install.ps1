# Installs Gungye Wiki on Windows for the current user. Never requires Administrator.
#
#   irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
#   $env:GUNGYE_WIKI_VERSION = "X.Y.Z"; irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
#
# Downloads a published release, verifies the SHA-256 of the archive against SHA256SUMS
# from the same release, and stops on any mismatch. Installs to:
#   %USERPROFILE%\.local\share\gungye-wiki\program\versions\<ver>  (or $env:GUNGYE_WIKI_HOME\program)
# and registers the `gye` command via scripts\gye.cmd setup.

param(
    [string]$Version = $env:GUNGYE_WIKI_VERSION,
    [switch]$Latest,
    [switch]$UnpackOnly
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
try {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8NoBom
    $OutputEncoding = $utf8NoBom
} catch {
}

$Releases = "https://github.com/ko-itbuddy/gungye-wiki/releases"

function Stop-Install([string]$Message) {
    if ($PSCommandPath) {
        [Console]::Error.WriteLine("Gungye Wiki: $Message")
        exit 1
    }
    throw "Gungye Wiki: $Message"
}

function Invoke-Native([scriptblock]$Action) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $Action
        return [pscustomobject]@{ Output = $output; ExitCode = $LASTEXITCODE }
    } finally {
        $ErrorActionPreference = $previous
    }
}

function Test-VersionString([string]$Value) {
    return $Value -match '^\d+\.\d+\.\d+$'
}

function Test-ShimMark([string]$Path, [string]$Mark) {
    try {
        $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
        if ($item.PSIsContainer -or ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
            return $false
        }
        $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        try {
            # Cover the first 300 UTF-8 code points that setup checks.
            $buffer = New-Object byte[] 4096
            $bytesRead = 0
            while ($bytesRead -lt $buffer.Length) {
                $read = $stream.Read($buffer, $bytesRead, $buffer.Length - $bytesRead)
                if ($read -eq 0) { break }
                $bytesRead += $read
            }
            $head = [System.Text.Encoding]::UTF8.GetString($buffer, 0, $bytesRead)
            return $head.Contains($Mark)
        } finally {
            $stream.Dispose()
        }
    } catch {
        return $false
    }
}

function Get-LatestVersion {
    $req = [System.Net.HttpWebRequest]::Create("$Releases/latest")
    $req.AllowAutoRedirect = $true
    $req.Timeout = 20000
    $req.Method = "HEAD"
    try {
        $resp = $req.GetResponse()
        $finalUrl = $resp.ResponseUri.AbsoluteUri
        $resp.Close()
    } catch {
        Stop-Install "the latest release could not be looked up. Nothing was changed."
    }
    $idx = $finalUrl.LastIndexOf("/tag/v")
    if ($idx -lt 0) {
        Stop-Install "no published release was found at $Releases. Nothing was changed."
    }
    $found = $finalUrl.Substring($idx + 6)
    if (-not (Test-VersionString $found)) {
        Stop-Install "no published release was found at $Releases. Nothing was changed."
    }
    return $found
}

function Expand-GungyeRelease([string]$ver, [string]$work, [string]$versionsDir, [string]$target) {
    $name = "gungye-wiki-$ver"
    $archive = Join-Path $work "$name.tar.gz"
    $sums = Join-Path $work "SHA256SUMS"
    Invoke-WebRequest -Uri "$Releases/download/v$ver/$name.tar.gz" -OutFile $archive -UseBasicParsing
    Invoke-WebRequest -Uri "$Releases/download/v$ver/SHA256SUMS" -OutFile $sums -UseBasicParsing

    $expected = $null
    foreach ($line in Get-Content -LiteralPath $sums) {
        $parts = $line.Trim() -split '\s+', 2
        if ($parts.Count -eq 2 -and ($parts[1] -eq "$name.tar.gz" -or $parts[1] -eq "*$name.tar.gz")) {
            $expected = $parts[0].ToLowerInvariant()
            break
        }
    }
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant()
    if (-not $expected -or $actual.Length -ne 64 -or $actual -ne $expected) {
        Stop-Install "the SHA-256 of $name.tar.gz does not match SHA256SUMS. Nothing was installed.`n  expected: $expected`n  received: $actual"
    }

    $entriesRun = Invoke-Native { & tar.exe -tzf $archive }
    if ($entriesRun.ExitCode -ne 0) {
        Stop-Install "the archive cannot be read. Nothing was installed."
    }
    foreach ($entry in @($entriesRun.Output)) {
        $entry = ([string]$entry).TrimEnd("`r")
        if (-not $entry.StartsWith("$name/") -or $entry -match '(^|[\\/])\.\.([\\/]|$)') {
            Stop-Install "the archive holds an unsafe path ($entry). Nothing was installed."
        }
    }
    $listingRun = Invoke-Native { & tar.exe -tvzf $archive }
    if ($listingRun.ExitCode -ne 0) {
        Stop-Install "the archive entries cannot be inspected. Nothing was installed."
    }
    foreach ($row in @($listingRun.Output)) {
        $row = ([string]$row).TrimEnd("`r")
        if ($row -and $row[0] -notin @('-', 'd')) {
            Stop-Install "the archive holds an unsupported entry ($row). Nothing was installed."
        }
    }

    $extractRun = Invoke-Native { & tar.exe -xzf $archive -C $work }
    if ($extractRun.ExitCode -ne 0) {
        Stop-Install "the archive could not be unpacked. Nothing was installed."
    }

    $extracted = Join-Path $work $name
    $selfPy = Join-Path $extracted "scripts\self.py"
    if (-not (Test-Path -LiteralPath $selfPy)) {
        Stop-Install "version $ver cannot be installed this way."
    }

    $shipped = @(Get-ChildItem -LiteralPath $extracted -Recurse -File | ForEach-Object {
        $_.FullName.Substring($extracted.Length + 1).Replace("\", "/")
    } | Sort-Object)
    $shippedPath = Join-Path $extracted ".shipped"
    [System.IO.File]::WriteAllText($shippedPath, (($shipped -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

    $gyeCmd = Join-Path $extracted "scripts\gye.cmd"
    $versionRun = Invoke-Native { & $gyeCmd --version 2>&1 }
    $says = ($versionRun.Output | Out-String).Trim()
    if ($versionRun.ExitCode -ne 0 -or -not ($says -like "Gungye Wiki $ver *")) {
        Stop-Install "version $ver does not start properly ($says). Nothing was installed."
    }

    New-Item -ItemType Directory -Force -Path $versionsDir | Out-Null
    Move-Item -LiteralPath $extracted -Destination $target
    Write-Output "Gungye Wiki ${ver}: the SHA-256 matches SHA256SUMS. Unpacked to $target"
}

function Switch-GungyeCommand([string]$ver, [string]$work, [string]$target, [bool]$newInstall) {
    $command = Join-Path $env:USERPROFILE ".local\bin\gye.cmd"
    $legacy = Join-Path $env:USERPROFILE ".local\bin\anc.cmd"
    $before = Join-Path $work "gye.before"
    $legacyBefore = Join-Path $work "anc.before"
    $hadCommand = ($null -ne (Get-Item -LiteralPath $command -Force -ErrorAction SilentlyContinue))
    $beforeAttrs = $null
    $beforeTicks = $null
    if (Test-ShimMark $command "gungye-wiki shim, written by scripts/gye.py setup") {
        $beforeItem = Get-Item -LiteralPath $command -Force
        $beforeAttrs = $beforeItem.Attributes
        $beforeTicks = $beforeItem.LastWriteTimeUtc.Ticks
        Copy-Item -LiteralPath $command -Destination $before -Force
    }
    if (Test-ShimMark $legacy "anchorwiki shim, written by scripts/anc.py setup") {
        Copy-Item -LiteralPath $legacy -Destination $legacyBefore -Force
    }

    $targetCmd = Join-Path $target "scripts\gye.cmd"
    $setupRun = Invoke-Native { & $targetCmd setup }
    if ($setupRun.Output) {
        @($setupRun.Output) | ForEach-Object { Write-Output $_ }
    }
    $failure = $null
    if ($setupRun.ExitCode -ne 0) {
        $failure = "the command gye could not be set up for version $ver."
    } else {
        # --version needs no environment. --help does: it prepares it, and says here why that cannot be done.
        $versionRun = Invoke-Native { & $command --version }
        $says = $versionRun.Output | Out-String
        if ($versionRun.ExitCode -ne 0 -or -not $says.StartsWith("Gungye Wiki $ver ") -or (Invoke-Native { & $command --help }).ExitCode -ne 0) {
            $failure = "the command gye could not be set to $ver; it is as it was before."
        }
    }
    if ($failure) {
        if (Test-Path -LiteralPath $before) {
            try {
                $commandItem = Get-Item -LiteralPath $command -Force -ErrorAction Stop
                $restore = $commandItem.PSIsContainer -or
                    ($commandItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -or
                    $commandItem.Attributes -ne $beforeAttrs -or
                    $commandItem.LastWriteTimeUtc.Ticks -ne $beforeTicks
                if (-not $restore) {
                    $beforeHash = (Get-FileHash -LiteralPath $before -Algorithm SHA256 -ErrorAction Stop).Hash
                    $commandHash = (Get-FileHash -LiteralPath $command -Algorithm SHA256 -ErrorAction Stop).Hash
                    $restore = $beforeHash -ne $commandHash
                }
            } catch {
                $restore = $true
            }
            if ($restore) {
                Remove-Item -LiteralPath $command -Force -ErrorAction SilentlyContinue
                Copy-Item -LiteralPath $before -Destination $command -Force
                if ($null -ne $beforeAttrs) { (Get-Item -LiteralPath $command -Force).Attributes = $beforeAttrs }
            }
        } elseif (-not $hadCommand) {
            Remove-Item -LiteralPath $command -Force -ErrorAction SilentlyContinue
        }
        if ((Test-Path -LiteralPath $legacyBefore) -and -not (Test-Path -LiteralPath $legacy)) {
            Copy-Item -LiteralPath $legacyBefore -Destination $legacy -Force
        }
        if ($newInstall) {
            Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
        }
        Stop-Install $failure
    }
    if (-not $env:GUNGYE_WIKI_SKIP_PLUGINS) { $null = Invoke-Native { & $command self plugins --yes } }
    Write-Output "Gungye Wiki $ver is installed.`n  the program: $target`n  updates:     gye self update`n  plugins:     gye self plugins`n  uninstall:   gye self uninstall"
}

function Install-GungyeWiki {
    if ($Latest) {
        Write-Output (Get-LatestVersion)
        return
    }
    if ($Version -and -not (Test-VersionString $Version)) {
        Stop-Install "'$Version' is not a version such as 1.2.3. Nothing was changed."
    }

    $missing = @()
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        $missing += "  git      https://git-scm.com/downloads"
    }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        $missing += "  uv       https://docs.astral.sh/uv/getting-started/installation/"
    }
    if (-not (Get-Command tar.exe -ErrorAction SilentlyContinue)) {
        $missing += "  tar.exe  built into Windows 10+"
    }
    if ($missing.Count -gt 0) {
        Stop-Install ("it needs these programs. Install them, then run again:`n" + ($missing -join "`n"))
    }

    $baseHome = if ($env:GUNGYE_WIKI_HOME) { $env:GUNGYE_WIKI_HOME } else { Join-Path $env:USERPROFILE ".local\share\gungye-wiki" }
    if (-not [System.IO.Path]::IsPathRooted($baseHome)) {
        Stop-Install "GUNGYE_WIKI_HOME must be a full path."
    }
    $progHome = Join-Path $baseHome "program"
    $ver = if ($Version) { $Version } else { Get-LatestVersion }
    $versionsDir = Join-Path $progHome "versions"
    $target = Join-Path $versionsDir $ver
    $work = Join-Path $progHome ("new." + [System.Guid]::NewGuid().ToString("N"))

    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        $newInstall = -not (Test-Path -LiteralPath $target)
        if ($newInstall) {
            Expand-GungyeRelease $ver $work $versionsDir $target
        }

        if (-not $UnpackOnly) {
            Switch-GungyeCommand $ver $work $target $newInstall
        }
    } finally {
        if (Test-Path -LiteralPath $work) {
            Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

Install-GungyeWiki
