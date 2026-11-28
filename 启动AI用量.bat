@echo off
cd /d "%~dp0"
if exist "dist\AI用量监视器.exe" (
  start "" "dist\AI用量监视器.exe"
  exit /b 0
)
if exist "AI用量监视器.exe" (
  start "" "AI用量监视器.exe"
  exit /b 0
)
echo 未找到 exe，请先运行 build_exe.bat
pause
