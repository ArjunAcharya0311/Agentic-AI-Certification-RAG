$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Activate = Join-Path $Root ".venv\Scripts\Activate.ps1"
$AppDir = Join-Path $Root "dw_copilot"

if (-not (Test-Path $Activate)) {
    throw "Virtual environment not found at $Activate"
}

if (-not (Test-Path (Join-Path $AppDir "app.py"))) {
    throw "Streamlit app not found at $AppDir\app.py"
}

. $Activate
Set-Location $AppDir

python -m streamlit run app.py --server.port 8501 --server.headless true
