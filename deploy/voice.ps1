[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string] $Revision,

    [switch] $Apply,
    [switch] $Bootstrap
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

if ($Bootstrap -and -not $Apply) {
    throw '-Bootstrap requires -Apply.'
}

$mode = if ($Bootstrap) { 'bootstrap' } elseif ($Apply) { 'apply' } else { 'check' }
$revision = $Revision.ToLowerInvariant()
$repository = Split-Path -Parent $PSScriptRoot
$remote = 'rger@172.19.2.4'

$git = (Get-Command git.exe -ErrorAction Stop).Source
$ssh = (Get-Command ssh.exe -ErrorAction Stop).Source
$scp = (Get-Command scp.exe -ErrorAction Stop).Source

$resolved = & $git -C $repository rev-parse --verify "$revision^{commit}"
if ($LASTEXITCODE -ne 0 -or $resolved.Trim() -cne $revision) {
    throw 'Revision must be the full object ID of a commit in this checkout.'
}

$localTemp = Join-Path ([System.IO.Path]::GetTempPath()) ("rainer-voice-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $localTemp
$archive = Join-Path $localTemp 'voice.tar'
$remoteTemp = $null
$sshOptions = @(
    '-o', 'StrictHostKeyChecking=yes',
    '-o', 'UpdateHostKeys=no',
    '-o', 'BatchMode=yes'
)

try {
    & $git -C $repository archive --format=tar --output=$archive $revision `
        'deploy/voice_pilot.py' 'deploy/voice-service' 'tasks/voice.pem'
    if ($LASTEXITCODE -ne 0) {
        throw "git archive failed with exit code $LASTEXITCODE."
    }

    $createOutput = & $ssh @sshOptions $remote 'set -eu; tmp=$(mktemp -d /tmp/rainer-voice.XXXXXXXX); printf "%s\n" "$tmp"'
    $createExit = $LASTEXITCODE
    if ($createExit -ne 0) {
        throw "Remote temporary directory creation failed with exit code $createExit."
    }
    $remoteTemp = ($createOutput | Out-String).Trim()
    if ($remoteTemp -notmatch '^/tmp/rainer-voice\.[A-Za-z0-9]{8}$') {
        throw 'Remote returned an unexpected temporary directory path.'
    }

    & $scp @sshOptions -- $archive "${remote}:$remoteTemp/payload.tar"
    $scpExit = $LASTEXITCODE
    if ($scpExit -ne 0) {
        throw "Secure archive transfer failed with exit code $scpExit."
    }

    $remoteCommand = @'
set -eu
tmp='__REMOTE_TEMP__'
trap 'rm -rf -- "$tmp"' EXIT
tar -xf "$tmp/payload.tar" -C "$tmp"
cd "$tmp"
bash deploy/voice-service/deploy.sh '__REVISION__' '__MODE__'
'@
    $remoteCommand = $remoteCommand.Replace("`r", "").Replace('__REMOTE_TEMP__', $remoteTemp).Replace('__REVISION__', $revision).Replace('__MODE__', $mode)
    & $ssh @sshOptions $remote $remoteCommand
    $remoteExit = $LASTEXITCODE
    if ($remoteExit -ne 0) {
        Write-Error "Remote voice deployment exited with code $remoteExit." -ErrorAction Continue
    }
    exit $remoteExit
}
finally {
    if ($remoteTemp -and $remoteTemp -match '^/tmp/rainer-voice\.[A-Za-z0-9]{8}$') {
        $cleanupCommand = "case '$remoteTemp' in /tmp/rainer-voice.????????) rm -rf -- '$remoteTemp' ;; *) exit 70 ;; esac"
        & $ssh @sshOptions $remote $cleanupCommand | Out-Null
    }
    Remove-Item -LiteralPath $localTemp -Recurse -Force -ErrorAction SilentlyContinue
}
