@echo off
REM Starts the Surgical Instrument Annotator and opens it in the browser.
cd /d "%~dp0"
python -m instrument_annotator.server --open %*
pause
