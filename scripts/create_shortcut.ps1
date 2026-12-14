# Creates a "Voice Assistant" shortcut on the Desktop that starts the assistant
# with the project's virtual environment. Run once from anywhere:
#   powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1

$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project ".venv\Scripts\python.exe"
$mainPy = Join-Path $project "main.py"

if (-not (Test-Path $python)) {
    Write-Error "Virtual environment not found at $python - create it first (see README, Setup)."
    exit 1
}

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "Voice Assistant.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $python
$shortcut.Arguments = "`"$mainPy`""
$shortcut.Description = "Start the voice assistant"
$shortcut.Save()

Write-Output "Shortcut created: $shortcutPath"
