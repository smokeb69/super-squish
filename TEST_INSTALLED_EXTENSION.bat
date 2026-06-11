@echo off
echo ========================================
echo 🧪 TESTING SUPER SQUISH EXTENSION
echo ========================================
echo.

echo 📋 This script helps you test the installed Super Squish extension.
echo.

echo 🔍 Extension should be installed and visible in VS Code/Cursor.
echo.

echo 📝 Testing Checklist:
echo.

echo ✅ 1. Open VS Code/Cursor
echo    - Look for "Super Squish - Complete AI Testing Suite" in extensions
echo    - Should be version 3.0.0
echo.

echo ✅ 2. Check Status Bar
echo    - Look for robot icon: $(robot) Super Squish
echo    - Click it for system status
echo.

echo ✅ 3. Test Commands (Ctrl+Shift+P)
echo    - "Cursor Squishy: Show System Status"
echo    - Should show service status panel
echo.

echo ✅ 4. Configure API Keys
echo    - Settings → search "cursor-squishy"
echo    - Add OpenAI, Anthropic, or Google API keys
echo.

echo ✅ 5. Test AI Assistant
echo    - Command: "Cursor Squishy: Show AI Assistant"
echo    - Should open webview with assistant interface
echo.

echo ✅ 6. Test Services (after API config)
echo    - Command: "Cursor Squishy: Start Daemon"
echo    - Check: http://localhost:3001
echo    - Should show full web interface
echo.

echo ✅ 7. Test AI Features
echo    - Select code in editor
echo    - Right-click → "Cursor Squishy: Generate Test"
echo    - Should generate AI-powered tests
echo.

echo 🔧 Troubleshooting:
echo.

echo ❌ If extension not found:
echo    - Check if it installed correctly
echo    - Try: Reload Window (Ctrl+Shift+P)
echo    - Check extensions for errors
echo.

echo ❌ If commands not working:
echo    - Check developer console (Help → Toggle Developer Tools)
echo    - Look for extension errors
echo.

echo ❌ If web interface not loading:
echo    - Check if daemon is running
echo    - Try: "Cursor Squishy: Start Daemon"
echo    - Check firewall/antivirus
echo.

echo 📚 Resources:
echo    • Extension file: cursor-squishy-3.0.0.vsix
echo    • Web interface: http://localhost:3001
echo    • MCP server: http://localhost:3002
echo    • Documentation: README.md
echo.

echo 🎯 Next Steps:
echo 1. Install extension manually (see instructions above)
echo 2. Restart VS Code/Cursor
echo 3. Configure API keys
echo 4. Test all features
echo 5. Report any issues
echo.

echo 🚀 Ready to test? Follow the checklist above!
echo.

pause













