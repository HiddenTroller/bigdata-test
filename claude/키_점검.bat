@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 check_live.py --solar 3 %*
  goto end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python check_live.py --solar 3 %*
  goto end
)
echo.
echo 파이썬이 설치되어 있지 않습니다.
echo https://www.python.org/downloads/ 에서 받아 설치한 뒤 이 파일을 다시 누르세요.
echo 설치 화면 아래쪽의 Add python.exe to PATH 를 꼭 체크하세요.
:end
echo.
pause
