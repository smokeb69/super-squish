@echo off
echo Testing simple npm install...
npm install > output.log 2>&1
echo NPM install completed with exit code: %ERRORLEVEL%
type output.log | findstr /C:"found 0 vulnerabilities"
if %ERRORLEVEL% EQU 0 (
    echo SUCCESS: npm install worked!
) else (
    echo FAILED: npm install had issues
)
