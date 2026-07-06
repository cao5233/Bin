# SoftInstaller — Windows 软件批量安装工具

一个现代化 GUI 工具，扫描本地目录内的安装包，勾选后一键批量静默安装。

---

## 功能

- 📂 选择本地目录，自动扫描 `.exe` / `.msi` / `.zip` 安装包
- ☑️ 勾选/取消勾选任意组合，全选 / 全不选快捷操作
- ▶️ 一键批量静默安装，后台队列执行
- 📊 实时进度条 + 每个包的安装状态（成功 ✅ / 失败 ❌ / 进行中 ⏳）
- 📋 安装日志实时输出，可清空
- ⏹️ 随时中止安装队列
- 支持 `.zip` 内含安装包（自动解压并查找 setup.exe）

---

## 快速运行（不打包）

```bash
# 1. 安装依赖
pip install PyQt6

# 2. 运行
python main.py
```

或直接双击 `run.bat`。

---

## 打包成 .exe

```bash
# 双击 build.bat，或手动执行：
pip install pyinstaller
pyinstaller --onefile --windowed --name SoftInstaller main.py
```

生成文件在 `dist\SoftInstaller.exe`，无需安装，双击即用。

> 如果有图标，将 `assets\icon.ico` 放好后再打包，否则 build.bat 中可去掉 `--icon` 参数。

---

## 使用说明

1. 点击 **浏览目录**，选择放有安装包的文件夹
2. 列表自动列出所有识别到的安装包
3. 勾选要安装的软件（默认全选）
4. 点击 **开始安装**，确认后开始批量静默安装
5. 查看日志区了解每个包的安装结果

---

## 注意事项

- **需要管理员权限**：安装软件通常需要提权。建议右键 → 以管理员身份运行
- **静默参数**：程序自动传递 `/S /silent /VERYSILENT /quiet` 等常见静默参数，但极少数安装程序不支持，届时会弹出安装界面，手动点击即可
- `.zip` 内安装包：程序优先查找名称含 `setup` / `install` 的 exe，如果压缩包结构特殊可能需要手动安装

---

## 项目结构

```
SoftInstaller/
├── main.py          # 主程序（PyQt6 GUI + 安装逻辑）
├── requirements.txt # Python 依赖
├── run.bat          # 快速运行脚本
├── build.bat        # 打包脚本
├── assets/          # 图标等资源（可选）
└── README.md
```
