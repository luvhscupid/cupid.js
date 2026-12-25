# real use on Windows (PowerShell, run by Test's script in accept/)

```powershell
$ErrorActionPreference = 'Stop'
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class U {
  [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
}
'@
function Key([byte[]]$keys) {            # real input: down in order, up in reverse
  foreach ($k in $keys) { [U]::keybd_event($k, 0, 0, [UIntPtr]::Zero) }
  [array]::Reverse($keys); foreach ($k in $keys) { [U]::keybd_event($k, 0, 2, [UIntPtr]::Zero) }
}
$start = Join-Path $PWD 'win-picker.cmd'                 # the spec's start: file, as the user double-clicks it
$p = Start-Process -FilePath $start -WindowStyle Normal -PassThru
try {
  $ready = $false                                        # wait for the app's own "running" sign, not a fixed sleep
  for ($i = 0; $i -lt 100 -and -not $ready; $i++) { Start-Sleep -Milliseconds 100; $ready = Test-Path "$env:TEMP\win-picker.ready" }
  if (-not $ready) { Write-Output 'not ready after 10 s'; exit 1 }
  Key 0x11,0x12,0x50                                      # Ctrl+Alt+P as a real key press
  $seen = $false; $t = [Diagnostics.Stopwatch]::StartNew()
  while (-not $seen -and $t.ElapsedMilliseconds -lt 3000) {
    Start-Sleep -Milliseconds 100
    $h = [U]::GetForegroundWindow(); $id = 0; [void][U]::GetWindowThreadProcessId($h, [ref]$id)
    $seen = [U]::IsWindowVisible($h) -and (Get-Process -Id $id).ProcessName -match 'powershell|pwsh|win-picker'
  }
  Write-Output "list visible and in front: $seen after $($t.ElapsedMilliseconds) ms"
  if (-not $seen) { exit 1 }
} finally {
  Get-CimInstance Win32_Process | Where-Object { $_.ParentProcessId -eq $p.Id } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
}
```

- Key codes: Ctrl 0x11, Alt 0x12, Shift 0x10, Win 0x5B, Enter 0x0D, Esc 0x1B, arrows 0x25-0x28, letters their capital ASCII.
- A `.cmd` start that launches PowerShell: stop the children too (above), or the app keeps running after the check.
- Read the selected item back (from the app's log or its window title) before pressing Enter; open only Calculator or Notepad.
