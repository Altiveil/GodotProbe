param(
    [string]$OutputDirectory = (Join-Path $PSScriptRoot '..\dist'),
    [string]$PythonArchive
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'release-manifest.json') -Raw | ConvertFrom-Json
$applicationVersion = (Get-Content -LiteralPath (Join-Path $project 'desktop/version.txt') -Raw).Trim()
if ($env:GITHUB_REF_TYPE -eq 'tag' -and $env:GITHUB_REF_NAME -ne "v$applicationVersion") {
    throw "Release tag $env:GITHUB_REF_NAME does not match v$applicationVersion"
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$work = Join-Path $OutputDirectory ('.godotprobe-build-' + [Guid]::NewGuid().ToString('N'))
$bundle = Join-Path $work 'runtime'
$buildTree = Join-Path $work 'desktop'
$verifyDir = Join-Path $work 'verify'
$pythonDir = Join-Path $bundle 'python'
New-Item -ItemType Directory -Path $pythonDir -Force | Out-Null

$version = $manifest.python_version
$file = "python-$version-embed-amd64.zip"
if (!$PythonArchive) {
    $PythonArchive = Join-Path $work $file
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$version/$file" -OutFile $PythonArchive -TimeoutSec 90
}
if ((Get-FileHash -LiteralPath $PythonArchive -Algorithm SHA256).Hash -ne $manifest.python_sha256) {
    throw "Python $version embedded archive SHA-256 mismatch"
}
$official = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $PythonArchive).Path)
try {
    foreach ($name in $manifest.python_files) {
        $entry = $official.GetEntry($name)
        if (!$entry) { throw "Official Python archive is missing $name" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $pythonDir $name))
    }
}
finally { $official.Dispose() }
@($manifest.python_stdlib, '.', '..') | Set-Content -LiteralPath (Join-Path $pythonDir $manifest.python_path_file) -Encoding ascii

# Explicit allowlist keeps games, sessions, user settings, and test data out of the archive.
foreach ($fileName in $manifest.runtime_sources) {
    Copy-Item -LiteralPath (Join-Path $project $fileName) -Destination $bundle
}
New-Item -ItemType Directory -Path (Join-Path $bundle 'licenses'), $buildTree, $verifyDir | Out-Null
$desktop = Join-Path $project 'desktop'
foreach ($name in $manifest.go_sources) {
    $target = Join-Path $buildTree $name
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $desktop $name) -Destination $target
}
$frontend = Join-Path $buildTree 'frontend'
New-Item -ItemType Directory -Path $frontend | Out-Null
foreach ($name in $manifest.frontend_sources) {
    Copy-Item -LiteralPath (Join-Path $desktop "frontend/$name") -Destination $frontend
}
Copy-Item -LiteralPath (Join-Path $project 'LICENSE') -Destination $bundle

$oldGoOS = $env:GOOS
$oldGoArch = $env:GOARCH
$oldCgo = $env:CGO_ENABLED
Push-Location -LiteralPath $buildTree
try {
    $env:GOOS = 'windows'
    $env:GOARCH = 'amd64'
    $env:CGO_ENABLED = '0'
    go run ./tools/resources
    if ($LASTEXITCODE -ne 0) { throw 'GodotProbe Windows version resource could not be created' }
    $goRoot = go env GOROOT
    if ($LASTEXITCODE -ne 0) { throw 'Go runtime directory could not be resolved' }
    $licenses = Join-Path $bundle 'licenses'
    Copy-Item -LiteralPath (Join-Path $goRoot 'LICENSE') -Destination (Join-Path $licenses 'Go.txt')
    $goPatents = Join-Path $goRoot 'PATENTS'
    if (Test-Path -LiteralPath $goPatents -PathType Leaf) {
        Copy-Item -LiteralPath $goPatents -Destination (Join-Path $licenses 'Go-PATENTS.txt')
    }
    $modules = go list -tags production -deps -f '{{if .Module}}{{.Module.Path}}|{{.Module.Version}}|{{.Module.Dir}}{{end}}' .
    if ($LASTEXITCODE -ne 0) { throw 'Go dependency list failed' }
    $notice = @(
        "Python $version notices are bundled in python/LICENSE.txt.",
        'The SQLite library distributed with Python is in the public domain. https://sqlite.org/copyright.html',
        'Go and the linked Go module notices follow.'
    )
    foreach ($module in ($modules | Where-Object { $_ } | Sort-Object -Unique)) {
        $name, $revision, $location = $module.Split('|', 3)
        if (!$revision -or !$location) { continue }
        $label = "$name@$revision" -replace '[^A-Za-z0-9._@-]', '_'
        $files = @(Get-ChildItem -LiteralPath $location -File | Where-Object { $_.Name -match '^(LICEN[CS]E|COPYING|NOTICE|PATENTS)' })
        if (!($files.Name -match '^(LICEN[CS]E|COPYING)')) {
            throw "License file is missing for linked module $name@$revision"
        }
        $notice += "$name $revision"
        foreach ($license in $files) {
            $target = "$label-$($license.Name)"
            Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $licenses $target)
        }
    }
    $notice | Set-Content -LiteralPath (Join-Path $bundle 'THIRD_PARTY_NOTICES.txt') -Encoding utf8

    $archive = Join-Path $buildTree 'standalone-runtime.zip'
    [string[]]$archiveNames = Get-ChildItem -LiteralPath $bundle -Recurse -File | ForEach-Object {
        [IO.Path]::GetRelativePath($bundle, $_.FullName).Replace('\', '/')
    }
    [Array]::Sort($archiveNames, [StringComparer]::Ordinal)
    $zip = [IO.Compression.ZipFile]::Open($archive, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($name in $archiveNames) {
            $entry = $zip.CreateEntry($name, [IO.Compression.CompressionLevel]::Optimal)
            $entry.LastWriteTime = [DateTimeOffset]::new(1980, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
            $asset = [IO.File]::OpenRead((Join-Path $bundle $name))
            try {
                $payload = $entry.Open()
                try { $asset.CopyTo($payload) }
                finally { $payload.Dispose() }
            }
            finally { $asset.Dispose() }
        }
    }
    finally { $zip.Dispose() }
    $exe = Join-Path $verifyDir 'GodotProbe.exe'
    go build -trimpath -buildvcs=false -tags 'production,standalone' -ldflags '-H windowsgui' -o $exe .
    if ($LASTEXITCODE -ne 0) { throw 'GodotProbe Windows x64 standalone build failed' }
    $fileInfo = [Diagnostics.FileVersionInfo]::GetVersionInfo($exe)
    if ($fileInfo.ProductVersion -ne $applicationVersion -or $fileInfo.FileVersion -ne $applicationVersion) {
        throw "Windows executable version does not match $applicationVersion"
    }
}
finally {
    Pop-Location
    $env:GOOS = $oldGoOS
    $env:GOARCH = $oldGoArch
    $env:CGO_ENABLED = $oldCgo
}

# Exercise the single executable in isolation without Python or source files on PATH.
$tempRoot = [IO.Path]::TrimEndingDirectorySeparator((Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path)
$profile = Join-Path $tempRoot ('GodotProbe-selftest-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $profile | Out-Null
$launcher = [Diagnostics.ProcessStartInfo]::new($exe)
$launcher.WorkingDirectory = $verifyDir
$launcher.ArgumentList.Add('--verify-bundle')
$launcher.UseShellExecute = $false
$launcher.CreateNoWindow = $true
$launcher.RedirectStandardOutput = $true
$launcher.RedirectStandardError = $true
$launcher.Environment['LOCALAPPDATA'] = $profile
$launcher.Environment['PATH'] = (Join-Path $env:SystemRoot 'System32') + ';' + $env:SystemRoot
$launcher.Environment.Remove('PYTHONPATH') | Out-Null
$launcher.Environment.Remove('PYTHONHOME') | Out-Null
$process = $null
try {
    $process = [Diagnostics.Process]::Start($launcher)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if (!$process.WaitForExit(30000)) {
        $process.Kill($true)
        $process.WaitForExit()
        throw 'Standalone executable smoke test timed out'
    }
    if ($process.ExitCode -ne 0 -or !$stdout.Result.Contains('Bundled worker verified')) {
        throw ('Standalone executable smoke test failed: ' + $stderr.Result)
    }
    Write-Output $stdout.Result.Trim()
}
finally {
    if ($process) { $process.Dispose() }
    $resolvedProfile = (Resolve-Path -LiteralPath $profile).Path
    if ((Split-Path -Parent $resolvedProfile) -ne $tempRoot -or (Split-Path -Leaf $resolvedProfile) -notlike 'GodotProbe-selftest-*') {
        throw 'Unexpected self-test directory'
    }
    Remove-Item -LiteralPath $resolvedProfile -Recurse -Force
}

[string[]]$licenseNames = Get-ChildItem -LiteralPath $licenses -File | ForEach-Object { "licenses/$($_.Name)" }
[Array]::Sort($licenseNames, [StringComparer]::OrdinalIgnoreCase)
$licenseReport = foreach ($name in @('LICENSE', 'THIRD_PARTY_NOTICES.txt', 'python/LICENSE.txt') + $licenseNames) {
    "===== $name ====="
    (Get-Content -LiteralPath (Join-Path $bundle $name) -Raw).TrimEnd()
    ''
}
$destination = Join-Path $OutputDirectory 'GodotProbe.exe'
Move-Item -LiteralPath $exe -Destination $destination -Force
$digest = Get-FileHash -LiteralPath $destination -Algorithm SHA256
$licenseReport | Set-Content -LiteralPath (Join-Path $OutputDirectory 'LICENSES.txt') -Encoding utf8
"$($digest.Hash.ToLowerInvariant())  GodotProbe.exe" | Set-Content -LiteralPath (Join-Path $OutputDirectory 'SHA256SUMS.txt') -Encoding ascii
$digest

# Remove only the randomly named build directory rooted in this output directory.
$resolvedWork = (Resolve-Path -LiteralPath $work).Path
$resolvedOutput = (Resolve-Path -LiteralPath $OutputDirectory).Path
if ((Split-Path -Parent $resolvedWork) -ne $resolvedOutput -or (Split-Path -Leaf $resolvedWork) -notlike '.godotprobe-build-*') {
    throw 'Unexpected build directory'
}
Remove-Item -LiteralPath $resolvedWork -Recurse -Force
