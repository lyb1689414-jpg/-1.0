@echo off
chcp 65001 >nul
title 币安合约网格交易系统

cd /d "%~dp0"

echo.
echo ╔══════════════════════════════════╗
echo ║   币安合约网格交易系统 v1.0      ║
echo ╚══════════════════════════════════╝
echo.

REM 检查 Python 是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.9+
    echo 下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/3] 检查依赖...
pip install -r backend\requirements.txt -q

echo [2/3] 初始化...
if not exist "backend\data" mkdir backend\data

echo [3/3] 启动服务...
echo.
echo   ✓ 服务已启动！
echo   ✓ 打开浏览器访问: http://127.0.0.1:8000
echo   ✓ 按 Ctrl+C 停止服务
echo.

cd backend
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload

pause
