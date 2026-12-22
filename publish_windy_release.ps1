# First run checklist:
# 1) Set github_repo in publish_config.json (format: owner/repo)
# 2) Login GitHub CLI once: gh auth login
# 3) Update app_version.json and release_notes.txt for each release

param(
    [string]$Repo = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

function Require-Command([string]$name) {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
        if ($name -ieq 'gh') {
            $candidates = @(
                "$env:ProgramFiles\GitHub CLI\gh.exe",
                "$env:LocalAppData\Programs\GitHub CLI\gh.exe"
            )
            foreach ($candidate in $candidates) {
                if (Test-Path $candidate) {
                    $ghDir = Split-Path -Parent $candidate
                    if (-not ($env:Path -split ';' | Where-Object { $_ -eq $ghDir })) {
                        $env:Path = "$ghDir;$env:Path"
                    }
                    break
                }
            }
        }

        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
            throw "Missing required command: $name"
        }
    }
}

function Get-Config {
    $configPath = Join-Path $PSScriptRoot 'publish_config.json'
    if (-not (Test-Path $configPath)) {
        throw "Missing publish_config.json"
    }
    return Get-Content $configPath -Raw | ConvertFrom-Json
}

function Get-AppVersion {
    $versionPath = Join-Path $PSScriptRoot 'app_version.json'
    if (-not (Test-Path $versionPath)) {
        throw "Missing app_version.json"
    }
    $obj = Get-Content $versionPath -Raw | ConvertFrom-Json
    $ver = [string]$obj.version
    if ([string]::IsNullOrWhiteSpace($ver)) {
        throw "Invalid version in app_version.json"
    }
    return $ver
}

function Build-Release {
    Write-Host "[BUILD] Running build_windy_release.bat..."
    & "$PSScriptRoot\build_windy_release.bat"
    if ($LASTEXITCODE -ne 0) {
        throw "Build script failed with exit code $LASTEXITCODE"
    }
}

function Find-LatestZip {
    $zip = Get-ChildItem -Path $PSScriptRoot -Filter 'Windy-VPT-Release-*.zip' |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if ($null -eq $zip) {
        $zip = Get-ChildItem -Path $PSScriptRoot -Filter 'Windy-VPT-Release.zip' |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
    }
    if ($null -eq $zip) {
        throw "No release zip found."
    }
    return $zip
}

function Ensure-GhAuth {
    try {
        gh auth status 1>$null 2>$null
    } catch {
        throw "GitHub CLI is not authenticated. Run: gh auth login"
    }
}

Require-Command 'gh'
$config = Get-Config

$targetRepo = $Repo
if ([string]::IsNullOrWhiteSpace($targetRepo)) {
    $targetRepo = [string]$config.github_repo
}
if ([string]::IsNullOrWhiteSpace($targetRepo) -or $targetRepo -eq 'owner/repo') {
    throw "Please set github_repo in publish_config.json (example: windyteam/windy-vpt-app)"
}

if (-not $SkipBuild) {
    Build-Release
}

$version = Get-AppVersion
$tag = "v$version"
$releaseName = "Windy - VPT App $version"
$zip = Find-LatestZip
# Keep the exact filename that build_windy_release.bat produced, but tag it
# with the version so multiple releases don't overwrite the same asset name.
$zipAssetName = "Windy-VPT-Release-$tag.zip"
if ($zip.Name -ne $zipAssetName) {
    Move-Item -Path $zip.FullName -Destination (Join-Path $PSScriptRoot $zipAssetName) -Force
    $zip = Get-Item (Join-Path $PSScriptRoot $zipAssetName)
}

$entryFolder = [string]$config.entry_folder
if ([string]::IsNullOrWhiteSpace($entryFolder)) { $entryFolder = 'Windy - VPT App' }
$entryExe = [string]$config.entry_exe
if ([string]::IsNullOrWhiteSpace($entryExe)) { $entryExe = 'Windy - VPT App.exe' }

$packageUrl = "https://github.com/$targetRepo/releases/download/$tag/$($zip.Name)"
$notesPath = Join-Path $PSScriptRoot 'release_notes.txt'
$notesText = if (Test-Path $notesPath) { [System.IO.File]::ReadAllText($notesPath) } else { "Windy - VPT App $version" }
$tempManifestPath = Join-Path $env:TEMP 'update_manifest.json'
$manifest = @{
    version = $version
    package_url = $packageUrl
    entry_folder = $entryFolder
    entry_exe = $entryExe
    notes = $notesText
}

# Write UTF-8 without BOM so the updater's JSON parser accepts it.
$manifestJson = $manifest | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText($tempManifestPath, $manifestJson, (New-Object System.Text.UTF8Encoding($false)))

Ensure-GhAuth

Write-Host "[PUBLISH] Repo: $targetRepo"
Write-Host "[PUBLISH] Tag : $tag"
Write-Host "[PUBLISH] Zip : $($zip.FullName)"

$releaseExists = $false
try {
    gh release view $tag --repo $targetRepo 1>$null 2>$null
    if ($LASTEXITCODE -eq 0) { $releaseExists = $true }
} catch {
    $releaseExists = $false
}

$notesPath = Join-Path $PSScriptRoot 'release_notes.txt'
if (-not (Test-Path $notesPath)) {
    "Windy - VPT App $version" | Set-Content -Path $notesPath -Encoding UTF8
}

if ($releaseExists) {
    Write-Host "[PUBLISH] Release exists, uploading assets with --clobber..."
    gh release upload $tag "$($zip.FullName)" "$tempManifestPath#update_manifest.json" --clobber --repo $targetRepo
    if ($LASTEXITCODE -ne 0) {
        throw "gh release upload failed"
    }
} else {
    Write-Host "[PUBLISH] Creating new release..."
    gh release create $tag "$($zip.FullName)" "$tempManifestPath#update_manifest.json" --title "$releaseName" --notes-file "$notesPath" --repo $targetRepo
    if ($LASTEXITCODE -ne 0) {
        throw "gh release create failed"
    }
}

$manifestUrl = "https://github.com/$targetRepo/releases/latest/download/update_manifest.json"
$updateConfigPath = Join-Path $PSScriptRoot 'update_config.json'
@{ manifest_url = $manifestUrl } | ConvertTo-Json | Set-Content -Path $updateConfigPath -Encoding UTF8

Write-Host ""
Write-Host "Done."
Write-Host "Manifest URL: $manifestUrl"
Write-Host "Users can now click 'Cập Nhật App' in the app to update."
