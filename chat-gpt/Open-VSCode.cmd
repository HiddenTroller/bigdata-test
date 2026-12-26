@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "server_lsh.py" goto wrongfolder
if exist ".env" goto editor
if not exist ".env.example" goto wrongfolder
copy /-Y ".env.example" ".env" <nul >nul
if errorlevel 1 goto copyerror
:editor
for %%F in ("%LocalAppData%\Programs\Microsoft VS Code\Code.exe" "%ProgramFiles%\Microsoft VS Code\Code.exe" "%ProgramFiles(x86)%\Microsoft VS Code\Code.exe") do (
    if exist "%%~F" (
        start "" "%%~F" --new-window "." ".env"
        if errorlevel 1 goto failed
        goto done
    )
)
for %%F in (code.cmd code.exe) do (
    if not "%%~$PATH:F"=="" (
        call "%%~$PATH:F" --new-window "." ".env"
        if errorlevel 1 goto failed
        goto done
    )
)
echo Install VS Code from https://code.visualstudio.com/download and try again.
goto error
:wrongfolder
echo Extract the project first. Place Open-VSCode.cmd next to server_lsh.py and .env.example.
goto error
:copyerror
echo Cannot create .env. Check folder permissions.
goto error
:failed
echo VS Code did not start. Open this folder and .env manually.
:error
pause
popd
exit /b 1
:done
popd
exit /b 0
