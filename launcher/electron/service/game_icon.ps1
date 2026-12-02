# Independently implemented Windows resource installation. Changes icon resources
# only; no game code or supplied disc/ELF data is read or modified.
param([Parameter(Mandatory=$true)][string]$Executable,
      [Parameter(Mandatory=$true)][string]$Icon)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MotorStormIconResource {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    public static extern IntPtr BeginUpdateResourceW(string file, bool deleteExisting);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    public static extern bool UpdateResourceW(IntPtr handle, IntPtr type, IntPtr name, ushort language, byte[] bytes, uint size);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool EndUpdateResourceW(IntPtr handle, bool discard);
}
'@
$iconBytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Icon).Path)
if ($iconBytes.Length -lt 6 -or [BitConverter]::ToUInt16($iconBytes,0) -ne 0 -or [BitConverter]::ToUInt16($iconBytes,2) -ne 1) { throw 'Invalid Windows icon' }
$count = [BitConverter]::ToUInt16($iconBytes,4)
if ($count -lt 1 -or $count -gt 64 -or $iconBytes.Length -lt 6 + 16*$count) { throw 'Invalid icon directory' }
$images = @()
$group = New-Object byte[] (6+14*$count)
[Array]::Copy($iconBytes,0,$group,0,6)
for ($entry=0; $entry -lt $count; $entry++) {
    $sourceOffset = 6+16*$entry
    $size = [BitConverter]::ToUInt32($iconBytes,$sourceOffset+8)
    $offset = [BitConverter]::ToUInt32($iconBytes,$sourceOffset+12)
    if ($size -lt 1 -or [uint64]$offset+[uint64]$size -gt $iconBytes.Length) { throw 'Invalid icon image bounds' }
    $pixels = New-Object byte[] $size
    [Array]::Copy($iconBytes,$offset,$pixels,0,$size)
    $images += ,$pixels
    [Array]::Copy($iconBytes,$sourceOffset,$group,(6+14*$entry),12)
    [Array]::Copy([BitConverter]::GetBytes([uint16]($entry+1)),0,$group,(18+14*$entry),2)
}
$handle = [MotorStormIconResource]::BeginUpdateResourceW((Resolve-Path -LiteralPath $Executable).Path,$false)
if ($handle -eq [IntPtr]::Zero) { throw "Cannot open executable icon resources: $([Runtime.InteropServices.Marshal]::GetLastWin32Error())" }
try {
    for ($entry=0; $entry -lt $count; $entry++) {
        $pixels = $images[$entry]
        if (![MotorStormIconResource]::UpdateResourceW($handle,[IntPtr]3,[IntPtr]($entry+1),0,$pixels,$pixels.Length)) { throw 'Cannot write icon image resource' }
    }
    if (![MotorStormIconResource]::UpdateResourceW($handle,[IntPtr]14,[IntPtr]1,0,$group,$group.Length)) { throw 'Cannot write icon group resource' }
    if (![MotorStormIconResource]::EndUpdateResourceW($handle,$false)) { throw 'Cannot commit icon resources' }
    $handle = [IntPtr]::Zero
} finally {
    if ($handle -ne [IntPtr]::Zero) { [void][MotorStormIconResource]::EndUpdateResourceW($handle,$true) }
}
Write-Output "Installed $count Windows icon resolutions."
