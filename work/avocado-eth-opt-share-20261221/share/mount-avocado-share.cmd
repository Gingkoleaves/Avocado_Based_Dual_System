@echo off
title Mount Avocado KVM Dual-OS Shared Drive (Z:)
net session >nul 2>&1
if not errorlevel 1 (
    echo [Admin mode] Enabling WebClient HTTP WebDAV (BasicAuthLevel=2) and EnableLinkedConnections=1...
    reg add "HKLM\SYSTEM\CurrentControlSet\Services\WebClient\Parameters" /v BasicAuthLevel /t REG_DWORD /d 2 /f
    reg add "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" /v EnableLinkedConnections /t REG_DWORD /d 1 /f
    sc config WebClient start= auto >nul 2>&1
    net stop WebClient >nul 2>&1
    net start WebClient
    echo.
    echo [NOTE] Admin tokens isolate mapped drives from Explorer until reboot.
    echo        To use Z: RIGHT NOW without rebooting, run this script WITHOUT Admin
    echo        (just double-click it), or run in a normal cmd:
    echo          net use Z: http://10.0.2.2:8080 /persistent:yes
    echo        Explorer UNC path: \\10.0.2.2@8080\DavWWWRoot
    pause
    exit /b 0
)
net use Z: /delete /yes >nul 2>&1
net use Z: http://10.0.2.2:8080 /persistent:yes
if errorlevel 1 (
    echo [ERROR] Failed to map Z:.
    echo         If WebClient is not yet configured, right-click and "Run as administrator" ONCE first,
    echo         then double-click normally. You can also use http://10.0.2.2:8080 in Edge.
    pause
    exit /b 1
)
echo Mounted Z: -^> http://10.0.2.2:8080 (Host /var/lib/osyx/shared)
explorer Z:\
pause
