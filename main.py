"""
SoftInstaller - Windows 软件批量安装工具
作者: Buddy for bin
专家改进版: 搜索过滤、记住目录、导出日志、右键菜单、应用图标
"""

import sys
import os
import subprocess
import zipfile
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QCheckBox, QScrollArea,
    QProgressBar, QTextEdit, QFrame, QSplitter, QMessageBox,
    QLineEdit, QMenu, QFileIconProvider,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QSettings, QFileInfo
from PyQt6.QtGui import QFont, QColor, QPainter, QPen, QBrush, QAction, QIcon

# ─────────────────────────────────────────
#  工具函数
# ─────────────────────────────────────────

SUPPORTED_EXTS = {".exe", ".msi", ".zip"}
EXT_MAP = {".exe": ("EXE", "#3498db"), ".msi": ("MSI", "#9b59b6"), ".zip": ("ZIP", "#e67e22")}


def scan_installers(directory: str) -> list[dict]:
    """扫描目录，返回安装包信息列表"""
    items = []
    p = Path(directory)
    for f in sorted(p.iterdir()):
        if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS:
            items.append({
                "name": f.stem,
                "filename": f.name,
                "path": str(f),
                "ext": f.suffix.lower(),
                "size": f.stat().st_size,
            })
    return items


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 ** 3:
        return f"{size_bytes / 1024 ** 2:.1f} MB"
    else:
        return f"{size_bytes / 1024 ** 3:.2f} GB"


# ─────────────────────────────────────────
#  后台安装线程
# ─────────────────────────────────────────

class InstallWorker(QThread):
    progress = pyqtSignal(int, int)
    item_started = pyqtSignal(str)
    item_done = pyqtSignal(str, bool, str)
    all_done = pyqtSignal()

    def __init__(self, items: list[dict]):
        super().__init__()
        self.items = items
        self._abort = False

    def abort(self):
        self._abort = True

    def run(self):
        total = len(self.items)
        for idx, item in enumerate(self.items):
            if self._abort:
                break
            self.item_started.emit(item["name"])
            self.progress.emit(idx + 1, total)
            ok, msg = self._install(item)
            self.item_done.emit(item["name"], ok, msg)

        self.all_done.emit()

    def _install(self, item: dict) -> tuple[bool, str]:
        ext = item["ext"]
        path = item["path"]
        try:
            if ext == ".zip":
                return self._install_zip(path)
            elif ext == ".msi":
                result = subprocess.run(
                    ["msiexec", "/i", path, "/quiet", "/norestart"],
                    capture_output=True, text=True, timeout=300
                )
                if result.returncode == 0:
                    return True, "安装成功"
                else:
                    return False, f"退出码 {result.returncode}"
            else:  # .exe
                result = subprocess.run(
                    [path, "/S", "/silent", "/quiet", "/SILENT", "/VERYSILENT",
                     "/suppressmsgboxes", "/norestart"],
                    capture_output=True, text=True, timeout=300
                )
                if result.returncode in (0, 1, 3010, 3011):
                    return True, f"安装完成 (退出码 {result.returncode})"
                else:
                    return False, f"退出码 {result.returncode}: {result.stderr[:200]}"
        except subprocess.TimeoutExpired:
            return False, "安装超时（>5 分钟）"
        except PermissionError:
            return False, "权限不足，请以管理员身份运行本程序"
        except Exception as e:
            return False, str(e)

    def _install_zip(self, path: str) -> tuple[bool, str]:
        try:
            tmp = tempfile.mkdtemp(prefix="SoftInstaller_")
            with zipfile.ZipFile(path, "r") as z:
                z.extractall(tmp)

            found = []
            for root, dirs, files in os.walk(tmp):
                for f in files:
                    lf = f.lower()
                    if lf.endswith(".exe") and any(
                        kw in lf for kw in ("setup", "install", "installer")
                    ):
                        found.insert(0, os.path.join(root, f))
                    elif lf.endswith((".exe", ".msi")):
                        found.append(os.path.join(root, f))

            if not found:
                return False, "ZIP 内未找到可执行安装包"

            result = subprocess.run(
                [found[0], "/S", "/silent", "/quiet", "/SILENT", "/VERYSILENT",
                 "/suppressmsgboxes"],
                capture_output=True, text=True, timeout=300
            )
            shutil.rmtree(tmp, ignore_errors=True)
            if result.returncode in (0, 1, 3010):
                return True, f"安装完成 [{Path(found[0]).name}]"
            return False, f"退出码 {result.returncode}"
        except zipfile.BadZipFile:
            return False, "ZIP 文件损坏"
        except Exception as e:
            return False, str(e)


# ─────────────────────────────────────────
#  单个安装包行 Widget
# ─────────────────────────────────────────

STATUS_ICON = {
    "pending":    ("⬜", "#888888"),
    "installing": ("⏳", "#f39c12"),
    "success":    ("✅", "#27ae60"),
    "failed":     ("❌", "#e74c3c"),
    "skipped":    ("⏭️", "#95a5a6"),
}

class InstallerItem(QWidget):
    def __init__(self, info: dict, on_checkbox_changed=None, parent=None):
        super().__init__(parent)
        self.info = info
        self.status = "pending"
        self.hovered = False
        self._on_checkbox_changed = on_checkbox_changed

        # 渐变动画
        self._anim_value = 0.0
        self._anim_target = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._anim_step)

        self._bg_color = "#ffffff"
        self._border_color = "#e8eaed"

        self._build_ui()
        self._update_style()
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    @staticmethod
    def _lerp_color(c1: str, c2: str, t: float) -> str:
        r1, g1, b1 = QColor(c1).red(), QColor(c1).green(), QColor(c1).blue()
        r2, g2, b2 = QColor(c2).red(), QColor(c2).green(), QColor(c2).blue()
        r = int(r1 + (r2 - r1) * t)
        g = int(g1 + (g2 - g1) * t)
        b = int(b1 + (b2 - b1) * t)
        return QColor(r, g, b).name()

    def _anim_step(self):
        diff = self._anim_target - self._anim_value
        if abs(diff) < 0.005:
            self._anim_value = self._anim_target
            self._anim_timer.stop()
        else:
            self._anim_value += diff * 0.18
        self._update_style()

    def _load_icon(self):
        """加载文件图标并显示在 icon_label 上"""
        try:
            provider = QFileIconProvider()
            file_info = QFileInfo(self.info["path"])
            icon = provider.icon(file_info)
            pixmap = icon.pixmap(32, 32)
            self.icon_label.setPixmap(pixmap)
            self.icon_label.setStyleSheet("background: transparent;")
        except Exception:
            color = EXT_MAP.get(self.info["ext"], ("?", "#888"))[1]
            self.icon_label.setText(self.info["ext"].upper())
            self.icon_label.setStyleSheet(
                f"QLabel {{background: {color}22; color: {color}; "
                f"border-radius: 4px; font-size: 10px; font-weight: bold;}}"
            )

    def _on_checkbox_state_changed(self):
        """复选框状态变化时通知父窗口更新计数"""
        self._update_style_immediate()
        if self._on_checkbox_changed:
            self._on_checkbox_changed()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        draw_rect = rect.adjusted(1, 1, -1, -1)
        painter.setBrush(QBrush(QColor(self._bg_color)))
        painter.setPen(QPen(QColor(self._border_color), 1))
        painter.drawRoundedRect(draw_rect, 8, 8)
        painter.end()
        super().paintEvent(event)

    def _build_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(10)

        # 文件图标
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(32, 32)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._load_icon()
        layout.addWidget(self.icon_label)

        self.checkbox = QCheckBox()
        self.checkbox.setChecked(True)
        self.checkbox.setFixedSize(22, 22)
        self.checkbox.stateChanged.connect(self._on_checkbox_state_changed)
        layout.addWidget(self.checkbox)

        color = EXT_MAP.get(self.info["ext"], ("?", "#888"))[1]
        badge_text = EXT_MAP.get(self.info["ext"], ("?", "#888"))[0]
        badge = QLabel(badge_text)
        badge.setFixedSize(36, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"""
            background: transparent; color: {color};
            border: 1px solid {color}66;
            border-radius: 4px; font-size: 11px; font-weight: bold;
        """)
        layout.addWidget(badge)

        name_label = QLabel(self.info["name"])
        name_label.setFont(QFont("Segoe UI", 9))
        name_label.setStyleSheet("color: #1a1a1a; background: transparent;")
        name_label.setMinimumWidth(150)
        layout.addWidget(name_label, stretch=2)

        fname_label = QLabel(self.info["filename"])
        fname_label.setFont(QFont("Segoe UI", 8))
        fname_label.setStyleSheet("color: #888; background: transparent;")
        layout.addWidget(fname_label, stretch=3)

        size_label = QLabel(format_size(self.info["size"]))
        size_label.setFixedWidth(70)
        size_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        size_label.setFont(QFont("Segoe UI", 8))
        size_label.setStyleSheet("color: #aaa; background: transparent;")
        layout.addWidget(size_label)

        self.status_label = QLabel("⬜")
        self.status_label.setFixedWidth(24)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setFont(QFont("Segoe UI", 13))
        self.status_label.setStyleSheet("background: transparent;")
        layout.addWidget(self.status_label)

        for child in self.findChildren(QWidget):
            if child is not self.checkbox:
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def _get_state_colors(self):
        checked = self.checkbox.isChecked()
        if self.status == "installing":
            return "#fff8e1", "#f39c12", "⏳"
        elif self.status == "success":
            return "#f0faf5", "#27ae60", "✅"
        elif self.status == "failed":
            return "#fff5f5", "#e74c3c", "❌"
        elif self.status == "skipped":
            return "#ffffff", "#e8eaed", "⏭️"

        if checked:
            base_bg, base_border, icon = "#e0e7ff", "#6366f1", "✅"
        else:
            base_bg, base_border, icon = "#ffffff", "#e8eaed", "⬜"

        hover_bg = "#f5f7ff" if not checked else "#ced6ff"
        hover_border = "#a5b4fc" if not checked else "#4f46e5"
        return base_bg, base_border, icon, hover_bg, hover_border

    def _update_style(self):
        result = self._get_state_colors()
        base_bg, base_border, icon = result[0], result[1], result[2]
        if self.status == "pending":
            _, _, _, hover_bg, hover_border = result
            if self._anim_value > 0.005:
                self._bg_color = self._lerp_color(base_bg, hover_bg, self._anim_value)
                self._border_color = self._lerp_color(base_border, hover_border, self._anim_value)
            else:
                self._bg_color, self._border_color = base_bg, base_border
        else:
            self._bg_color, self._border_color = base_bg, base_border
        self.status_label.setText(icon)
        self.update()

    def _update_style_immediate(self):
        self._anim_value = 0.0
        self._anim_target = 0.0
        self._anim_timer.stop()
        self._update_style()
        if self.hovered:
            self._anim_target = 1.0
            self._anim_timer.start()

    def set_status(self, status: str):
        self.status = status
        self._anim_value = 0.0
        self._anim_target = 0.0
        self._anim_timer.stop()
        self._update_style()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if not self.checkbox.geometry().contains(event.pos()):
                self.checkbox.setChecked(not self.checkbox.isChecked())
        super().mousePressEvent(event)

    def enterEvent(self, event):
        self.hovered = True
        self._anim_target = 1.0
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self._anim_target = 0.0
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        super().leaveEvent(event)

    def _show_context_menu(self, pos):
        menu = QMenu(self)
        open_act = QAction("📂 打开文件位置", self)
        open_act.triggered.connect(self._open_location)
        menu.addAction(open_act)

        copy_act = QAction("📋 复制文件路径", self)
        copy_act.triggered.connect(self._copy_path)
        menu.addAction(copy_act)

        size_act = QAction(f"📊 文件大小: {format_size(self.info['size'])}", self)
        size_act.setEnabled(False)
        menu.addAction(size_act)

        menu.exec(self.mapToGlobal(pos))

    def _open_location(self):
        folder = os.path.dirname(self.info["path"])
        os.startfile(folder)

    def _copy_path(self):
        QApplication.clipboard().setText(self.info["path"])

    @property
    def is_checked(self) -> bool:
        return self.checkbox.isChecked()


# ─────────────────────────────────────────
#  主窗口
# ─────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SoftInstaller — 软件批量安装工具")
        self.setMinimumSize(800, 600)
        self.resize(960, 700)
        self.installer_items: list[InstallerItem] = []
        self.worker = None
        self._settings = QSettings("SoftInstaller", "Config")

        self._build_ui()
        self._apply_style()
        self._restore_last_dir()

    def _restore_last_dir(self):
        last_dir = self._settings.value("last_directory", "")
        if last_dir and os.path.isdir(last_dir):
            self.dir_input.setText(last_dir)
            self.btn_refresh.setEnabled(True)
            self.refresh_list()

    def _save_last_dir(self, directory: str):
        self._settings.setValue("last_directory", directory)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 顶部标题栏 ──
        header = QWidget()
        header.setFixedHeight(60)
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 0, 20, 0)

        title = QLabel("⚡ SoftInstaller")
        title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        title.setStyleSheet("color: white;")
        header_layout.addWidget(title)

        subtitle = QLabel("选择目录，勾选软件，一键批量安装")
        subtitle.setFont(QFont("Segoe UI", 9))
        subtitle.setStyleSheet("color: rgba(255,255,255,0.7);")
        header_layout.addWidget(subtitle)
        header_layout.addStretch()
        root.addWidget(header)

        # ── 目录选择栏 ──
        dir_bar = QWidget()
        dir_bar.setObjectName("dir_bar")
        dir_bar.setFixedHeight(52)
        dir_layout = QHBoxLayout(dir_bar)
        dir_layout.setContentsMargins(16, 8, 16, 8)
        dir_layout.setSpacing(8)

        dir_icon = QLabel("📂")
        dir_icon.setFont(QFont("Segoe UI", 12))
        dir_layout.addWidget(dir_icon)

        self.dir_input = QLineEdit()
        self.dir_input.setPlaceholderText("选择包含安装包的目录...")
        self.dir_input.setReadOnly(True)
        self.dir_input.setStyleSheet("""
            QLineEdit {
                border: 1px solid #dde3ef;
                border-radius: 6px;
                padding: 4px 8px;
                background: white;
                color: #333;
                font-size: 13px;
            }
        """)
        dir_layout.addWidget(self.dir_input, stretch=1)

        self.btn_browse = QPushButton("浏览目录")
        self.btn_browse.setObjectName("btn_primary")
        self.btn_browse.setFixedHeight(34)
        self.btn_browse.clicked.connect(self.on_browse)
        dir_layout.addWidget(self.btn_browse)

        self.btn_refresh = QPushButton("🔄 刷新")
        self.btn_refresh.setObjectName("btn_secondary")
        self.btn_refresh.setFixedHeight(34)
        self.btn_refresh.clicked.connect(self.refresh_list)
        self.btn_refresh.setEnabled(False)
        dir_layout.addWidget(self.btn_refresh)

        root.addWidget(dir_bar)

        # ── 搜索栏 ──
        search_bar = QWidget()
        search_bar.setFixedHeight(36)
        search_bar.setObjectName("search_bar")
        search_layout = QHBoxLayout(search_bar)
        search_layout.setContentsMargins(16, 4, 16, 4)
        search_layout.setSpacing(6)

        search_icon = QLabel("🔍")
        search_icon.setFont(QFont("Segoe UI", 10))
        search_layout.addWidget(search_icon)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索安装包名称...")
        self.search_input.setStyleSheet("""
            QLineEdit {
                border: 1px solid #dde3ef;
                border-radius: 6px;
                padding: 4px 8px;
                background: white;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #6366f1;
            }
        """)
        self.search_input.textChanged.connect(self._filter_list)
        search_layout.addWidget(self.search_input, stretch=1)

        self.lbl_match_count = QLabel("")
        self.lbl_match_count.setFont(QFont("Segoe UI", 8))
        self.lbl_match_count.setStyleSheet("color: #aaa;")
        self.lbl_match_count.setFixedWidth(80)
        search_layout.addWidget(self.lbl_match_count)

        root.addWidget(search_bar)

        # ── 分割器：列表 + 日志 ──
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(6)

        # 安装包列表区
        list_container = QWidget()
        list_container.setObjectName("list_container")
        list_vbox = QVBoxLayout(list_container)
        list_vbox.setContentsMargins(16, 6, 16, 0)
        list_vbox.setSpacing(4)

        # 列表工具栏
        list_toolbar = QHBoxLayout()
        list_toolbar.setSpacing(6)
        self.lbl_count = QLabel("未加载任何安装包")
        self.lbl_count.setFont(QFont("Segoe UI", 9))
        self.lbl_count.setStyleSheet("color: #888;")
        list_toolbar.addWidget(self.lbl_count)

        # 选中计数
        self.lbl_selected = QLabel("")
        self.lbl_selected.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.lbl_selected.setStyleSheet("color: #6366f1;")
        list_toolbar.addWidget(self.lbl_selected)

        list_toolbar.addStretch()

        btn_all = QPushButton("全选")
        btn_all.setObjectName("btn_link")
        btn_all.clicked.connect(lambda: self.select_all(True))
        btn_none = QPushButton("全不选")
        btn_none.setObjectName("btn_link")
        btn_none.clicked.connect(lambda: self.select_all(False))
        list_toolbar.addWidget(btn_all)
        list_toolbar.addWidget(btn_none)
        list_vbox.addLayout(list_toolbar)

        # 滚动区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        self.list_widget = QWidget()
        self.list_widget.setObjectName("list_widget")
        self.list_layout = QVBoxLayout(self.list_widget)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(4)
        self.list_layout.addStretch()

        scroll.setWidget(self.list_widget)
        list_vbox.addWidget(scroll)

        # 底部操作栏
        action_bar = QWidget()
        action_bar.setObjectName("action_bar")
        action_bar.setFixedHeight(54)
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 8, 0, 0)
        action_layout.setSpacing(8)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.hide()
        list_vbox.addWidget(self.progress_bar)

        self.lbl_status = QLabel("就绪")
        self.lbl_status.setFont(QFont("Segoe UI", 9))
        self.lbl_status.setStyleSheet("color: #888;")
        action_layout.addWidget(self.lbl_status)
        action_layout.addStretch()

        self.btn_install = QPushButton("▶  开始安装")
        self.btn_install.setObjectName("btn_install")
        self.btn_install.setFixedSize(140, 38)
        self.btn_install.clicked.connect(self.on_install)
        self.btn_install.setEnabled(False)
        action_layout.addWidget(self.btn_install)

        self.btn_abort = QPushButton("⏹  停止")
        self.btn_abort.setObjectName("btn_abort")
        self.btn_abort.setFixedSize(90, 38)
        self.btn_abort.clicked.connect(self.on_abort)
        self.btn_abort.hide()
        action_layout.addWidget(self.btn_abort)

        list_vbox.addWidget(action_bar)

        # 日志区
        log_container = QWidget()
        log_vbox = QVBoxLayout(log_container)
        log_vbox.setContentsMargins(16, 8, 16, 12)
        log_vbox.setSpacing(4)

        log_header = QHBoxLayout()
        log_title = QLabel("📋 安装日志")
        log_title.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        log_title.setStyleSheet("color: #555;")
        log_header.addWidget(log_title)
        log_header.addStretch()

        self.btn_export_log = QPushButton("导出")
        self.btn_export_log.setObjectName("btn_link")
        self.btn_export_log.clicked.connect(self.export_log)
        log_header.addWidget(self.btn_export_log)

        btn_clear_log = QPushButton("清空")
        btn_clear_log.setObjectName("btn_link")
        btn_clear_log.clicked.connect(self.clear_log)
        log_header.addWidget(btn_clear_log)
        log_vbox.addLayout(log_header)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFont(QFont("Consolas", 9))
        self.log_text.setStyleSheet("""
            QTextEdit {
                background: #1e1e2e;
                color: #cdd6f4;
                border: none;
                border-radius: 8px;
                padding: 8px;
            }
        """)
        log_vbox.addWidget(self.log_text)

        splitter.addWidget(list_container)
        splitter.addWidget(log_container)
        splitter.setSizes([420, 160])

        root.addWidget(splitter, stretch=1)

    def _apply_style(self):
        self.setStyleSheet("""
            QMainWindow { background: #f4f6fb; }

            #header {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4f46e5, stop:1 #7c3aed
                );
            }

            #dir_bar {
                background: #eef0f7;
                border-bottom: 1px solid #dde3ef;
            }

            #search_bar {
                background: #eef0f7;
                border-bottom: 1px solid #dde3ef;
            }

            #list_container { background: #f4f6fb; }
            #list_widget { background: transparent; }

            QPushButton#btn_primary {
                background: #4f46e5; color: white;
                border: none; border-radius: 6px;
                padding: 0 14px; font-size: 13px; font-family: "Segoe UI";
            }
            QPushButton#btn_primary:hover { background: #4338ca; }
            QPushButton#btn_primary:pressed { background: #3730a3; }

            QPushButton#btn_secondary {
                background: white; color: #555;
                border: 1px solid #dde3ef; border-radius: 6px;
                padding: 0 14px; font-size: 13px; font-family: "Segoe UI";
            }
            QPushButton#btn_secondary:hover { background: #f0f0ff; }
            QPushButton#btn_secondary:disabled { color: #bbb; }

            QPushButton#btn_install {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #22c55e, stop:1 #16a34a);
                color: white; border: none; border-radius: 8px;
                font-size: 14px; font-weight: bold; font-family: "Segoe UI";
            }
            QPushButton#btn_install:hover {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #16a34a, stop:1 #15803d);
            }
            QPushButton#btn_install:disabled { background: #ccc; }

            QPushButton#btn_abort {
                background: #ef4444; color: white;
                border: none; border-radius: 8px;
                font-size: 13px; font-family: "Segoe UI";
            }
            QPushButton#btn_abort:hover { background: #dc2626; }

            QPushButton#btn_link {
                background: transparent; color: #6366f1;
                border: none; font-size: 12px; font-family: "Segoe UI";
            }
            QPushButton#btn_link:hover { color: #4f46e5; }

            QProgressBar {
                background: #e2e8f0; border-radius: 3px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #6366f1, stop:1 #8b5cf6);
                border-radius: 3px;
            }
            QSplitter::handle { background: #e2e8f0; }
        """)

    # ── 搜索过滤 ──

    def _filter_list(self, text: str):
        keyword = text.strip().lower()
        visible_count = 0
        for item in self.installer_items:
            name = item.info["name"].lower()
            filename = item.info["filename"].lower()
            match = (not keyword) or (keyword in name) or (keyword in filename)
            item.setVisible(match)
            if match:
                visible_count += 1
        total = len(self.installer_items)
        if keyword:
            self.lbl_match_count.setText(f"{visible_count}/{total} 匹配")
        else:
            self.lbl_match_count.setText("")
        self._update_selected_count()

    # ── 事件处理 ──

    def on_browse(self):
        last_dir = self._settings.value("last_directory", "")
        start_dir = last_dir if (last_dir and os.path.isdir(last_dir)) else ""
        d = QFileDialog.getExistingDirectory(
            self, "选择包含安装包的目录", start_dir,
            QFileDialog.Option.ShowDirsOnly
        )
        if d:
            self.dir_input.setText(d)
            self._save_last_dir(d)
            self.btn_refresh.setEnabled(True)
            self.refresh_list()

    def refresh_list(self):
        d = self.dir_input.text()
        if not d or not os.path.isdir(d):
            return
        items = scan_installers(d)
        self._clear_list()
        if not items:
            self.lbl_count.setText("该目录内未找到安装包 (.exe / .msi / .zip)")
            self.btn_install.setEnabled(False)
        else:
            for item in items:
                w = InstallerItem(item, on_checkbox_changed=self._update_selected_count)
                self.installer_items.append(w)
                self.list_layout.insertWidget(self.list_layout.count() - 1, w)
            self.lbl_count.setText(f"找到 {len(items)} 个安装包")
            self.btn_install.setEnabled(True)
            self._update_selected_count()
        self.log(f"扫描完成：{d}，共找到 {len(items)} 个安装包")
        self._filter_list(self.search_input.text())

    def _clear_list(self):
        for item in self.installer_items:
            item.setParent(None)
            item.deleteLater()
        self.installer_items.clear()

    def _update_selected_count(self):
        """更新选中计数显示"""
        total = sum(1 for item in self.installer_items if item.isVisible())
        checked = sum(1 for item in self.installer_items if item.is_checked and item.isVisible())
        if checked > 0:
            self.lbl_selected.setText(f"已选中 {checked} 个")
        else:
            self.lbl_selected.setText("")

    def select_all(self, checked: bool):
        for item in self.installer_items:
            if item.isVisible():
                item.checkbox.setChecked(checked)
        self._update_selected_count()

    def on_install(self):
        selected = [item for item in self.installer_items if item.is_checked and item.isVisible()]
        if not selected:
            QMessageBox.information(self, "提示", "请至少勾选一个安装包")
            return

        reply = QMessageBox.question(
            self, "确认安装",
            f"即将静默安装 {len(selected)} 个软件包。\n"
            "注意：部分安装程序可能不支持完全静默安装，届时会弹出交互界面。\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        for item in self.installer_items:
            if item.is_checked and item.isVisible():
                item.set_status("pending")
            else:
                item.set_status("skipped")

        self.btn_install.setEnabled(False)
        self.btn_browse.setEnabled(False)
        self.btn_abort.show()
        self.progress_bar.setValue(0)
        self.progress_bar.setRange(0, len(selected))
        self.progress_bar.show()

        self._item_map = {item.info["name"]: item for item in self.installer_items}

        self.worker = InstallWorker([item.info for item in selected])
        self.worker.item_started.connect(self.on_item_started)
        self.worker.item_done.connect(self.on_item_done)
        self.worker.progress.connect(self.on_progress)
        self.worker.all_done.connect(self.on_all_done)
        self.worker.start()
        self.log(f"── 开始安装 {len(selected)} 个软件包 ──")

    def on_item_started(self, name: str):
        if name in self._item_map:
            self._item_map[name].set_status("installing")
        self.lbl_status.setText(f"正在安装：{name}")
        self.log(f"▶  {name}  安装中...")

    def on_item_done(self, name: str, success: bool, msg: str):
        if name in self._item_map:
            self._item_map[name].set_status("success" if success else "failed")
        icon = "✅" if success else "❌"
        color = "#27ae60" if success else "#e74c3c"
        self.log(f'{icon} <span style="color:{color}">{name}</span> — {msg}')

    def on_progress(self, current: int, total: int):
        self.progress_bar.setValue(current)

    def on_all_done(self):
        success = sum(1 for i in self.installer_items if i.status == "success")
        failed = sum(1 for i in self.installer_items if i.status == "failed")
        self.lbl_status.setText(f"安装完成：{success} 成功 / {failed} 失败")
        self.log(f"── 全部完成：{success} 成功，{failed} 失败 ──")
        self.btn_install.setEnabled(True)
        self.btn_browse.setEnabled(True)
        self.btn_abort.hide()
        self.progress_bar.hide()
        self.worker = None

    def on_abort(self):
        if self.worker:
            self.worker.abort()
            self.log("⏹  用户中止安装")

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出安装日志", "SoftInstaller_Log.txt",
            "文本文件 (*.txt);;所有文件 (*)"
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.log_text.toPlainText())
                QMessageBox.information(self, "导出成功", f"日志已导出到：\n{path}")
                self.log(f"📄 日志已导出：{path}")
            except Exception as e:
                QMessageBox.warning(self, "导出失败", str(e))

    def log(self, msg: str):
        self.log_text.append(msg)
        self.log_text.ensureCursorVisible()

    def clear_log(self):
        self.log_text.clear()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            reply = QMessageBox.question(
                self, "确认退出",
                "安装正在进行中，确定要退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.worker.abort()
                self.worker.wait(3000)
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()


# ─────────────────────────────────────────
#  入口
# ─────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 9))
    app.setStyle("Fusion")

    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
