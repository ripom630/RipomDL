@echo off
REM Build RipomDL.exe on Windows (run from the project folder).
REM Needs Python 3.12 installed. No Python needed to run the exe.
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name RipomDL main.py
echo.
echo Built: dist\RipomDL.exe
pause
