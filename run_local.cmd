@echo off
setlocal
if exist "%USERPROFILE%\miniconda3\condabin\conda.bat" (
    call "%USERPROFILE%\miniconda3\condabin\conda.bat" activate torment
) else (
    call conda activate torment
)
if errorlevel 1 exit /b %errorlevel%
set PYTHONDONTWRITEBYTECODE=1
set PYTHONUTF8=1
pushd "%~dp0"
python -m torment_service.local %*
set LOCAL_RESULT=%errorlevel%
popd
exit /b %LOCAL_RESULT%
