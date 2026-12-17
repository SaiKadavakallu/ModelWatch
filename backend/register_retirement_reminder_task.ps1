$ErrorActionPreference = "Stop"

$taskName = "ModelLifecycleMonitor-RetirementReminders"
$backendPath = $PSScriptRoot
$pythonPath = Join-Path $backendPath "venv\Scripts\python.exe"
$managePath = Join-Path $backendPath "manage.py"

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "Project virtualenv Python was not found at $pythonPath"
}

$existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue

$action = New-ScheduledTaskAction `
    -Execute $pythonPath `
    -Argument "`"$managePath`" send_retirement_reminders" `
    -WorkingDirectory $backendPath
$triggers = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(5) `
    -RepetitionInterval (New-TimeSpan -Minutes 5) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

if ($existingTask) {
    Set-ScheduledTask `
        -TaskName $taskName `
        -Action $action `
        -Trigger $triggers `
        -Settings $settings `
        -Principal $principal | Out-Null
    Write-Output "Updated '$taskName' to run hourly."
} else {
    Register-ScheduledTask `
        -TaskName $taskName `
        -Action $action `
        -Trigger $triggers `
        -Settings $settings `
        -Principal $principal `
        -Description "Checks hourly and sends one automatic reminder per deployment/retirement date while 0-60 days remain." | Out-Null
    Write-Output "Registered '$taskName' to run hourly."
}

Write-Output "The user must be signed in and the computer must be on."
