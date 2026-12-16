# This script is passed as fixed program text to Windows PowerShell. User values
# are read only as JSON data; they are never interpolated into executable code.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Property($owner, [int]$id) {
    foreach ($p in $owner.Properties) { if ([int]$p.PropertyID -eq $id) { return $p } }
    return $null
}
function Value($owner, [int]$id, $fallback) {
    $p = Property $owner $id
    if ($null -eq $p) { return $fallback }
    return $p.Value
}
function Set-Optional($owner, [int]$id, [int]$value) {
    $p = Property $owner $id
    if ($null -ne $p) { try { $p.Value = $value } catch { } }
}
function Set-Resolution($item, [int]$id, [int]$requested) {
    $p = Property $item $id
    if ($null -eq $p) { return $requested }
    $chosen = $requested
    if ([int]$p.SubType -eq 1) {
        $chosen = [Math]::Max([int]$p.SubTypeMin, [Math]::Min([int]$p.SubTypeMax, $chosen))
        $step = [int]$p.SubTypeStep
        if ($step -gt 0) { $chosen = [int]$p.SubTypeMin + [int][Math]::Floor(($chosen-[int]$p.SubTypeMin)/$step)*$step }
    } elseif ([int]$p.SubType -eq 2) {
        $values = @($p.SubTypeValues)
        if ($values.Count -gt 0) { $chosen = [int]($values | Sort-Object { [Math]::Abs([int]$_-$requested) } | Select-Object -First 1) }
    }
    $p.Value = $chosen
    return [int]$p.Value
}
try {
    $request = [IO.File]::ReadAllText($env:FACTO_SCAN_REQUEST, $utf8) | ConvertFrom-Json
    $manager = New-Object -ComObject WIA.DeviceManager
    if ($request.action -eq 'devices') {
        $devices = @(foreach ($info in $manager.DeviceInfos) {
            if ([int]$info.Type -eq 1) {
                @{ id=[string]$info.DeviceID; name=[string](Value $info 7 'Scanner'); manufacturer=[string](Value $info 3 '') }
            }
        })
        $response = @{ ok=$true; devices=$devices }
    } elseif ($request.action -eq 'scan') {
        $info = $null
        foreach ($candidate in $manager.DeviceInfos) {
            if ([int]$candidate.Type -eq 1 -and [string]$candidate.DeviceID -eq [string]$request.device_id) { $info=$candidate; break }
        }
        if ($null -eq $info) {
            $response = @{ ok=$false; code='80210015' }
        } else {
            $device = $info.Connect()
            $feeder = $request.source -eq 'feeder'
            # WIA 1.x chooses the source on the device; WIA 2.x exposes source items.
            Set-Optional $device 3088 $(if ($feeder) { 1 } else { 2 })
            Set-Optional $device 3096 1
            $category = if ($feeder) { '{fe131934-f84c-42ad-8da4-6129cddd7288}' } else { '{fb607b1f-43f3-488b-855b-fb703ec342a6}' }
            $item = $null
            $hasCategories = $false
            foreach ($candidate in $device.Items) {
                $itemCategory = [string](Value $candidate 4125 '')
                if ($itemCategory) { $hasCategories=$true }
                if ($itemCategory.Trim('{}') -eq $category.Trim('{}')) { $item=$candidate; break }
            }
            if ($null -eq $item -and $hasCategories) {
                $response = @{ ok=$false; message=$(if ($feeder) { 'Ce scanner ne propose pas de chargeur via son pilote WIA. Choisissez la vitre.' } else { 'Ce scanner ne propose pas de vitre via son pilote WIA. Choisissez le chargeur.' }) }
            } else {
                if ($null -eq $item) { $item=$device.Items.Item(1) }
                # FRONT_ONLY on a feeder; one page per request, including WIA 2.x.
                if ($feeder) { Set-Optional $item 3088 32; Set-Optional $item 3096 1 }
                Set-Optional $item 6146 $(if ($request.color -eq 'gray') { 2 } else { 1 })
                $dpiX = Set-Resolution $item 6147 ([int]$request.dpi)
                $dpiY = Set-Resolution $item 6148 ([int]$request.dpi)
                Set-Optional $item 6149 0
                Set-Optional $item 6150 0
                # Scan the entire usable area instead of a driver's last crop.
                $extent = Property $item 6151
                if ($null -ne $extent -and [int]$extent.SubType -eq 1) { Set-Optional $item 6151 ([int]$extent.SubTypeMax) }
                $extent = Property $item 6152
                if ($null -ne $extent -and [int]$extent.SubType -eq 1) { Set-Optional $item 6152 ([int]$extent.SubTypeMax) }
                $image = $item.Transfer('{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}')
                if ($null -eq $image) { throw "Le pilote n'a renvoyé aucune image." }
                $image.SaveFile([string]$request.destination)
                $response = @{ ok=$true; dpi_x=$dpiX; dpi_y=$dpiY }
            }
        }
    } else { throw 'Unknown scan action' }
} catch {
    $exception = $_.Exception
    while ($null -ne $exception.InnerException) { $exception=$exception.InnerException }
    $code = [BitConverter]::ToUInt32([BitConverter]::GetBytes([int]$exception.HResult),0).ToString('X8')
    $response = @{ ok=$false; code=$code; error=[string]$exception.Message }
}
[IO.File]::WriteAllText($env:FACTO_SCAN_RESPONSE, ($response | ConvertTo-Json -Depth 8 -Compress), $utf8)
