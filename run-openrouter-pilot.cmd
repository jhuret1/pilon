@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not "%~2"=="" goto invalid_arguments
if /i "%~1"=="--help" goto help
if /i "%~1"=="/?" goto help
if "%~1"=="" goto prepare
if /i "%~1"=="--execute" goto prepare
goto invalid_arguments

:prepare
pushd "%~dp0" || exit /b 1
set "pilot_python=python"
if exist ".venv\Scripts\python.exe" set "pilot_python=.venv\Scripts\python.exe"
if exist "runtime\component-deps-1.7.1\venv\Scripts\python.exe" set "pilot_python=runtime\component-deps-1.7.1\venv\Scripts\python.exe"
if /i "%~1"=="--execute" goto execute

echo Previewing B1 and P0 on the same 30 development requests.
for %%A in (B1 P0) do (
    "%pilot_python%" -m experiments.resumable_pilot dry-run --scope pilot --arm %%A
    if errorlevel 1 goto failed
)
echo Preview complete. Provider calls: 0. Spend: USD 0.
echo To run this pilot from PowerShell, use .\run-openrouter-pilot.cmd --execute
popd
exit /b 0

:execute
set "pilot_id="
for /f "delims=" %%I in ('%pilot_python% -c "import uuid; print(uuid.uuid4().hex)"') do set "pilot_id=%%I"
if not defined pilot_id goto failed
set "pilot_root=runtime\experiment-campaign\pilots\%pilot_id%"
mkdir "%pilot_root%" || goto failed
echo Running 30 development requests per arm with openai/gpt-4o-mini-2024-07-18 on openai.
echo Shared campaign cap: USD 7. Successful identical calls reuse the warm cache.
echo Output cap: 4096 tokens. A verified billed truncation may retry once at 12288 tokens.
echo Results: "%CD%\%pilot_root%"
for %%A in (B1 P0) do (
    echo Running %%A ...
    "%pilot_python%" -m experiments.resumable_pilot run --arm %%A --scope pilot --execute --env-file .env --model openai/gpt-4o-mini-2024-07-18 --provider openai --budget-usd 7 --max-output-tokens 4096 --cache-mode warm --out "%pilot_root%\%%A"
    if errorlevel 1 goto failed
)
echo Replaying both arms and exporting the joint report ...
"%pilot_python%" -m experiments.resumable_pilot report --run-dir "%pilot_root%\B1" --run-dir "%pilot_root%\P0" --out "%pilot_root%\report"
if errorlevel 1 goto failed
echo Pilot complete. Open "%CD%\%pilot_root%\report\report.html"
popd
exit /b 0

:failed
echo Pilot stopped. See the error above. 1>&2
if defined pilot_root echo Run files: "%CD%\%pilot_root%" 1>&2
popd
exit /b 1

:invalid_arguments
echo Unknown arguments. Use .\run-openrouter-pilot.cmd --help for usage. 1>&2
exit /b 2

:help
echo .\run-openrouter-pilot.cmd            Preview the 30-case B1 and P0 pilot.
echo .\run-openrouter-pilot.cmd --execute  Run the pilot using OPENROUTER_API_KEY from .env.
echo Each execution creates a new results directory under runtime\experiment-campaign\pilots.
echo Executions share the USD 7 campaign budget and reuse successful identical requests.
exit /b 0
