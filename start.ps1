$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $localPython) {
    & $localPython -m streamlit run app.py
} else {
    Write-Error 'Create a Python virtual environment and install requirements.txt first. See README.md.'
}
