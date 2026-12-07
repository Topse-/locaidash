@echo off
rem Fake opencode that dies immediately (tests the early-exit path of OpenCode-Server-start.ps1).
echo fake opencode: boom, cannot start 1>&2
exit /b 7