param(
    [string]$Message = 'Update tested api-demo build',
    [switch]$Push
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
function Invoke-ProjectGit {
    & git @args
    if ($LASTEXITCODE) { throw "Git failed: $($args[0])" }
}
try {
    if (!(Test-Path .git)) { throw 'Initialize Git in api-demo first.' }
    $branch = Invoke-ProjectGit symbolic-ref --short HEAD
    if ($Push) {
        $remote = Invoke-ProjectGit remote get-url --push origin
        if ($remote -notmatch '^(https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+$') {
            throw 'Expected a GitHub origin.'
        }
    }
    if (Invoke-ProjectGit diff --cached --name-only) {
        throw 'Existing staged changes found. Commit or unstage them first.'
    }
    $files = @('.gitignore', '.dockerignore', 'Dockerfile', 'requirements.txt',
               'main.py', 'test_main.py', 'deploy.ps1', 'build-docker.ps1', 'publish.ps1')
    $before = Invoke-ProjectGit hash-object -- @files
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-docker.ps1
    if ($LASTEXITCODE) { throw 'Build failed. No commit or push.' }
    $after = Invoke-ProjectGit hash-object -- @files
    if (($before -join ',') -ne ($after -join ',')) { throw 'Files changed during build. Retry.' }
    Invoke-ProjectGit add -- @files
    if (Invoke-ProjectGit diff --cached --name-only -- @files) {
        Invoke-ProjectGit commit -m $Message -- @files
    } else {
        Write-Host 'No changes to commit.'
    }
    if ($Push) { Invoke-ProjectGit push -u origin "HEAD:refs/heads/$branch" }
} finally {
    Pop-Location
}
