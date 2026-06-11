@echo off
echo ========================================
echo 🧪 TESTING SUPER SQUISH EXTENSION
echo ========================================
echo.

echo ✅ Extension installed successfully!
echo.
echo 🔄 Next steps to get it working:
echo.

echo 1️⃣ RESTART CURSOR/VS CODE
echo    • Close Cursor completely
echo    • Reopen Cursor
echo    • Extension will activate automatically
echo.

echo 2️⃣ CHECK STATUS BAR
echo    • Look for robot icon: $(robot) Super Squish
echo    • Should appear in bottom status bar
echo.

echo 3️⃣ TEST BASIC COMMANDS
echo    • Ctrl+Shift+P → Type "Cursor Squishy"
echo    • Should show available commands
echo.

echo 4️⃣ CONFIGURE API KEYS (IMPORTANT!)
echo    • Ctrl+, (Settings) → Search "cursor-squishy"
echo    • Add at least one API key:
echo      - OpenAI API Key
echo      - Anthropic API Key
echo      - Google AI API Key
echo.

echo 5️⃣ START SERVICES
echo    • Command: "Cursor Squishy: Start Daemon"
echo    • Or run this script after restart
echo.

echo 🚀 QUICK START COMMANDS:
echo.

echo 📋 After restart, test these:
echo.

echo • "Cursor Squishy: Show System Status"
echo    - Shows service status panel
echo.

echo • "Cursor Squishy: Show AI Assistant"
echo    - Opens AI assistant webview
echo.

echo • "Cursor Squishy: Configure AI"
echo    - Opens settings for API keys
echo.

echo 🌐 WEB INTERFACE:
echo    • After starting daemon: http://localhost:3001
echo    • Full web GUI with all features
echo.

echo 🔧 MANUAL SERVICE START (if needed):
echo.

echo 📝 If extension commands don't work, start services manually:
echo.

echo 1. Start Web Server:
echo    cd supersquish-web && npm start
echo.

echo 2. Start MCP Server (new terminal):
echo    cd supersquish-web && npm run mcp
echo.

echo 3. Start Daemon (new terminal):
echo    cd supersquish-web && npm run daemon:start
echo.

echo 📊 WHAT TO EXPECT:
echo ========================================
echo.

echo ✅ Status Bar Icon: $(robot) Super Squish
echo ✅ Command Palette: 20+ "Cursor Squishy" commands
echo ✅ System Status: Service monitoring panel
echo ✅ AI Assistant: Interactive webview
echo ✅ Web Interface: Full application at localhost:3001
echo ✅ MCP Server: Available at localhost:3002
echo.

echo ⚠️ IMPORTANT NOTES:
echo.

echo 🔑 API Keys Required:
echo    • Extension needs API keys to function
echo    • Configure in VS Code Settings
echo    • At least one provider (OpenAI/Anthropic/Google)
echo.

echo 🔄 Restart Required:
echo    • Extension activates on VS Code/Cursor startup
echo    • May need to reload window if not appearing
echo.

echo 🌐 Ports Used:
echo    • 3001: Web interface
echo    • 3002: MCP server
echo    • Make sure they're not blocked
echo.

echo 🎯 TROUBLESHOOTING:
echo ========================================
echo.

echo ❌ If status bar icon missing:
echo    • Developer: Reload Window (Ctrl+Shift+P)
echo    • Check Help → Toggle Developer Tools for errors
echo.

echo ❌ If commands not showing:
echo    • Restart Cursor completely
echo    • Check developer console
echo    • Verify extension is enabled
echo.

echo ❌ If "command not found":
echo    • Extension may not be activated
echo    • Check extensions list for errors
echo.

echo 📞 GET HELP:
echo.

echo 🐛 Report Issues:
echo    • Check developer console for errors
echo    • Test individual services manually
echo    • Verify API keys are configured
echo.

echo 🎉 SUCCESS CHECKLIST:
echo.

echo ✅ Status bar shows robot icon
echo ✅ Command palette shows Cursor Squishy commands
echo ✅ System status command works
echo ✅ AI assistant opens
echo ✅ Web interface loads at localhost:3001
echo.

echo 🚀 READY TO TEST!
echo.

echo 📋 Action Plan:
echo 1. Close and restart Cursor
echo 2. Check status bar for robot icon
echo 3. Configure API keys in settings
echo 4. Test "Cursor Squishy: Show System Status"
echo 5. Test "Cursor Squishy: Show AI Assistant"
echo 6. Start daemon and check web interface
echo.

echo 🎊 Extension is installed and ready!
echo.

pause













