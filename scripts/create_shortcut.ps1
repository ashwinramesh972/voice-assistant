# Creates a "Voice Assistant" shortcut on the Desktop that starts the assistant with the
# project's virtual environment. pythonw.exe runs it without a console window.
# Run once from anywhere:
#   powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1
#
# With -StartWithWindows it also starts quietly every time you sign in. To undo that,
# switch "Voice Assistant" off in Windows Settings > Apps > Startup.

param([switch]$StartWithWindows)

$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project ".venv\Scripts\pythonw.exe"
$mainPy = Join-Path $project "main.py"

if (-not (Test-Path $python)) {
    Write-Error "Virtual environment not found at $python - create it first (see README, Setup)."
    exit 1
}

function New-AssistantShortcut([string]$Folder, [string]$Options) {
    $path = Join-Path $Folder "Voice Assistant.lnk"
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $shortcut.TargetPath = $python
    $shortcut.Arguments = "`"$mainPy`" $Options".Trim()
    $shortcut.WorkingDirectory = $project
    $shortcut.IconLocation = Join-Path $project "assets\ash.ico"
    $shortcut.Description = "Start the voice assistant"
    $shortcut.Save()
    Write-Output "Shortcut created: $path"
}

New-AssistantShortcut ([Environment]::GetFolderPath("Desktop"))
if ($StartWithWindows) {
    New-AssistantShortcut ([Environment]::GetFolderPath("Startup")) "--quiet"
}
