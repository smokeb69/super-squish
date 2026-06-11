@echo off
echo ========================================
echo 🚀 STARTING SUPER SQUISH SERVICES
echo ========================================
echo.

cd /d "%~dp0"

echo 🔧 Starting all Super Squish services manually...
echo.

REM Start web server in background
echo 🌐 Starting web server on port 3001...
start "Super Squish Web Server" cmd /c "cd supersquish-web && npm start"
timeout /t 3 /nobreak >nul

REM Start MCP server in background
echo 🔄 Starting MCP server on port 3002...
start "Super Squish MCP Server" cmd /c "cd supersquish-web && npm run mcp"
timeout /t 2 /nobreak >nul

REM Start daemon in background
echo ⚙️ Starting daemon service...
start "Super Squish Daemon" cmd /c "cd supersquish-web && npm run daemon:start"
timeout /t 2 /nobreak >nul

echo.
echo ✅ Services started!
echo.
echo 🌐 Web Interface: http://localhost:3001
echo 🔄 MCP Server: http://localhost:3002
echo ⚙️ Daemon: Running in background
echo.

echo 🧪 Test the services:
echo • Open browser to http://localhost:3001
echo • Should show Super Squish web interface
echo.

echo 🔧 To stop services:
echo • Close the command prompt windows
echo • Or use Task Manager to end processes
echo.

echo 📊 Service Status Check:
echo • Web: curl http://localhost:3001 or browser
echo • MCP: curl http://localhost:3002/health
echo.

echo 🎉 All services should be running now!
echo.

pause













