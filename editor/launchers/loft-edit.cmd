@echo off
setlocal

rem Bootstrap LOFT-Edit on Windows. The interpreter search mirrors
rem launchers/loft-edit.sh and stays deliberately short: the real environment
rem choice happens in loft_edit.launcher.python_envs.get_preferred_python().
rem
rem Resolution order:
rem   1. LOFT_EDIT_PYTHON (LOFT_AIRSPACE_PYTHON, deprecated, only when unset)
rem   2. runtime\python_environment.json, the interpreter chosen in the launcher
rem   3. .venv in this checkout, then in the sibling LOFT-Sim checkout
rem   4. common conda locations
rem   5. the py launcher, then python, from PATH

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..") do set "REPO_ROOT=%%~fI"
set "PYTHON_EXE="
set "PYTHON_LAUNCHER="
set "SELECTED_ENV_JSON=%REPO_ROOT%\runtime\python_environment.json"

rem An override that names no interpreter is reported, not silently replaced by
rem whatever the search below finds. The old name is read only when the new one
rem is unset, exactly as loft_edit.launcher.python_envs.python_override() does.
if defined LOFT_EDIT_PYTHON (
  if exist "%LOFT_EDIT_PYTHON%" if not exist "%LOFT_EDIT_PYTHON%\*" set "PYTHON_EXE=%LOFT_EDIT_PYTHON%"
  if not defined PYTHON_EXE echo Warning: LOFT_EDIT_PYTHON="%LOFT_EDIT_PYTHON%" is not a file; ignoring it. 1>&2
) else if defined LOFT_AIRSPACE_PYTHON (
  echo Notice: LOFT_AIRSPACE_PYTHON is deprecated; set LOFT_EDIT_PYTHON instead. 1>&2
  if exist "%LOFT_AIRSPACE_PYTHON%" if not exist "%LOFT_AIRSPACE_PYTHON%\*" set "PYTHON_EXE=%LOFT_AIRSPACE_PYTHON%"
  if not defined PYTHON_EXE echo Warning: LOFT_AIRSPACE_PYTHON="%LOFT_AIRSPACE_PYTHON%" is not a file; ignoring it. 1>&2
)

if not defined PYTHON_EXE (
  if exist "%SELECTED_ENV_JSON%" (
    set "LOFT_SELECTED_ENV_JSON=%SELECTED_ENV_JSON%"
    for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $data = Get-Content -Raw -LiteralPath $env:LOFT_SELECTED_ENV_JSON | ConvertFrom-Json; $p = [string]$data.python; if ($p -and (Test-Path -LiteralPath $p)) { (Resolve-Path -LiteralPath $p).Path } } catch { }"`) do (
      if exist "%%P" set "PYTHON_EXE=%%P"
    )
    set "LOFT_SELECTED_ENV_JSON="
  )
)

if not defined PYTHON_EXE (
  if exist "%REPO_ROOT%\.venv\Scripts\python.exe" set "PYTHON_EXE=%REPO_ROOT%\.venv\Scripts\python.exe"
)
if not defined PYTHON_EXE (
  if exist "%REPO_ROOT%\..\LOFT-Sim\.venv\Scripts\python.exe" set "PYTHON_EXE=%REPO_ROOT%\..\LOFT-Sim\.venv\Scripts\python.exe"
)
if not defined PYTHON_EXE (
  if exist "%USERPROFILE%\anaconda3\python.exe" set "PYTHON_EXE=%USERPROFILE%\anaconda3\python.exe"
)
if not defined PYTHON_EXE (
  if exist "%USERPROFILE%\miniconda3\python.exe" set "PYTHON_EXE=%USERPROFILE%\miniconda3\python.exe"
)
if not defined PYTHON_EXE (
  where py >nul 2>nul
  if not errorlevel 1 set "PYTHON_LAUNCHER=py -3"
)
if not defined PYTHON_EXE if not defined PYTHON_LAUNCHER (
  where python >nul 2>nul
  if not errorlevel 1 set "PYTHON_LAUNCHER=python"
)

if not defined PYTHON_EXE if not defined PYTHON_LAUNCHER (
  echo Could not find Python. Install Python 3.12+, or set LOFT_EDIT_PYTHON to python.exe.
  pause
  exit /b 1
)

rem The package normally comes from `pip install -e .`; src/ on the path lets a
rem fresh clone open the launcher before that step and be told what is missing
rem by `loft-edit doctor` instead of by an ImportError.
if defined PYTHONPATH (
  set "PYTHONPATH=%REPO_ROOT%\src;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%REPO_ROOT%\src"
)

pushd "%REPO_ROOT%" >nul
if defined PYTHON_EXE (
  "%PYTHON_EXE%" -m loft_edit.launcher.entry %*
) else (
  %PYTHON_LAUNCHER% -m loft_edit.launcher.entry %*
)
set "EXIT_CODE=%ERRORLEVEL%"
popd >nul

if not "%EXIT_CODE%"=="0" (
  echo.
  echo LOFT-Edit exited with code %EXIT_CODE%.
  pause
)
exit /b %EXIT_CODE%
