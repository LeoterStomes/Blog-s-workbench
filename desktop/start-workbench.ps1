$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$desktopRoot = Join-Path $projectRoot 'desktop'
$python = 'C:\Users\Administrator\AppData\Local\Programs\Python\Python313\python.exe'
$sitePackages = 'C:\Users\Administrator\Desktop\Ai zhushou\personal-blog\.venv\Lib\site-packages'
$npm = 'C:\Program Files\nodejs\npm.cmd'

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python runtime not found: $python"
}
if (-not (Test-Path -LiteralPath $sitePackages)) {
    throw "Python dependencies not found: $sitePackages"
}
if (-not (Test-Path -LiteralPath $npm)) {
    throw "npm not found: $npm"
}

$env:WORKBENCH_PYTHON = $python
$env:PYTHONPATH = $sitePackages
Set-Location -LiteralPath $desktopRoot

& $npm start
