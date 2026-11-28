@echo off
cd /d "%~dp0"
python -m pip install -U pyinstaller cryptography
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name "AI用量监视器" ^
  --hidden-import cryptography ^
  --hidden-import cryptography.hazmat.primitives.ciphers.aead ^
  --collect-all cryptography ^
  app.py
echo.
echo 输出: dist\AI用量监视器.exe
pause
