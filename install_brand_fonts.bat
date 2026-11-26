@echo off
cd /d "%~dp0"
echo Select the original mgts-brandbook.zip file in the dialog.
powershell -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.IO.Compression.FileSystem; $d=New-Object System.Windows.Forms.OpenFileDialog; $d.Filter='ZIP (*.zip)|*.zip'; if($d.ShowDialog() -ne 'OK'){exit 1}; $z=[IO.Compression.ZipFile]::OpenRead($d.FileName); try { $dest=Join-Path (Get-Location) 'static/brand/fonts'; New-Item -ItemType Directory -Force $dest | Out-Null; foreach($n in @('MTSText-Regular.otf','MTSText-Medium.otf','MTSText-Bold.otf','MTSExtended-Black.otf','MTSExtended-Medium.otf')){ $e=$z.Entries | Where-Object { $_.FullName -like ('*/assets/fonts/'+$n) } | Select-Object -First 1; if(!$e){throw ('Missing: '+$n)}; [IO.Compression.ZipFileExtensions]::ExtractToFile($e,(Join-Path $dest $n),$true); Write-Host ('Installed: '+$n) } } finally {$z.Dispose()}"
if errorlevel 1 (echo Font setup failed or cancelled. See instructions.) else (echo Fonts ready. Refresh the browser with Ctrl+F5.)
pause
