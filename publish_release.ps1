# Publish a GitHub release + upload an asset.
#
# Credentials come from the Windows Credential Manager via `git credential fill`.
# The token is never printed and never left on disk: it is read from a temporary
# file that is wiped immediately afterwards.
#
# Usage (from the repo root):
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\publish_release.ps1
#
# Requires: a token in Windows Credential Manager for https://github.com
#           (git credential-manager github login --browser)

$ErrorActionPreference = 'Continue'

$repo = 'liming84525/vivo-office-kit-pinch-zoom'
$tag = 'v1.1.0'
$releaseName = 'v1.1.0 - fix: device discovery no longer breaks overnight'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root 'dist\PinchZoom.exe'
$notes = Join-Path $root 'docs\release-notes-v1.1.0.md'

$tmpDir = Join-Path $root '.release_tmp'
if (-not (Test-Path $tmpDir)) { New-Item -ItemType Directory -Path $tmpDir | Out-Null }
$inFile = Join-Path $tmpDir 'cred_in.txt'
$outFile = Join-Path $tmpDir 'cred_out.txt'
$errFile = Join-Path $tmpDir 'cred_err.txt'

function Get-GitHubToken {
    # git credential fill on Windows only reads the request from a real file
    # handle, and it requires CRLF line endings.
    [System.IO.File]::WriteAllText($inFile, "protocol=https`r`nhost=github.com`r`n`r`n",
        (New-Object System.Text.ASCIIEncoding))
    $proc = Start-Process -FilePath 'git' -ArgumentList 'credential', 'fill' `
        -RedirectStandardInput $inFile -RedirectStandardOutput $outFile `
        -RedirectStandardError $errFile -NoNewWindow -Wait -PassThru
    if ($proc.ExitCode -ne 0) { return $null }
    $raw = [System.IO.File]::ReadAllText($outFile)
    foreach ($line in ($raw -split "`r?`n")) {
        if ($line -like 'password=*') { return $line.Substring(9).Trim() }
    }
    return $null
}

try {
    $token = Get-GitHubToken
    if (-not $token) {
        Write-Output 'ERROR: no token in the Windows Credential Manager for https://github.com'
        exit 1
    }
    Write-Output "token acquired (length $($token.Length)), not printed"

    $headers = @{ Authorization = "Bearer $token"; 'User-Agent' = 'PinchZoom-release' }

    $bodyText = [System.IO.File]::ReadAllText($notes, [System.Text.Encoding]::UTF8)
    $payload = @{
        tag_name   = $tag
        name       = $releaseName
        body       = $bodyText
        draft      = $false
        prerelease = $false
    } | ConvertTo-Json -Depth 5
    $payloadFile = Join-Path $tmpDir 'payload.json'
    [System.IO.File]::WriteAllText($payloadFile, $payload, (New-Object System.Text.UTF8Encoding($false)))

    try {
        $rel = $null
        try {
            $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases/tags/$tag" -Headers $headers
        } catch {
            $rel = $null
        }

        if ($rel) {
            Write-Output "release $tag 已存在 (id=$($rel.id))，复用并替换资产"
            foreach ($old in $rel.assets) {
                Write-Output "  删除旧资产: $($old.name)"
                Invoke-RestMethod -Method Delete `
                    -Uri "https://api.github.com/repos/$repo/releases/assets/$($old.id)" -Headers $headers
            }
            $upd = @{
                tag_name   = $tag
                name       = $releaseName
                body       = $bodyText
                draft      = $false
                prerelease = $false
            } | ConvertTo-Json -Depth 5
            $updFile = Join-Path $tmpDir 'update.json'
            [System.IO.File]::WriteAllText($updFile, $upd, (New-Object System.Text.UTF8Encoding($false)))
            $rel = Invoke-RestMethod -Method Patch -Uri "https://api.github.com/repos/$repo/releases/$($rel.id)" `
                -Headers $headers -InFile $updFile -ContentType 'application/json; charset=utf-8'
            Write-Output "  发布说明已更新"
        } else {
            try {
                $rel = Invoke-RestMethod -Method Post -Uri "https://api.github.com/repos/$repo/releases" `
                    -Headers $headers -InFile $payloadFile -ContentType 'application/json; charset=utf-8'
                Write-Output "release created: id=$($rel.id)  $($rel.html_url)"
            } catch {
                Write-Output "ERROR creating release: $($_.Exception.Message)"
                if ($_.ErrorDetails) { Write-Output $_.ErrorDetails.Message }
                exit 1
            }
        }

        $uploadUrl = "https://uploads.github.com/repos/$repo/releases/$($rel.id)/assets?name=PinchZoom.exe"
        try {
            $asset = Invoke-RestMethod -Method Post -Uri $uploadUrl -Headers $headers `
                -InFile $exe -ContentType 'application/octet-stream'
            Write-Output "asset uploaded: $($asset.name)  $($asset.size) bytes"
            Write-Output "download: $($asset.browser_download_url)"
        } catch {
            Write-Output "ERROR uploading asset: $($_.Exception.Message)"
            if ($_.ErrorDetails) { Write-Output $_.ErrorDetails.Message }
            exit 1
        }
    } finally {
    # 立刻抹掉临时文件里的 token（用覆盖写，不留残骸）
    foreach ($f in @($outFile, $errFile, $inFile, (Join-Path $tmpDir 'payload.json'))) {
        try { [System.IO.File]::WriteAllText($f, '') } catch { }
    }
    $token = $null
}
