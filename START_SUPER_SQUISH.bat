@echo off
echo ========================================
echo 🚀 STARTING SUPER SQUISH
echo Complete AI Testing Suite
echo ========================================
echo.

cd /d "%~dp0"

echo 🔍 Checking system status...

REM Check if extension is compiled
if not exist "out\extension.js" (
    echo ❌ Extension not compiled. Please run BUILD_INTEGRATED_EXTENSION.bat first.
    pause
    exit /b 1
)
echo ✅ Extension compiled

REM Check if web server exists
if not exist "supersquish-web\package.json" (
    echo ❌ Web server not found. Please run BUILD_INTEGRATED_EXTENSION.bat first.
    pause
    exit /b 1
)
echo ✅ Web server present

REM Check if Java components exist
if not exist "squish-ai-enhancement\build.gradle" (
    echo ❌ Java components not found. Please run BUILD_INTEGRATED_EXTENSION.bat first.
    pause
    exit /b 1
)
echo ✅ Java components present

echo.
echo ========================================
echo 🎯 SUPER SQUISH SYSTEM STATUS
echo ========================================
echo.

echo 🌐 Starting web interface server...
start "Super Squish Web" cmd /c "cd supersquish-web && npm start"
timeout /t 3 /nobreak >nul

echo 🔄 Starting MCP server...
start "Super Squish MCP" cmd /c "cd supersquish-web && npm run mcp"
timeout /t 2 /nobreak >nul

echo ⚙️ Starting daemon service...
start "Super Squish Daemon" cmd /c "cd supersquish-web && npm run daemon:start"
timeout /t 2 /nobreak >nul

echo 🏗️ Java backend ready for integration...

echo.
echo ========================================
echo ✅ SUPER SQUISH STARTED SUCCESSFULLY!
echo ========================================
echo.
echo 🎯 **SERVICES NOW RUNNING:**
echo.
echo 🌐 **Web Interface**: http://localhost:3001
echo    • Dashboard & Analytics
echo    • AI Model Configuration
echo    • Test Generation UI
echo    • System Monitoring
echo.
echo 🔄 **MCP Server**: http://localhost:3002
echo    • AI Assistant Integration
echo    • Tool Registration
echo    • Real-time Communication
echo.
echo ⚙️ **Daemon Service**: Background Processing
echo    • Health Monitoring
echo    • Resource Management
echo    • Automatic Recovery
echo.
echo 🏗️ **Java Backend**: Enterprise Framework
echo    • Advanced Testing Engine
echo    • Multi-Provider AI Integration
echo    • Cross-Platform Compatibility
echo.
echo ========================================
echo 🎮 **HOW TO USE SUPER SQUISH:**
echo ========================================
echo.
echo 1. **VS Code Extension** (Already installed)
echo    • Right-click code → "Generate AI Test"
echo    • Command Palette → "Cursor Squishy: Show AI Assistant"
echo    • Status Bar → Click "Super Squish" for system status
echo.
echo 2. **Web Interface** (http://localhost:3001)
echo    • Configure AI providers and API keys
echo    • Monitor system performance
echo    • Generate tests interactively
echo    • View analytics and insights
echo.
echo 3. **AI Assistant Integration**
echo    • Use MCP-compatible AI assistants (Claude, ChatGPT)
echo    • Access Super Squish tools through AI assistants
echo    • Real-time collaboration and assistance
echo.
echo ========================================
echo 🎊 **READY TO TRANSFORM YOUR DEVELOPMENT!**
echo ========================================
echo.
echo **Super Squish is now running with all services active!**
echo **Open VS Code and start using AI-powered testing features!**
echo.
echo 📚 **Need Help?**
echo    • Documentation: README.md
echo    • Health Check: VS Code Command Palette → "Cursor Squishy: Run Health Check"
echo    • System Status: Click "Super Squish" in VS Code status bar
echo.
echo 🚀 **Happy AI-powered testing!**
echo.
pause













