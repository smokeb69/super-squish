@echo off
echo ========================================
echo 🧪 TESTING BUILD STEPS INDIVIDUALLY
echo ========================================
echo.

cd /d "%~dp0"

echo Step 1: Test extension npm install
npm install > nul 2>&1
set EXITCODE=%ERRORLEVEL%
if %EXITCODE% EQU 0 (
    echo ✅ Extension npm install SUCCESS
) else (
    echo ❌ Extension npm install FAILED (Exit code: %EXITCODE%)
    exit /b 1
)
echo.

echo Step 2: Test web server npm install
cd supersquish-web
npm install --legacy-peer-deps > nul 2>&1
set EXITCODE=%ERRORLEVEL%
if %EXITCODE% EQU 0 (
    echo ✅ Web server npm install SUCCESS
) else (
    echo ❌ Web server npm install FAILED (Exit code: %EXITCODE%)
    cd ..
    exit /b 1
)
cd ..
echo.

echo Step 3: Test Java build
cd squish-ai-enhancement
if exist gradlew.bat (
    call gradlew.bat clean build createStandaloneJar
    if %ERRORLEVEL% EQU 0 (
        echo ✅ Java build SUCCESS
    ) else (
        echo ❌ Java build FAILED
    )
) else (
    echo ⚠️ Gradle wrapper not found, skipping Java build
)
cd ..
echo.

echo Step 4: Test web server build
cd supersquish-web
call npm run build
if %ERRORLEVEL% EQU 0 (
    echo ✅ Web server build SUCCESS
) else (
    echo ❌ Web server build FAILED
)
cd ..
echo.

echo Step 5: Test TypeScript compilation
call npm run compile
if %ERRORLEVEL% EQU 0 (
    echo ✅ TypeScript compilation SUCCESS
) else (
    echo ❌ TypeScript compilation FAILED
    exit /b 1
)
echo.

echo Step 6: Test extension packaging
call npx vsce package
if %ERRORLEVEL% EQU 0 (
    echo ✅ Extension packaging SUCCESS
    echo.
    echo 🎉 ALL TESTS PASSED! Ready for full build.
) else (
    echo ❌ Extension packaging FAILED
    exit /b 1
)

echo.
