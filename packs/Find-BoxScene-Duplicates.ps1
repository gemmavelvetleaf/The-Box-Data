# The Box - Scene Name Duplicate Finder
# PowerShell 5.1+ | Read-only scan: never modifies scene files.
# Searches a folder AND all subfolders for scene headers of the form [Scene Name].
# Outputs a human-readable report plus duplicate and complete-inventory CSV files.
# Usage: .\Find-BoxScene-Duplicates.ps1 -Folder 'D:\My Box Scenes'
# Or run without -Folder, then enter a folder path (Enter = script's folder).

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Folder = ''
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Folder)) {
    $suggestedFolder = $PSScriptRoot
    if ([string]::IsNullOrWhiteSpace($suggestedFolder)) {
        $suggestedFolder = (Get-Location).Path
    }
    Write-Host ''
    Write-Host 'THE BOX - SCENE NAME DUPLICATE FINDER' -ForegroundColor Cyan
    Write-Host "Folder to scan (including all subfolders)."
    Write-Host "Press Enter to use: $suggestedFolder"
    $choice = Read-Host 'Folder'
    if ([string]::IsNullOrWhiteSpace($choice)) {
        $Folder = $suggestedFolder
    }
    else {
        $Folder = $choice.Trim().Trim('"')
    }
}

try {
    $Folder = (Resolve-Path -LiteralPath $Folder -ErrorAction Stop).ProviderPath
    if (-not (Test-Path -LiteralPath $Folder -PathType Container)) {
        throw 'The selected path is not a folder.'
    }
} catch {
    Write-Host "Unable to open folder: $Folder" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    return
}

# Scan all common TEXT-based pack/scene files throughout the selected folder.
# Exclude binary media, archives, scripts, and previous CSV reports.
$textExtensions = @('.txt', '.text', '.scene', '.scenes', '.pack', '.notecard',
                    '.ini', '.cfg', '.conf', '.dat', '.data', '.md', '.json',
                    '.yaml', '.yml', '.lsltxt')
$headerPattern = '^\s*\[([^\[\]\r\n]+)\]\s*$'
$entries = New-Object 'System.Collections.Generic.List[object]'
$failedFiles = New-Object 'System.Collections.Generic.List[string]'
$fileCount = 0

Write-Host "`nScanning all text scene files in: $Folder" -ForegroundColor Cyan

$files = @(Get-ChildItem -LiteralPath $Folder -File -Recurse -ErrorAction Stop |
    Where-Object { $textExtensions -contains $_.Extension.ToLowerInvariant() } |
    Sort-Object FullName)

foreach ($file in $files) {
    $fileCount++
    try {
        # Get-Content reads line-by-line; UTF8 covers standard Box scene exports.
        $lineNumber = 0
        foreach ($line in (Get-Content -LiteralPath $file.FullName -Encoding UTF8 -ErrorAction Stop)) {
            $lineNumber++
            if ($line -match $headerPattern) {
                $originalName = $Matches[1].Trim()
                if ($originalName.Length -eq 0) { continue }
                # Ignore case and insignificant whitespace, but NOT punctuation.
                $normalizedName = ($originalName -replace '\s+', ' ').ToLowerInvariant()
                $relativePath = $file.FullName.Substring($Folder.TrimEnd([char[]]@('\', '/')).Length).TrimStart([char[]]@('\', '/'))
                $entries.Add([pscustomobject]@{
                    SceneName      = $originalName
                    NameKey        = $normalizedName
                    File           = $relativePath
                    Line           = $lineNumber
                    FullPath       = $file.FullName
                })
            }
        }
    }
    catch {
        $failedFiles.Add(('{0}: {1}' -f $file.FullName, $_.Exception.Message))
    }
}

$groups = @($entries | Group-Object -Property NameKey | Sort-Object Name)
$duplicates = @($groups | Where-Object { $_.Count -gt 1 } | Sort-Object -Property @{Expression='Count';Descending=$true}, Name)
$duplicateRows = New-Object 'System.Collections.Generic.List[object]'
$inventoryRows = New-Object 'System.Collections.Generic.List[object]'
$reportLines = New-Object 'System.Collections.Generic.List[string]'

foreach ($entry in $entries) {
    $inventoryRows.Add([pscustomobject]@{
        SceneName = $entry.SceneName
        File      = $entry.File
        Line      = $entry.Line
    })
}

$reportLines.Add('THE BOX - DUPLICATE SCENE NAMES')
$reportLines.Add(('Folder: {0}' -f $Folder))
$reportLines.Add(('Scanned: {0}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')))
$reportLines.Add(('Text files scanned: {0}' -f $fileCount))
$reportLines.Add(('Scene headers found: {0}' -f $entries.Count))
$reportLines.Add(('Unique scene names: {0}' -f $groups.Count))
$reportLines.Add(('Names appearing more than once: {0}' -f $duplicates.Count))
$reportLines.Add(('Files that could not be read: {0}' -f $failedFiles.Count))
$reportLines.Add('')
$reportLines.Add('Matches ignore case and repeated spaces. Differences in punctuation remain different names.')
$reportLines.Add('These are NAME matches only; scene bodies and textures are NOT compared.')
$reportLines.Add('')

if ($duplicates.Count -eq 0) {
    $reportLines.Add('No duplicate [Scene Name] headers found.')
}
else {
    $duplicateNumber = 0
    foreach ($group in $duplicates) {
        $duplicateNumber++
        $displayName = $group.Group[0].SceneName
        $reportLines.Add(('{0}. [{1}] - {2} occurrences' -f $duplicateNumber, $displayName, $group.Count))
        foreach ($entry in @($group.Group | Sort-Object File, Line)) {
            $reportLines.Add(('    {0} (line {1}; header [{2}])' -f $entry.File, $entry.Line, $entry.SceneName))
            $duplicateRows.Add([pscustomobject]@{
                SceneName  = $entry.SceneName
                Occurrences = $group.Count
                File       = $entry.File
                Line       = $entry.Line
                FullPath   = $entry.FullPath
            })
        }
        $reportLines.Add('')
    }
}

if ($failedFiles.Count -gt 0) {
    $reportLines.Add('FILES NOT READ:')
    foreach ($item in $failedFiles) { $reportLines.Add('  ' + $item) }
    $reportLines.Add('')
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$base = Join-Path $Folder ('Box-Scene-Name-Check-' + $stamp)
$reportFile = $base + '.txt'
$duplicateCsv = $base + '-DUPLICATES.csv'
$inventoryCsv = $base + '-ALL-SCENES.csv'

# Save all three outputs INTO THE SCANNED FOLDER. Files are timestamped to avoid overwriting prior runs.
$reportLines | Set-Content -LiteralPath $reportFile -Encoding UTF8
if ($duplicateRows.Count -gt 0) {
    $duplicateRows | Export-Csv -LiteralPath $duplicateCsv -NoTypeInformation -Encoding UTF8
}
else {
    '"SceneName","Occurrences","File","Line","FullPath"' |
        Set-Content -LiteralPath $duplicateCsv -Encoding UTF8
}
if ($inventoryRows.Count -gt 0) {
    $inventoryRows | Sort-Object SceneName, File, Line |
        Export-Csv -LiteralPath $inventoryCsv -NoTypeInformation -Encoding UTF8
}
else {
    '"SceneName","File","Line"' |
        Set-Content -LiteralPath $inventoryCsv -Encoding UTF8
}

Write-Host ''
Write-Host ('Scanned {0} files; found {1} scene headers.' -f $fileCount, $entries.Count) -ForegroundColor Cyan
Write-Host ('Duplicate names: {0}' -f $duplicates.Count) -ForegroundColor $(if ($duplicates.Count) {'Yellow'} else {'Green'})
if ($duplicates.Count -gt 0) {
    foreach ($group in $duplicates) {
        Write-Host ('  [{0}]  x{1}' -f $group.Group[0].SceneName, $group.Count)
    }
}
Write-Host ''
Write-Host 'Saved the following files in your scene directory:' -ForegroundColor Green
Write-Host ('  Duplicate report: {0}' -f $reportFile)
Write-Host ('  Duplicate CSV:    {0}' -f $duplicateCsv)
Write-Host ('  Full scene list:  {0}' -f $inventoryCsv)
if ($failedFiles.Count -gt 0) {
    Write-Host ('WARNING: {0} files could not be read. See TXT report.' -f $failedFiles.Count) -ForegroundColor Yellow
}
Write-Host 'Original scene files were not changed.' -ForegroundColor Green
