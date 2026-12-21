# The Box - Scene Name and Texture UUID Duplicate Finder (v2)
# PowerShell 5.1+ | Read-only scene scan: never modifies original scene files.
# Searches a folder and its subfolders for scene headers of the form [Scene Name].
# Checks duplicate scene names AND texture UUIDs used in more than one scene.
# The same UUID on several panels of ONE scene is normal, not a duplicate.
# Outputs a human-readable report plus name and texture CSV files.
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
    Write-Host 'THE BOX - SCENE NAME AND TEXTURE UUID CHECKER' -ForegroundColor Cyan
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
# Match Box texture assignments, not UUID references in other metadata.
# Geometry: floor, ceiling, four walls, and optional outside surfaces O1..O12.
# The '|<...' part distinguishes texture records from unrelated UUID fields.
$texturePattern = '^\s*(F|C|W[1-4]|O(?:[1-9]|1[0-2]))\s*=\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s*\|\s*<'
$entries = New-Object 'System.Collections.Generic.List[object]'
$textureUses = New-Object 'System.Collections.Generic.List[object]'
$sceneSerial = 0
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
        $currentScene = $null
        $relativePath = $file.FullName.Substring($Folder.TrimEnd([char[]]@('\', '/')).Length).TrimStart([char[]]@('\', '/'))
        foreach ($line in (Get-Content -LiteralPath $file.FullName -Encoding UTF8 -ErrorAction Stop)) {
            $lineNumber++
            if ($line -match $headerPattern) {
                $originalName = $Matches[1].Trim()
                if ($originalName.Length -eq 0) { continue }
                # Ignore case and insignificant whitespace, but NOT punctuation.
                $normalizedName = ($originalName -replace '\s+', ' ').ToLowerInvariant()
                $sceneSerial++
                $currentScene = [pscustomobject]@{
                    SceneId        = $sceneSerial
                    SceneName      = $originalName
                    NameKey        = $normalizedName
                    File           = $relativePath
                    Line           = $lineNumber
                    FullPath       = $file.FullName
                }
                $entries.Add($currentScene)
            }
            elseif ($null -ne $currentScene -and $line -match $texturePattern) {
                $panel = $Matches[1].ToUpperInvariant()
                $uuid = $Matches[2].ToLowerInvariant()
                # Ignore the empty/default NULL_KEY placeholder, if present.
                if ($uuid -ne '00000000-0000-0000-0000-000000000000') {
                    $textureUses.Add([pscustomobject]@{
                        UUID      = $uuid
                        SceneId   = $currentScene.SceneId
                        SceneName = $currentScene.SceneName
                        File      = $currentScene.File
                        Line      = $currentScene.Line
                        Panel     = $panel
                    })
                }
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
$textureRows = New-Object 'System.Collections.Generic.List[object]'
$reuseRows = New-Object 'System.Collections.Generic.List[object]'
$textureGroups = @($textureUses | Group-Object -Property UUID | Sort-Object Name)
$reusedTextures = New-Object 'System.Collections.Generic.List[object]'

# Collect one record per (UUID, scene). Reusing a texture on the six panels
# of a SINGLE scene is normal. Only >1 distinct scene records counts as reuse.
foreach ($group in $textureGroups) {
    $sceneGroups = @($group.Group | Group-Object -Property SceneId)
    $sceneCount = $sceneGroups.Count
    if ($sceneCount -gt 1) {
        $reusedTextures.Add([pscustomobject]@{
            UUID = $group.Name
            Scenes = $sceneCount
            PanelUses = $group.Count
        })
    }
    foreach ($sceneGroup in $sceneGroups) {
        $first = $sceneGroup.Group[0]
        $panels = (@($sceneGroup.Group | ForEach-Object { $_.Panel } | Sort-Object -Unique) -join ', ')
        $item = [pscustomobject]@{
            UUID = $group.Name
            SceneCount = $sceneCount
            PanelUses = $group.Count
            SceneName = $first.SceneName
            Panels = $panels
            File = $first.File
            Line = $first.Line
        }
        $textureRows.Add($item)
        if ($sceneCount -gt 1) { $reuseRows.Add($item) }
    }
}
$reusedSorted = @($reusedTextures | Sort-Object -Property @{Expression='Scenes';Descending=$true}, UUID)

foreach ($entry in $entries) {
    $inventoryRows.Add([pscustomobject]@{
        SceneName = $entry.SceneName
        File      = $entry.File
        Line      = $entry.Line
    })
}

$reportLines.Add('THE BOX - SCENE NAME AND TEXTURE UUID CHECK')
$reportLines.Add(('Folder: {0}' -f $Folder))
$reportLines.Add(('Scanned: {0}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')))
$reportLines.Add(('Text files scanned: {0}' -f $fileCount))
$reportLines.Add(('Scene headers found: {0}' -f $entries.Count))
$reportLines.Add(('Unique scene names: {0}' -f $groups.Count))
$reportLines.Add(('Names appearing more than once: {0}' -f $duplicates.Count))
$reportLines.Add(('Distinct texture UUIDs: {0}' -f $textureGroups.Count))
$reportLines.Add(('Texture UUIDs used by multiple scenes: {0}' -f $reusedSorted.Count))
$reportLines.Add(('Files that could not be read: {0}' -f $failedFiles.Count))
$reportLines.Add('')
$reportLines.Add('Matches ignore case and repeated spaces. Differences in punctuation remain different names.')
$reportLines.Add('Texture checks match UUIDs, not visual similarity or duplicate uploads with different UUIDs.')
$reportLines.Add('Only UUID use across different scene records counts; repeated panels in one scene do not.')
$reportLines.Add('The same UUID in two scenes is informational; sharing a texture can be intentional.')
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

$reportLines.Add('')
$reportLines.Add('TEXTURE UUIDS USED BY MORE THAN ONE SCENE')
$reportLines.Add('')
if ($reusedSorted.Count -eq 0) {
    $reportLines.Add('No texture UUIDs reused across different scenes.')
}
else {
    $reuseNumber = 0
    foreach ($texture in $reusedSorted) {
        $reuseNumber++
        $reportLines.Add(('{0}. {1} - {2} scenes; {3} panel assignments' -f $reuseNumber, $texture.UUID, $texture.Scenes, $texture.PanelUses))
        foreach ($record in @($reuseRows | Where-Object { $_.UUID -eq $texture.UUID } | Sort-Object File, Line)) {
            $reportLines.Add(('    [{0}] {1} (scene line {2}; panels: {3})' -f $record.SceneName, $record.File, $record.Line, $record.Panels))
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
$reuseCsv = $base + '-REUSED-TEXTURES.csv'
$textureCsv = $base + '-ALL-TEXTURE-USES.csv'

# Save all five outputs INTO THE SCANNED FOLDER. Files are timestamped to avoid overwriting prior runs.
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

# One row per scene/UUID, with panels listed in a single cell.
$textureHeader = '"UUID","SceneCount","PanelUses","SceneName","Panels","File","Line"'
if ($reuseRows.Count -gt 0) {
    $reuseRows | Sort-Object UUID, File, Line |
        Export-Csv -LiteralPath $reuseCsv -NoTypeInformation -Encoding UTF8
}
else {
    $textureHeader | Set-Content -LiteralPath $reuseCsv -Encoding UTF8
}
if ($textureRows.Count -gt 0) {
    $textureRows | Sort-Object UUID, File, Line |
        Export-Csv -LiteralPath $textureCsv -NoTypeInformation -Encoding UTF8
}
else {
    $textureHeader | Set-Content -LiteralPath $textureCsv -Encoding UTF8
}

Write-Host ''
Write-Host ('Scanned {0} files; found {1} scene headers.' -f $fileCount, $entries.Count) -ForegroundColor Cyan
Write-Host ('Duplicate names: {0}' -f $duplicates.Count) -ForegroundColor $(if ($duplicates.Count) {'Yellow'} else {'Green'})
if ($duplicates.Count -gt 0) {
    foreach ($group in $duplicates) {
        Write-Host ('  [{0}]  x{1}' -f $group.Group[0].SceneName, $group.Count)
    }
}
Write-Host ('Texture UUIDs used in multiple scenes: {0}' -f $reusedSorted.Count) -ForegroundColor $(if ($reusedSorted.Count) {'Yellow'} else {'Green'})
if ($reusedSorted.Count -gt 0) {
    Write-Host ('  Full cross-reference written to: {0}' -f $reuseCsv)
}
Write-Host ''
Write-Host 'Saved the following files in your scene directory:' -ForegroundColor Green
Write-Host ('  Duplicate report: {0}' -f $reportFile)
Write-Host ('  Duplicate CSV:    {0}' -f $duplicateCsv)
Write-Host ('  Full scene list:  {0}' -f $inventoryCsv)
Write-Host ('  Reused textures:   {0}' -f $reuseCsv)
Write-Host ('  All texture uses:  {0}' -f $textureCsv)
if ($failedFiles.Count -gt 0) {
    Write-Host ('WARNING: {0} files could not be read. See TXT report.' -f $failedFiles.Count) -ForegroundColor Yellow
}
Write-Host 'Original scene files were not changed.' -ForegroundColor Green
