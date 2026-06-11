@echo off
echo ========================================
echo 🧪 TESTING NPM INSTALL
echo ========================================
echo.

cd /d "%~dp0"

echo 🔧 Testing npm install with legacy peer deps...
call npm install --legacy-peer-deps
if %ERRORLEVEL% EQU 0 (
    echo ✅ npm install successful!
) else (
    echo ❌ npm install failed
    echo.
    echo 🔧 Trying alternative methods...
    echo.
    echo Method 1: Clear cache and retry
    call npm cache clean --force
    call npm install --legacy-peer-deps
    if %ERRORLEVEL% EQU 0 (
        echo ✅ Method 1 successful!
        goto :success
    )
    echo.
    echo Method 2: Force install (not recommended)
    call npm install --force
    if %ERRORLEVEL% EQU 0 (
        echo ✅ Method 2 successful!
        goto :success
    )
    echo.
    echo ❌ All methods failed
    echo Please check your Node.js version and network connection
    pause
    exit /b 1
)

:success
echo.
echo 🎉 Dependencies installed successfully!
echo You can now run BUILD_INTEGRATED_EXTENSION.bat
echo.
pause













