@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".env.example" (
  echo 압축을 먼저 푼 뒤, 푼 폴더 안에서 이 파일을 누르세요.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
echo 메모장에서 = 뒤에 키를 붙여 넣고 저장하세요. 이미 넣어 둔 키는 그대로 있습니다.
echo 발급 방법: docs\API_발급.md
start "" notepad ".env"
