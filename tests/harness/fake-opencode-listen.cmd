@echo off
rem Fake opencode that listens (for testing OpenCode-Server-start.ps1). Name contains "opencode" on purpose.
py -3 "%~dp0fake-opencode-listen.py" %*