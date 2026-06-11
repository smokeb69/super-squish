@echo off
echo ========================================
echo 🔍 QUICK BUILD TEST
echo Testing individual components
echo ========================================
echo.

cd /d "%~dp0"

echo 🧪 Testing extension dependencies...
call npm install >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo ✅ Extension npm install works
) else (
    echo ❌ Extension npm install failed
    goto :error
)

echo 🧪 Testing web server dependencies...
cd supersquish-web
call npm install --legacy-peer-deps >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo ✅ Web server npm install works
) else (
    echo ❌ Web server npm install failed
    cd ..
    goto :error
)

echo 🧪 Testing TypeScript compilation...
cd ..
call npm run compile >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo ✅ TypeScript compilation works
) else (
    echo ❌ TypeScript compilation failed
    goto :error
)

echo 🧪 Testing Java build...
cd squish-ai-enhancement
if exist gradlew.bat (
    call gradlew.bat clean build --quiet >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        echo ✅ Java build works
    ) else (
        echo ❌ Java build failed
        cd ..
        goto :error
    )
) else (
    echo ⚠️ Gradle wrapper not found, skipping Java test
)
cd ..

echo.
echo ========================================
echo ✅ ALL TESTS PASSED!
echo ========================================
echo.
echo 🎉 Your Super Squish integrated system is ready to build!
echo.
echo Run: BUILD_INTEGRATED_EXTENSION.bat
echo.
goto :end

:error
echo.
echo ========================================
echo ❌ BUILD TEST FAILED
echo ========================================
echo.
echo Please check the error messages above and fix any issues.
echo Then run this test again.
echo.
:end
pause













