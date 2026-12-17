# Explicit post-release check. Never install into a developer's Windows profile.
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows' -or
    $env:GITHUB_EVENT_NAME -ne 'workflow_dispatch' -or
    $env:GITHUB_REPOSITORY -ne 'DSHwithdsh/music-workbench-portable') {
    throw 'This test requires a disposable GitHub Windows runner and manual dispatch.'
}
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
$root = (New-Item -ItemType Directory -Path (Join-Path $env:RUNNER_TEMP ('mw040-' + [guid]::NewGuid().ToString('N')))).FullName
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{536C28F7-AC48-4543-A0DE-918B0E87D7CB}_is1'
if (Test-Path -LiteralPath $key) { throw 'Expected a clean runner' }
$release = Get-Content -Raw -LiteralPath "$repo\validation\releases\v0.4.0+windows.json" | ConvertFrom-Json
$report = Get-Content -Raw -LiteralPath "$repo\validation\windows\v0.4.0-release.json" | ConvertFrom-Json
if ($release.tag -ne 'v0.4.0+windows' -or $release.source -ne $report.source -or
    $release.verified_public_assets.Count -ne 6) { throw 'Unexpected release record' }

function Get-VerifiedTestFile([string]$url, [string]$path, [string]$hash) {
    curl.exe --retry 3 --proto '=https' --proto-redir '=https' -fsSL $url -o $path
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $path).Hash -ne $hash) {
        throw "Download verification failed for $(Split-Path -Leaf $path)"
    }
}

$baseUrl = 'https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bwindows'
foreach ($asset in $release.verified_public_assets) {
    $name = $asset.name
    if ($name -notmatch '^[A-Za-z0-9.-]+$' -or $asset.url -cne "$baseUrl/$name") { throw 'Unexpected release URL' }
    Get-VerifiedTestFile $asset.url "$root\$name" $asset.sha256
    if ((Get-Item -LiteralPath "$root\$name").Length -ne $asset.bytes) { throw 'Wrong asset length' }
}
$setup = 'MusicWorkbench-0.4.0-Setup-x64.exe'
$portable = 'MusicWorkbench-0.4.0-Portable-Windows-x64.zip'
$plugin = 'mw-ext-navidrome-1.0.0-windows-x64.zip'
foreach ($archive in $setup, $portable, $plugin) {
    $hash = (Get-FileHash -LiteralPath "$root\$archive").Hash
    if ((Get-Content -Raw -LiteralPath "$root\$archive.sha256").Trim() -notmatch
        ('^' + $hash + '\s+\*?' + [regex]::Escape($archive) + '$')) { throw 'Unexpected sidecar' }
}
Write-Output 'Verified all six public release assets and all three sidecars.'
$nd = 'navidrome_0.65.0_windows_amd64.zip'
Get-VerifiedTestFile "https://github.com/navidrome/navidrome/releases/download/v0.65.0/$nd" "$root\$nd" $report.server_probe.artifact_sha256.$nd
[IO.Compression.ZipFile]::ExtractToDirectory("$root\$nd", "$root\server")
[IO.Compression.ZipFile]::ExtractToDirectory("$root\$portable", "$root\portable")
$server = "$root\server\Navidrome.exe"
if ((Get-FileHash -LiteralPath $server).Hash -ne $report.server_probe.extracted_exe_sha256) { throw 'Unexpected server file' }
$app = "$root\portable\MusicWorkbench"
if (!(Test-Path -LiteralPath "$root\server\ffmpeg.exe")) {
    Copy-Item -LiteralPath "$app\tools\amdl\wsl1\deps-win\ffmpeg.exe" -Destination "$root\server\ffmpeg.exe"
}
$env:PYTHONPATH = "$repo\src"
$env:MUSIC_WORKBENCH_CRED_DIR = "$root\qa-credentials"
$installed = "$root\标准 安装"
$silent = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
$failures = [Collections.Generic.List[string]]::new()
$registered = $false
try {
    $process = Start-Process -FilePath "$root\$setup" -ArgumentList ($silent + @('/NOICONS',('/DIR="' + $installed + '"'))) -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode) { throw 'Setup failed' }
    $reg = Get-ItemProperty -LiteralPath $key
    if ($reg.InstallLocation.TrimEnd('\') -ne $installed -or $reg.DisplayVersion -ne '0.4.0' -or
        !(Test-Path -LiteralPath "$installed\unins000.exe")) { throw 'Setup registration mismatch' }
    $registered = $true
    Write-Output 'Verified standard Windows per-user registration under a fresh Unicode path.'
    $common = @('--server', $server, '--package', "$root\$plugin")
    foreach ($variant in 'portable','setup') {
        $product = if ($variant -eq 'portable') { $app } else { $installed }
        if (Test-Path -LiteralPath "$product\data\extensions\navidrome") { throw 'Component unexpectedly installed' }
        if ((Get-FileHash -LiteralPath "$product\source\extension_host.py").Hash -ne
            (Get-FileHash -LiteralPath "$repo\src\extension_host.py").Hash) { throw 'Host source mismatch' }
        Write-Output "Testing $variant"
        python "$PSScriptRoot\extension_share_probe.py" @common --app $product --output "$root\$variant-smb"
        if ($LASTEXITCODE) { $failures.Add("$variant SMB") }
        $smoke = "$root\$variant-ui.json"
        $process = Start-Process -FilePath "$product\MusicWorkbench.exe" -WorkingDirectory $product -WindowStyle Hidden -ArgumentList @('--gui-smoke',('"' + $smoke + '"')) -Wait -PassThru
        if ($process.ExitCode -or !(Test-Path -LiteralPath $smoke)) { throw "Frozen UI failed for $variant" }
        $ui = Get-Content -Raw -LiteralPath $smoke | ConvertFrom-Json
        if (!$ui.bundled -or $ui.pages -notcontains 'extensions' -or $ui.tk_callback_errors -or
            (Test-Path -LiteralPath "$product\data\extensions\navidrome")) { throw 'Empty center check failed' }
        Write-Output "$variant frozen extension page opened without installing the component."
    }
    python "$PSScriptRoot\extension_desktop.py" @common --app $app --live-release --output "$root\public-ui"
    if ($LASTEXITCODE) { $failures.Add('Online source GUI') }
} finally {
    if ($registered) {
        $process = Start-Process -FilePath "$installed\unins000.exe" -ArgumentList $silent -WindowStyle Hidden -Wait -PassThru
        if ($process.ExitCode -or (Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath "$installed\MusicWorkbench.exe")) {
            throw 'Uninstall did not remove the registered program'
        }
        Write-Output 'Passed standard uninstall and registration cleanup.'
    }
}
if ($failures.Count) { throw ("Failed checks: " + ($failures -join ', ')) }
Write-Output 'Passed published Windows 0.4.0 checks. No server service or SMB share was provisioned.'
