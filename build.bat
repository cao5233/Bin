@echo off
chcp 65001 >nul
echo ============================
echo  SoftInstaller 打包脚本
echo ============================
echo.

:: 检查 Python
where python >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+
    pause
    exit /b 1
)

:: 安装依赖
echo [1/3] 安装依赖...
pip install -r requirements.txt --quiet

:: 清理旧构建
echo [2/3] 清理旧构建...
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build
if exist SoftInstaller.spec del /f SoftInstaller.spec

:: 打包
echo [3/3] 打包中（约 1-2 分钟）...
pyinstaller --onefile ^
    --windowed ^
    --name "SoftInstaller" ^
    --icon "assets\icon.ico" ^
    main.py

if errorlevel 1 (
    echo.
    echo [错误] 打包失败，请检查错误信息
    pause
    exit /b 1
)

echo.
echo ============================
echo  打包成功！
echo  输出：dist\SoftInstaller.exe
echo ============================
pause
