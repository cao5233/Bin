@echo off
chcp 65001 >nul
echo 正在安装依赖并启动 SoftInstaller...
pip install PyQt6 -q
python main.py
