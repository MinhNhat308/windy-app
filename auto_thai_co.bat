@echo off
setlocal
cd /d "%~dp0"
set "PY_EXE=C:\Users\ad\AppData\Local\Python\pythoncore-3.14-64\python.exe"

if /I "%~1"=="build" (
	pyinstaller --noconfirm --noconsole auto_thai_co.spec
	goto :eof
)

if exist "%PY_EXE%" (
	"%PY_EXE%" auto_thai_co.py
	if errorlevel 1 (
		echo.
		echo auto_thai_co.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

where python >nul 2>&1
if %errorlevel%==0 (
	python auto_thai_co.py
	if errorlevel 1 (
		echo.
		echo auto_thai_co.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

where py >nul 2>&1
if %errorlevel%==0 (
	py -3 auto_thai_co.py
	if errorlevel 1 (
		echo.
		echo auto_thai_co.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

echo Khong tim thay Python.
echo Cai Python 3.x va tick Add Python to PATH, sau do chay lai file nay.
pause