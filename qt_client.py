import os
import sys
from typing import Dict, List, Optional

from PySide6.QtCore import Slot, Qt, QStringListModel
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QIcon, QFont, QBrush, QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QCompleter,
    QFileDialog,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import logging
import signal
import time
import threading
from config import compile_code_patterns, ensure_config_file, save_config, setup_logging
from db import Database
from email_worker import EmailPoller, read_accounts


class ConfigDialog(QDialog):
    def __init__(self, config: Dict[str, object], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("配置")
        self._config = dict(config)
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.poll_spin = QSpinBox()
        self.poll_spin.setRange(3, 3600)
        self.poll_spin.setValue(int(self._config.get("poll_interval_sec", 15)))
        form.addRow("轮询间隔(秒):", self.poll_spin)

        self.init_limit = QSpinBox()
        self.init_limit.setRange(0, 50000)
        self.init_limit.setValue(int(self._config.get("initial_fetch_limit", 200)))
        form.addRow("首次拉取条数(0不限):", self.init_limit)

        self.mode_box = QComboBox()
        self.mode_box.addItems(["all", "unseen"])
        self.mode_box.setCurrentText(str(self._config.get("initial_fetch_mode", "all")))
        form.addRow("首次拉取模式:", self.mode_box)

        self.patterns_edit = QLineEdit(
            ";".join([str(p) for p in self._config.get("code_patterns", [])])
        )
        form.addRow("验证码正则(分号分隔):", self.patterns_edit)

        # 代理设置
        proxy = self._config.get("proxy", {})
        self.proxy_enable = QCheckBox("启用代理")
        self.proxy_enable.setChecked(bool(proxy.get("enabled", False)))
        self.proxy_type = QComboBox(); self.proxy_type.addItems(["socks5", "socks4", "http"])
        self.proxy_type.setCurrentText(str(proxy.get("type", "socks5")))
        self.proxy_host = QLineEdit(str(proxy.get("host", "127.0.0.1")))
        self.proxy_port = QSpinBox(); self.proxy_port.setRange(1, 65535); self.proxy_port.setValue(int(proxy.get("port", 1080)))
        self.proxy_user = QLineEdit(str(proxy.get("username", "")))
        self.proxy_pass = QLineEdit(str(proxy.get("password", ""))); self.proxy_pass.setEchoMode(QLineEdit.Password)
        form.addRow("代理:", self.proxy_enable)
        proxy_row1 = QHBoxLayout(); proxy_row1.addWidget(QLabel("类型:")); proxy_row1.addWidget(self.proxy_type); proxy_row1.addSpacing(8); proxy_row1.addWidget(QLabel("主机:")); proxy_row1.addWidget(self.proxy_host); proxy_row1.addSpacing(8); proxy_row1.addWidget(QLabel("端口:")); proxy_row1.addWidget(self.proxy_port)
        proxy_row1_w = QWidget(); proxy_row1_w.setLayout(proxy_row1)
        form.addRow("代理主机:", proxy_row1_w)
        proxy_row2 = QHBoxLayout(); proxy_row2.addWidget(QLabel("用户名:")); proxy_row2.addWidget(self.proxy_user); proxy_row2.addSpacing(8); proxy_row2.addWidget(QLabel("密码:")); proxy_row2.addWidget(self.proxy_pass)
        proxy_row2_w = QWidget(); proxy_row2_w.setLayout(proxy_row2)
        form.addRow("认证:", proxy_row2_w)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_config(self) -> Dict[str, object]:
        cfg = dict(self._config)
        cfg["poll_interval_sec"] = int(self.poll_spin.value())
        cfg["initial_fetch_limit"] = int(self.init_limit.value())
        cfg["initial_fetch_mode"] = self.mode_box.currentText()
        cfg["code_patterns"] = [s for s in self.patterns_edit.text().split(";") if s.strip()]
        cfg["proxy"] = {
            "enabled": bool(self.proxy_enable.isChecked()),
            "type": self.proxy_type.currentText(),
            "host": self.proxy_host.text().strip(),
            "port": int(self.proxy_port.value()),
            "username": self.proxy_user.text().strip(),
            "password": self.proxy_pass.text(),
        }
        return cfg


class DetailDialog(QDialog):
    def __init__(self, record: Dict[str, Optional[str]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("邮件详情")
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.account_label = QLabel(record.get("account_username") or "")
        self.copy_account_btn = QPushButton("复制账号")
        self.copy_account_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.account_label.text()))
        account_row = QHBoxLayout()
        account_row.addWidget(self.account_label)
        account_row.addWidget(self.copy_account_btn)
        account_row.addStretch(1)
        account_widget = QWidget()
        account_widget.setLayout(account_row)
        form.addRow("账号:", account_widget)

        form.addRow("时间:", QLabel(record.get("date") or ""))
        form.addRow("发件人:", QLabel(record.get("sender") or ""))
        form.addRow("收件人:", QLabel(record.get("recipient") or ""))
        form.addRow("主题:", QLabel(record.get("subject") or ""))
        form.addRow("验证码:", QLabel(record.get("code") or ""))

        body_title = QLabel("正文：")
        body_title.setStyleSheet("font-weight: bold")
        body = QLabel(record.get("body_full") or record.get("body_snippet") or "")
        body.setWordWrap(True)

        layout.addLayout(form)
        layout.addWidget(body_title)
        layout.addWidget(body, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class ImportDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("导入账号")
        self._saved_path: Optional[str] = None
        self._rows: List[Dict[str, str]] = []
        layout = QVBoxLayout(self)

        # 顶部参数行：分隔符、邮箱列、密码列、host、批次、输出格式
        param_row = QHBoxLayout()
        self.sep_edit = QLineEdit(":")
        self.sep_edit.setFixedWidth(60)
        self.username_idx = QSpinBox(); self.username_idx.setRange(1, 50); self.username_idx.setValue(3)
        self.password_idx = QSpinBox(); self.password_idx.setRange(1, 50); self.password_idx.setValue(4)
        self.host_edit = QLineEdit("imap.firstmail.ltd"); self.host_edit.setFixedWidth(200)
        self.batch_edit = QLineEdit("batch1"); self.batch_edit.setFixedWidth(160)
        self.output_format_edit = QLineEdit("username,password,host"); self.output_format_edit.setFixedWidth(220)
        param_row.addWidget(QLabel("分隔符:")); param_row.addWidget(self.sep_edit)
        param_row.addSpacing(8)
        param_row.addWidget(QLabel("邮箱列(1基):")); param_row.addWidget(self.username_idx)
        param_row.addSpacing(8)
        param_row.addWidget(QLabel("密码列(1基):")); param_row.addWidget(self.password_idx)
        param_row.addSpacing(8)
        param_row.addWidget(QLabel("默认host:")); param_row.addWidget(self.host_edit)
        param_row.addSpacing(8)
        param_row.addWidget(QLabel("批次标志:")); param_row.addWidget(self.batch_edit)
        param_row.addSpacing(8)
        param_row.addWidget(QLabel("输出格式:")); param_row.addWidget(self.output_format_edit)
        layout.addLayout(param_row)
        # 输出格式说明
        fmt_help = QLabel("输出格式用于保存CSV列顺序，使用逗号分隔字段名，例如: username,password,host")
        fmt_help.setStyleSheet("color: #666666; font-size: 12px")
        layout.addWidget(fmt_help)

        # 文本域：纯文本，尽量撑满
        self.text_edit = QTextEdit()
        self.text_edit.setAcceptRichText(False)
        self.text_edit.setPlaceholderText("将账号文本粘贴到此处…\n例如: a:b:邮箱:密码:……  仅需指定分隔符与列序号")
        self.text_edit.setMinimumHeight(360)
        self.text_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.text_edit, 2)

        # 预览与从文件导入按钮
        btns_row = QHBoxLayout()
        self.preview_btn = QPushButton("预览")
        self.preview_btn.clicked.connect(self._on_preview)
        self.load_btn = QPushButton("从文件…")
        self.load_btn.clicked.connect(self._on_load_file)
        btns_row.addWidget(self.preview_btn)
        btns_row.addWidget(self.load_btn)
        btns_row.addStretch(1)
        layout.addLayout(btns_row)

        # 预览表，列根据输出格式动态设置
        self.preview_table = QTableWidget(0, 3)
        self.preview_table.setHorizontalHeaderLabels(["username", "password", "host"])
        layout.addWidget(self.preview_table, 1)

        # 分页控件（导入预览）
        imp_paging = QHBoxLayout()
        self.imp_page_info = QLabel("0 条 | 0/0 页")
        self.imp_page_size = QSpinBox(); self.imp_page_size.setRange(10, 5000); self.imp_page_size.setValue(50)
        self.imp_prev = QPushButton("上一页")
        self.imp_next = QPushButton("下一页")
        self.imp_prev.clicked.connect(self._imp_goto_prev)
        self.imp_next.clicked.connect(self._imp_goto_next)
        self.imp_page_size.valueChanged.connect(self._imp_page_size_changed)
        self._imp_offset = 0
        imp_paging.addWidget(self.imp_page_info)
        imp_paging.addStretch(1)
        imp_paging.addWidget(QLabel("每页:"))
        imp_paging.addWidget(self.imp_page_size)
        imp_paging.addWidget(self.imp_prev)
        imp_paging.addWidget(self.imp_next)
        layout.addLayout(imp_paging)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _parse_lines(self) -> List[Dict[str, str]]:
        raw = self.text_edit.toPlainText().splitlines()
        rows: List[Dict[str, str]] = []
        host = self.host_edit.text().strip()
        sep = self.sep_edit.text()
        uidx = max(1, int(self.username_idx.value())) - 1
        pidx = max(1, int(self.password_idx.value())) - 1
        for line in raw:
            if not line.strip():
                continue
            parts = line.strip().split(sep)
            if len(parts) <= max(uidx, pidx):
                continue
            username = parts[uidx].strip()
            password = parts[pidx].strip()
            if '@' not in username:
                continue
            rows.append({"username": username, "password": password, "host": host})
        return rows

    def _on_preview(self) -> None:
        rows = self._parse_lines()
        self._rows = rows
        self._imp_offset = 0
        self._update_preview_from_rows()

    def _on_save(self) -> None:
        if not self._rows:
            self._rows = self._parse_lines()
        if not self._rows:
            QMessageBox.information(self, "导入", "没有可保存的记录")
            return
        base_dir = os.path.dirname(os.path.abspath(__file__))
        import datetime as dt
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        batch = self.batch_edit.text().strip() or "batch"
        safe_batch = "".join([c for c in batch if c.isalnum() or c in ('-', '_')])
        filename = f"account-{ts}-{safe_batch}.csv"
        path = os.path.join(base_dir, filename)
        try:
            import csv
            with open(path, 'w', encoding='utf-8', newline='') as f:
                writer = csv.writer(f)
                tokens = [t.strip() for t in self.output_format_edit.text().split(',') if t.strip()]
                if not tokens:
                    tokens = ["username", "password", "host"]
                writer.writerow(tokens)
                for rec in self._rows:
                    writer.writerow([rec.get(key, "") for key in tokens])
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self._saved_path = path
        QMessageBox.information(self, "导入", f"已保存: {path}\n可继续预览或点击取消关闭窗口。")

    def get_result(self) -> Optional[str]:
        return self._saved_path

    def _on_load_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "选择账号CSV", os.path.dirname(os.path.abspath(__file__)), "CSV Files (*.csv);;All Files (*)")
        if not file_path:
            return
        rows: List[Dict[str, str]] = []
        try:
            import csv
            with open(file_path, 'r', encoding='utf-8', newline='') as f:
                # 先尝试按表头读取
                reader = csv.DictReader(f)
                if reader.fieldnames and set([c.lower() for c in reader.fieldnames]) >= {"username", "password", "host"}:
                    for row in reader:
                        u = row.get("username") or row.get("Username") or row.get("USER")
                        p = row.get("password") or row.get("Password") or row.get("PASS")
                        h = row.get("host") or row.get("Host") or row.get("HOST") or self.host_edit.text().strip()
                        if u and p and '@' in u:
                            rows.append({"username": u.strip(), "password": p.strip(), "host": h.strip()})
                else:
                    # 无表头时，按分隔符及列序解析
                    f.seek(0)
                    sep = self.sep_edit.text()
                    uidx = max(1, int(self.username_idx.value())) - 1
                    pidx = max(1, int(self.password_idx.value())) - 1
                    host = self.host_edit.text().strip()
                    for line in f:
                        if not line.strip():
                            continue
                        parts = line.strip().split(sep)
                        if len(parts) <= max(uidx, pidx):
                            continue
                        u = parts[uidx].strip(); p = parts[pidx].strip()
                        if '@' in u:
                            rows.append({"username": u, "password": p, "host": host})
        except Exception as exc:
            QMessageBox.critical(self, "导入", f"读取文件失败: {exc}")
            return
        # 直接使用读取的行更新预览
        self._rows = rows
        self._imp_offset = 0
        self.text_edit.clear()
        self._update_preview_from_rows()

    def _update_preview_from_rows(self) -> None:
        tokens = [t.strip() for t in self.output_format_edit.text().split(',') if t.strip()]
        if not tokens:
            tokens = ["username", "password", "host"]
        self.preview_table.setColumnCount(len(tokens))
        self.preview_table.setHorizontalHeaderLabels(tokens)
        total = len(self._rows)
        size = max(1, int(self.imp_page_size.value()))
        max_offset = 0 if total == 0 else ((total - 1) // size) * size
        start = max(0, min(self._imp_offset, max_offset))
        subset = self._rows[start:start + size]
        self.preview_table.setRowCount(0)
        for rec in subset:
            r = self.preview_table.rowCount()
            self.preview_table.insertRow(r)
            for c, key in enumerate(tokens):
                self.preview_table.setItem(r, c, QTableWidgetItem(rec.get(key, "")))
        total_pages = (total + size - 1) // size if total > 0 else 0
        current_page = (start // size + 1) if total_pages > 0 else 0
        self.imp_page_info.setText(f"{total} 条 | {current_page}/{total_pages} 页")

    def _imp_goto_prev(self) -> None:
        size = int(self.imp_page_size.value())
        self._imp_offset = max(0, self._imp_offset - size)
        self._update_preview_from_rows()

    def _imp_goto_next(self) -> None:
        size = int(self.imp_page_size.value())
        self._imp_offset = self._imp_offset + size
        self._update_preview_from_rows()

    def _imp_page_size_changed(self, _v: int) -> None:
        self._imp_offset = 0
        self._update_preview_from_rows()

class MainWindow(QMainWindow):
    def __init__(self, db: Database, accounts_csv_path: str, config_path: str) -> None:
        super().__init__()
        self._db = db
        self._accounts_csv = accounts_csv_path
        self._config_path = config_path
        self._config = ensure_config_file(self._config_path)
        # 初始化日志
        try:
            setup_logging(self._config)
            logging.info("应用启动，载入配置并初始化 UI")
        except Exception:
            pass

        self.setWindowTitle("邮件验证码助手")
        self.resize(1100, 680)
        try:
            icon_path = os.path.join(os.path.dirname(__file__), 'app.png')
            if os.path.exists(icon_path):
                self.setWindowIcon(QIcon(icon_path))
        except Exception:
            pass

        # 启动时允许选择账号文件
        self._prompt_accounts_file_on_start()
        self._init_ui()
        # 缓冲新邮件，避免大量 UI 逐条插入造成卡顿
        self._pending_new_emails: List[Dict[str, Optional[str]]] = []
        self._new_flush_timer = QTimer(self)
        self._new_flush_timer.setSingleShot(True)
        self._new_flush_timer.timeout.connect(self._flush_new_emails)
        # UI 心跳监控：检测主线程是否长时间阻塞
        self._ui_watchdog = QTimer(self)
        self._ui_watchdog.setInterval(500)
        self._ui_watchdog.timeout.connect(self._on_ui_watchdog_tick)
        self._ui_watchdog_last = time.perf_counter()
        self._ui_watchdog.start()
        self._init_worker()
        self._load_initial_data()

    def _init_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        top_bar = QVBoxLayout()
        row1 = QHBoxLayout()
        row2 = QHBoxLayout()

        self.account_filter = QComboBox()
        self.account_filter.setEditable(True)
        # 构建账号选择列表
        self.account_filter.addItem("全部账号", userData=None)
        accounts_list = [username for username, _password, _host in read_accounts(self._accounts_csv)]
        for username in accounts_list:
            self.account_filter.addItem(username, userData=username)
        self.account_filter.currentIndexChanged.connect(self._on_account_changed)
        # 配置模糊（子序列）搜索的补全器
        self._all_account_names = accounts_list
        self._accounts_completer_model = QStringListModel(self._all_account_names)
        self._accounts_completer = QCompleter(self._accounts_completer_model, self.account_filter)
        self._accounts_completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._accounts_completer.setCompletionMode(QCompleter.PopupCompletion)
        self.account_filter.setCompleter(self._accounts_completer)
        if self.account_filter.lineEdit():
            self.account_filter.lineEdit().textEdited.connect(self._on_account_search_text)
            # 回车选择第一项
            self._accounts_completer.activated[str].connect(self._on_account_completer_activated)

        self.only_current_chk = QCheckBox("仅监控当前账号")
        self.only_current_chk.stateChanged.connect(self._on_account_changed)
        # 默认仅监控当前账号，避免全量轮询
        self.only_current_chk.setChecked(True)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("搜索 主题/发件人/验证码…")
        self.search_box.textChanged.connect(self._refresh_table)

        # 改为统一的“刷新”按钮
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setToolTip("拉取新邮件（根据上方账号选择，全部或单个）")
        self.refresh_btn.clicked.connect(self._refresh_now)

        # 删除“全量条数”相关控件

        self.display_limit_spin = QSpinBox()
        self.display_limit_spin.setRange(10, 5000)
        self.display_limit_spin.setValue(20)
        self.display_limit_spin.setToolTip("每页显示条数，过大可能影响性能")
        self.display_limit_spin.valueChanged.connect(self._on_page_size_changed)
        # 支持“回车立即刷新”
        try:
            self.display_limit_spin.editingFinished.connect(self._on_page_size_editing_finished)
        except Exception:
            pass

        self.page_prev_btn = QPushButton("上一页")
        self.page_next_btn = QPushButton("下一页")
        self.page_prev_btn.clicked.connect(self._goto_prev_page)
        self.page_next_btn.clicked.connect(self._goto_next_page)
        self._page_offset = 0

        self.config_btn = QPushButton("配置…")
        self.config_btn.clicked.connect(self._open_config_dialog)
        self.import_btn = QPushButton("导入…")
        self.import_btn.clicked.connect(self._open_import_dialog)
        self.switch_accounts_btn = QPushButton("切换账号文件…")
        self.switch_accounts_btn.clicked.connect(self._switch_accounts_file)

        # 已上移为通用刷新按钮

        self.mark_all_read_btn = QPushButton("全部标记已读")
        self.mark_all_read_btn.clicked.connect(self._mark_all_read)

        row1.addWidget(QLabel("账号:"))
        row1.addWidget(self.account_filter, 2)
        row1.addWidget(self.only_current_chk)
        row1.addSpacing(8)
        row1.addWidget(QLabel("搜索:"))
        row1.addWidget(self.search_box, 3)
        row1.addStretch(1)

        # 仅保留刷新按钮
        row2.addWidget(self.refresh_btn)
        self.full_fetch_btn = QPushButton("全部拉取")
        self.full_fetch_btn.setToolTip("从服务器全量扫描（可能较慢）")
        self.full_fetch_btn.clicked.connect(self._full_fetch_all_now)
        row2.addWidget(self.full_fetch_btn)
        row2.addSpacing(8)
        row2.addWidget(self.mark_all_read_btn)
        row2.addSpacing(16)
        # 分页信息
        self.page_info_label = QLabel("0 条 | 0/0 页")
        row2.addWidget(self.page_info_label)
        row2.addSpacing(8)
        row2.addWidget(QLabel("每页:"))
        row2.addWidget(self.display_limit_spin)
        row2.addWidget(self.page_prev_btn)
        row2.addWidget(self.page_next_btn)
        row2.addStretch(1)
        row2.addWidget(self.config_btn)
        row2.addWidget(self.switch_accounts_btn)
        row2.addWidget(self.import_btn)

        top_bar.addLayout(row1)
        top_bar.addLayout(row2)

        layout.addLayout(top_bar)

        # Table: Account | Time | Subject | Sender | Code | Action
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["账号", "时间", "主题", "发件人", "验证码", "操作"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # 账号
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # 时间
        header.setSectionResizeMode(2, QHeaderView.Stretch)           # 主题占剩余
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # 发件人
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)  # 验证码
        header.setSectionResizeMode(5, QHeaderView.Fixed)             # 操作
        self.table.setColumnWidth(5, 64)
        self.table.verticalHeader().setVisible(False)
        self.table.itemDoubleClicked.connect(self._on_row_double_clicked)
        layout.addWidget(self.table, 1)

        # Status bar with progress
        status = QStatusBar(self)
        self.setStatusBar(status)
        self.progress_label = QLabel("就绪")
        status.addPermanentWidget(self.progress_label, 1)
        self.proxy_label = QLabel("")
        status.addPermanentWidget(self.proxy_label)

    def _init_worker(self) -> None:
        t0 = time.perf_counter()
        accounts = read_accounts(self._accounts_csv)
        logging.debug("init_worker: loaded %d accounts", len(accounts))
        patterns = compile_code_patterns(self._config.get("code_patterns", []))
        poll_interval = int(self._config.get("poll_interval_sec", 15))

        self._poller = EmailPoller(self._db, patterns, poll_interval)
        self._poller.set_accounts(accounts)
        self._poller.set_initial_fetch(
            mode=str(self._config.get("initial_fetch_mode", "all")),
            limit=int(self._config.get("initial_fetch_limit", 200)),
            on_empty_only=bool(self._config.get("initial_fetch_on_empty_only", True)),
        )
        self._poller.new_email.connect(self._on_new_email)
        try:
            self._poller._thread.new_emails_batch.connect(self._on_new_emails_batch)  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            self._poller._thread.netinfo.connect(self._on_netinfo)  # type: ignore[attr-defined]
        except Exception:
            pass
        self._poller.error.connect(self._on_error)
        self._poller.heartbeat.connect(self._on_heartbeat)
        self._poller.progress.connect(self._on_progress)
        # 根据配置决定是否自动启动拉取
        if bool(self._config.get("auto_start_poll", False)):
            self._poller.start()
        else:
            self.progress_label.setText("未开启自动拉取，点击“刷新”或“全部拉取”开始")
        logging.debug("init_worker: started in %.1f ms", (time.perf_counter() - t0) * 1000)
        # 手动刷新后的 DB 重载标记
        self._reload_after_heartbeat = False

    def _load_initial_data(self) -> None:
        self._all_rows: List[Dict[str, Optional[str]]] = self._db.fetch_recent_emails(limit=5000)
        self._refresh_table()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self._poller.stop()
        except Exception:
            pass
        try:
            self._db.close()
        except Exception:
            pass
        super().closeEvent(event)

    @Slot()
    def _on_new_email(self, record: Dict[str, Optional[str]]) -> None:
        # 缓冲到批量刷新，避免频繁 UI 插入卡顿
        self._pending_new_emails.append(record)
        if not self._new_flush_timer.isActive():
            self._new_flush_timer.start(120)
        logging.debug("on_new_email: pending=%d thread=%s", len(self._pending_new_emails), threading.current_thread().name)

    @Slot()
    def _on_new_emails_batch(self, records: List[Dict[str, Optional[str]]]) -> None:  # type: ignore[name-defined]
        self._pending_new_emails.extend(records)
        if not self._new_flush_timer.isActive():
            self._new_flush_timer.start(60)

    @Slot()
    def _flush_new_emails(self) -> None:
        t0 = time.perf_counter()
        if not getattr(self, "_pending_new_emails", None):
            return
        pending = self._pending_new_emails
        self._pending_new_emails = []
        # 模拟逐条前插的顺序（最近的在最上）
        for rec in reversed(pending):
            self._all_rows.insert(0, rec)
        # 统一刷新表格一次
        self._refresh_table()
        logging.debug("flush_new_emails: merged=%d took=%.1f ms thread=%s", len(pending), (time.perf_counter() - t0) * 1000, threading.current_thread().name)
        try:
            QApplication.instance().alert(self, 0)
        except Exception:
            pass

    @Slot()
    def _on_ui_watchdog_tick(self) -> None:
        now = time.perf_counter()
        delta_ms = (now - self._ui_watchdog_last) * 1000
        # 正常 500ms 间隔；超过 1200ms 认为 UI 可能被阻塞
        if delta_ms > 1200:
            logging.warning("UI watchdog: main thread stalled for %.1f ms", delta_ms)
        else:
            logging.debug("UI watchdog: tick %.0f ms", delta_ms)
        self._ui_watchdog_last = now

    @Slot()
    def _on_progress(self, account: str, processed: int, total: int, phase: str) -> None:
        phase_label = {"initial": "首次同步", "poll": "轮询", "manual": "手动刷新"}.get(phase, phase)
        self.progress_label.setText(f"{phase_label}: {account} {processed}/{total}")

    @Slot()
    def _on_netinfo(self, account: str, connect_ms: float, proxy_desc: str) -> None:  # type: ignore[name-defined]
        self.proxy_label.setText(f"代理:{proxy_desc} 连接:{connect_ms:.0f}ms")

    @Slot()
    def _on_error(self, message: str) -> None:
        logging.error("工作线程错误：%s", message)
        self.progress_label.setText(f"错误: {message}")

    @Slot()
    def _on_heartbeat(self) -> None:
        # 避免一直显示“首次同步”，心跳后归位
        self.progress_label.setText("已同步")
        # 若有手动刷新，心跳到达后从 DB 重载，保证即使是更新的旧记录也会显示
        if getattr(self, "_reload_after_heartbeat", False):
            try:
                self._all_rows = self._db.fetch_recent_emails(limit=5000)
            except Exception:
                pass
            self._refresh_table()
            self._reload_after_heartbeat = False

    def _open_config_dialog(self) -> None:
        dlg = ConfigDialog(self._config, self)
        if dlg.exec() == QDialog.Accepted:
            new_cfg = dlg.get_config()
            save_config(self._config_path, new_cfg)
            self._config = ensure_config_file(self._config_path)
            try:
                setup_logging(self._config)
                logging.info("配置更新已应用")
            except Exception:
                pass
            patterns = compile_code_patterns(self._config.get("code_patterns", []))
            self._poller.set_code_patterns(patterns)
            self._poller.set_poll_interval_sec(int(self._config.get("poll_interval_sec", 15)))
            self._poller.set_initial_fetch(
                mode=str(self._config.get("initial_fetch_mode", "all")),
                limit=int(self._config.get("initial_fetch_limit", 200)),
                on_empty_only=bool(self._config.get("initial_fetch_on_empty_only", True)),
            )
            # 应用代理到工作线程
            try:
                if getattr(self._poller, "_thread", None) is not None:  # type: ignore[attr-defined]
                    self._poller._thread.set_proxy(self._config.get("proxy"))  # type: ignore[attr-defined]
            except Exception:
                pass
            QMessageBox.information(self, "配置", "已保存并应用")

    def _open_import_dialog(self) -> None:
        dlg = ImportDialog(self)
        if dlg.exec() == QDialog.Accepted:
            saved_path = dlg.get_result()
            if saved_path:
                self._apply_accounts_file(saved_path)

    def _on_account_search_text(self, text: str) -> None:
        # 子序列匹配：任意相邻/不相邻字符匹配
        pattern = text.strip().lower()
        if not pattern:
            self._accounts_completer_model.setStringList(self._all_account_names)
            return
        def is_subseq(p: str, s: str) -> bool:
            it = iter(s)
            return all(ch in it for ch in p)
        filtered = [name for name in self._all_account_names if is_subseq(pattern, name.lower())]
        self._accounts_completer_model.setStringList(filtered)
        try:
            self._accounts_completer.complete()
        except Exception:
            pass

    def _on_account_completer_activated(self, name: str) -> None:
        # 设置当前选中账号
        idx = self.account_filter.findText(name)
        if idx >= 0:
            self.account_filter.setCurrentIndex(idx)

    def _switch_accounts_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择账号CSV", os.path.dirname(self._accounts_csv), "CSV Files (*.csv);;All Files (*)")
        if not path:
            return
        self._apply_accounts_file(path)

    def _apply_accounts_file(self, path: str) -> None:
        try:
            accounts = read_accounts(path)
        except Exception as exc:
            QMessageBox.critical(self, "账号文件", f"读取失败: {exc}")
            return
        self._accounts_csv = path
        # 重建下拉
        self.account_filter.blockSignals(True)
        self.account_filter.clear()
        self.account_filter.addItem("全部账号", userData=None)
        for username, _password, _host in accounts:
            self.account_filter.addItem(username, userData=username)
        self.account_filter.setCurrentIndex(0)
        self.account_filter.blockSignals(False)
        # 应用到轮询器
        self._poller.set_accounts(accounts)
        self._on_account_changed()

    def _prompt_accounts_file_on_start(self) -> None:
        # 首次启动弹窗选择账号文件；若取消，则使用默认 accounts.csv
        base_dir = os.path.dirname(os.path.abspath(self._config_path))
        default_path = os.path.join(base_dir, 'accounts.csv')
        try:
            path, _ = QFileDialog.getOpenFileName(None, "选择账号CSV", base_dir, "CSV Files (*.csv);;All Files (*)")
            if path:
                self._accounts_csv = path
            else:
                self._accounts_csv = default_path
        except Exception:
            # 回退默认
            self._accounts_csv = default_path

    def _refresh_now(self) -> None:
        # 依据下拉选择：None 表示全部账号；否则单个账号
        username = self.account_filter.currentData()
        logging.info("手动刷新：%s thread=%s", username or "全部账号", threading.current_thread().name)
        # 常规未读刷新，不做全量扫描
        if hasattr(self._poller, "_thread") and getattr(self._poller, "_thread") is not None:  # type: ignore[attr-defined]
            self._poller._thread.request_manual.emit('unseen', 0, username, False)  # type: ignore[attr-defined]
        self.progress_label.setText("已触发刷新")
        # 刷新完成后由心跳驱动重载 DB
        self._reload_after_heartbeat = True

    def _full_fetch_all_now(self) -> None:
        # 全量扫描（ALL），可针对当前或全部账号
        username = self.account_filter.currentData()
        logging.info("手动全量：%s", username or "全部账号")
        if hasattr(self._poller, "_thread") and getattr(self._poller, "_thread") is not None:  # type: ignore[attr-defined]
            self._poller._thread.request_manual.emit('all', 0, username, True)  # type: ignore[attr-defined]
        self.progress_label.setText("已触发全部拉取")
        self._reload_after_heartbeat = True

    def _refresh_unseen_now(self) -> None:
        # 兼容旧方法（如有其他地方调用）
        self._refresh_now()

    def _mark_all_read(self) -> None:
        username = self.account_filter.currentData()
        if username:
            self._poller.mark_all_read_for_account(username)
            self.progress_label.setText(f"已标记账号 {username} 所有邮件为已读")
        else:
            self._poller.mark_all_read_for_all_accounts()
            self.progress_label.setText("已标记所有账号所有邮件为已读")
        # 本地样式立即更新
        for rec in self._all_rows:
            if (not username) or (rec.get('account_username') == username):
                rec['is_unread'] = False
        QTimer.singleShot(0, self._refresh_table)

    def _on_account_changed(self) -> None:
        t0 = time.perf_counter()
        username = self.account_filter.currentData()
        logging.debug("on_account_changed: username=%s only_current=%s thread=%s", username, self.only_current_chk.isChecked(), threading.current_thread().name)
        if self.only_current_chk.isChecked() and username:
            self._poller.filter_only_account(username)
        else:
            self._poller.filter_only_account(None)
        # 仅刷新表格，避免切换时立刻网络请求导致卡顿
        QTimer.singleShot(0, self._refresh_table)
        # 去抖：300ms 后触发一次未读刷新（仅当前选择账号或全部）。
        # 为避免 disconnect 警告，每次新建计时器实例。
        try:
            if hasattr(self, "_debounce_timer") and self._debounce_timer.isActive():
                self._debounce_timer.stop()
        except Exception:
            pass
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(lambda: (logging.debug("debounced_fetch fired for %s", self.account_filter.currentData()), self._poller.one_shot_fetch(mode='unseen', limit=0, target_username=self.account_filter.currentData())))
        self._debounce_timer.start(300)
        logging.debug("on_account_changed: scheduled debounced fetch in 300ms; took %.1f ms to schedule", (time.perf_counter() - t0) * 1000)
        self._page_offset = 0

    def _apply_read_style(self, item: QTableWidgetItem, is_unread: bool) -> None:
        font = QFont(item.font())
        font.setBold(bool(is_unread))
        item.setFont(font)
        if is_unread:
            item.setForeground(QBrush(QColor('#000000')))
        else:
            item.setForeground(QBrush(QColor('#666666')))

    def _append_row(self, rec: Dict[str, Optional[str]]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        account_item = QTableWidgetItem(rec.get("account_username") or "")
        time_item = QTableWidgetItem(self._format_date(rec.get("date")))
        subject_item = QTableWidgetItem(rec.get("subject") or "")
        sender_item = QTableWidgetItem(rec.get("sender") or "")
        code_item = QTableWidgetItem(rec.get("code") or "")

        is_unread = bool(rec.get('is_unread'))
        for item in (account_item, time_item, subject_item, sender_item, code_item):
            self._apply_read_style(item, is_unread)

        self.table.setItem(row, 0, account_item)
        self.table.setItem(row, 1, time_item)
        self.table.setItem(row, 2, subject_item)
        self.table.setItem(row, 3, sender_item)
        self.table.setItem(row, 4, code_item)

        copy_button = QPushButton("复制")
        copy_button.setFixedWidth(56)
        copy_button.clicked.connect(lambda _=False, r=row: self._copy_code_from_row(r))
        self.table.setCellWidget(row, 5, copy_button)
        # 存储定位信息用于标记已读
        account_item.setData(Qt.ItemDataRole.UserRole, rec.get('account_username'))
        time_item.setData(Qt.ItemDataRole.UserRole, rec.get('date'))
        subject_item.setData(Qt.ItemDataRole.UserRole, rec.get('message_uid') or rec.get('message_id'))

    def _prepend_row(self, rec: Dict[str, Optional[str]]) -> None:
        self.table.insertRow(0)
        account_item = QTableWidgetItem(rec.get("account_username") or "")
        time_item = QTableWidgetItem(self._format_date(rec.get("date")))
        subject_item = QTableWidgetItem(rec.get("subject") or "")
        sender_item = QTableWidgetItem(rec.get("sender") or "")
        code_item = QTableWidgetItem(rec.get("code") or "")
        is_unread = bool(rec.get('is_unread'))
        for item in (account_item, time_item, subject_item, sender_item, code_item):
            self._apply_read_style(item, is_unread)
        self.table.setItem(0, 0, account_item)
        self.table.setItem(0, 1, time_item)
        self.table.setItem(0, 2, subject_item)
        self.table.setItem(0, 3, sender_item)
        self.table.setItem(0, 4, code_item)

        copy_button = QPushButton("复制")
        copy_button.setFixedWidth(56)
        copy_button.clicked.connect(lambda _=False, r=0: self._copy_code_from_row(r))
        self.table.setCellWidget(0, 5, copy_button)
        account_item.setData(Qt.ItemDataRole.UserRole, rec.get('account_username'))
        time_item.setData(Qt.ItemDataRole.UserRole, rec.get('date'))
        subject_item.setData(Qt.ItemDataRole.UserRole, rec.get('message_uid') or rec.get('message_id'))

    def _copy_code_from_row(self, row: int) -> None:
        code_item = self.table.item(row, 4)
        code_text = code_item.text() if code_item else ''
        if code_text:
            QGuiApplication.clipboard().setText(code_text)
            self.progress_label.setText("已复制验证码")
        else:
            QMessageBox.information(self, "复制", "该行未识别到验证码")

    def _on_row_double_clicked(self, item: QTableWidgetItem) -> None:
        row = item.row()
        rec = {
            'account_username': self.table.item(row, 0).text(),
            'date': self.table.item(row, 1).text(),
            'subject': self.table.item(row, 2).text(),
            'sender': self.table.item(row, 3).text(),
            'code': self.table.item(row, 4).text(),
        }
        acc = rec['account_username']
        subj = rec['subject']
        uid_or_id = self.table.item(row, 2).data(Qt.ItemDataRole.UserRole)
        body_full = None
        recipient_val = None
        target_idx = None
        for idx, r in enumerate(self._all_rows[:5000]):
            if r.get('account_username') == acc and r.get('subject') == subj:
                body_full = r.get('body_full') or r.get('body_snippet')
                recipient_val = r.get('recipient')
                target_idx = idx
                break
        rec['recipient'] = recipient_val
        rec['body_full'] = body_full
        dlg = DetailDialog(rec, self)
        dlg.exec()
        # 本地标记已读并刷新行样式
        if target_idx is not None:
            self._all_rows[target_idx]['is_unread'] = False
            # 同步到数据库
            try:
                from db import Database  # already imported
                self._db.mark_email_read(acc, self._all_rows[target_idx].get('message_uid'), self._all_rows[target_idx].get('message_id'))
            except Exception:
                pass
            # 更新当前行样式
            for col in range(5):
                itm = self.table.item(row, col)
                if itm:
                    self._apply_read_style(itm, False)

    def _format_date(self, date_str: Optional[str]) -> str:
        if not date_str:
            return ""
        import re
        import datetime as dt
        m = re.search(r"(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}\s+\d{2}:\d{2}:\d{2})", date_str)
        try:
            if m:
                value = m.group(1)
                dt_obj = dt.datetime.strptime(value, "%d %b %Y %H:%M:%S")
                return dt_obj.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        return date_str

    def _refresh_table(self) -> None:
        t0 = time.perf_counter()
        account_filter_value = self.account_filter.currentData()
        keyword = self.search_box.text().strip().lower()
        logging.debug("refresh_table: begin account=%s keyword='%s' page_offset=%d page_size=%d thread=%s", account_filter_value, keyword, self._page_offset, int(self.display_limit_spin.value()), threading.current_thread().name)

        def match_row(rec: Dict[str, Optional[str]]) -> bool:
            if account_filter_value and rec.get("account_username") != account_filter_value:
                return False
            if not keyword:
                return True
            haystack = " ".join([
                str(rec.get("account_username") or ""),
                str(rec.get("subject") or ""),
                str(rec.get("sender") or ""),
                str(rec.get("code") or ""),
            ]).lower()
            return keyword in haystack

        # 预先过滤到当前账号，避免 UI 阻塞
        if account_filter_value:
            filtered = [r for r in self._all_rows if r.get("account_username") == account_filter_value and (not keyword or (keyword in (" ".join([str(r.get("subject") or ""), str(r.get("sender") or ""), str(r.get("code") or "")] ).lower())))]
        else:
            filtered = [r for r in self._all_rows if not keyword or (keyword in (" ".join([str(r.get("subject") or ""), str(r.get("sender") or ""), str(r.get("code") or "")] ).lower()))]

        limit = max(1, int(self.display_limit_spin.value()))
        total = len(filtered)
        max_page_offset = 0 if total == 0 else ((total - 1) // limit) * limit
        start = max(0, min(self._page_offset, max_page_offset))
        subset = filtered[start:start + limit]
        # 批量刷新表格，关闭排序/重绘以减少卡顿
        sorting_prev = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        t_list_start = time.perf_counter()
        try:
            self.table.setRowCount(0)
            for rec in subset:
                self._append_row(rec)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.setSortingEnabled(sorting_prev)
        logging.debug("refresh_table: draw subset=%d took=%.1f ms", len(subset), (time.perf_counter() - t_list_start) * 1000)
        # 分页控件更新
        total_pages = (total + limit - 1) // limit if total > 0 else 0
        current_page = (start // limit + 1) if total_pages > 0 else 0
        self.page_info_label.setText(f"{total} 条 | {current_page}/{total_pages} 页")
        logging.debug("refresh_table: filtered=%d total=%d pages=%d current=%d took=%.1f ms", len(filtered), total, total_pages, current_page, (time.perf_counter() - t0) * 1000)

    def _goto_prev_page(self) -> None:
        size = int(self.display_limit_spin.value())
        self._page_offset = max(0, self._page_offset - size)
        self._refresh_table()

    def _goto_next_page(self) -> None:
        size = int(self.display_limit_spin.value())
        # 允许偏移超过长度，_refresh_table 内部会裁剪
        self._page_offset = self._page_offset + size
        self._refresh_table()

    def _on_page_size_changed(self, _value: int) -> None:
        # 重置到第一页，避免旧偏移超出导致空白
        self._page_offset = 0
        self._refresh_table()

    def _on_page_size_editing_finished(self) -> None:
        # 与 valueChanged 等效，确保按回车也生效
        self._page_offset = 0
        self._refresh_table()


def main() -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    accounts_csv = os.path.join(base_dir, 'accounts.csv')
    config_path = os.path.join(base_dir, 'config.json')

    db = Database(os.path.join(base_dir, 'emails.db'))

    app = QApplication(sys.argv)
    window = MainWindow(db, accounts_csv, config_path)
    window.show()
    # Ctrl+C 支持：将 SIGINT 转为应用退出
    def _handle_sigint(_sig, _frame):
        logging.warning("SIGINT received, quitting application…")
        app = QApplication.instance()
        if app:
            app.quit()
    try:
        signal.signal(signal.SIGINT, _handle_sigint)
    except Exception:
        pass
    try:
        sys.exit(app.exec())
    except KeyboardInterrupt:
        # 允许 Ctrl+C 退出
        try:
            window.close()
        except Exception:
            pass
        sys.exit(0)


if __name__ == "__main__":
    main()
