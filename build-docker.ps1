param([string]$Tag = 'api-demo:local')
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $python = '.\.venv\Scripts\python.exe'
    if (Test-Path $python) {
        & $python -m pytest -q -p no:cacheprovider test_main.py test_auth.py
        if ($LASTEXITCODE) { throw 'Tests failed. Build stopped.' }
    }
    $docker = Get-Command docker.exe -ErrorAction SilentlyContinue
    if (!$docker) { throw 'Docker CLI missing. Install Docker Desktop and reopen PowerShell.' }
    & $docker.Source info --format '{{.OSType}}'
    if ($LASTEXITCODE) { throw 'Docker engine unavailable. Start Docker Desktop.' }
    $offline = 0
    if (Test-Path $python) {
        & $python -m pip download --only-binary=:all: --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --python-version 3.12 -d .wheels -r requirements.txt pytest==9.2.0 httpx==0.29.0 --disable-pip-version-check
        if ($LASTEXITCODE) { throw 'Linux dependency download failed.' }
        $offline = 1
    }
    & $docker.Source build --build-arg "OFFLINE=$offline" --tag $Tag .
    if ($LASTEXITCODE) { throw 'Docker build failed.' }
    & $docker.Source image inspect --format '{{.Id}}' $Tag
    if ($LASTEXITCODE) { throw 'Image verification failed.' }
} finally {
    Pop-Location
}
