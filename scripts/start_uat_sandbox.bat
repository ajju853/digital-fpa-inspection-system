@echo off
rem UAT SANDBOX launcher wrapper (isolated DB, never backend\fpa.db)
powershell -ExecutionPolicy Bypass -File "%~dp0start_uat_sandbox.ps1" %*
