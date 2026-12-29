
import tkinter as tk
from tkinter import ttk, font as tkfont, messagebox
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
from pathlib import Path
import os
import queue
import re
import subprocess
import sys
import threading
import unicodedata
import ctypes


APP_VERSION = "1.1.0"
ROW_HEIGHT = 32
CHECKBOX_SIZE = 16
CHECKBOX_LEFT = 12
LABEL_LEFT = 38
SCROLL_PIXELS_PER_NOTCH = 72
SMOOTH_STEP_MS = 16
SMOOTH_EASING = 0.35

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "conversations.txt"
LOG_FILE = BASE_DIR / "delete_log.txt"
SCAN_LOG_FILE = BASE_DIR / "scan_log.txt"
APP_MUTEX = None


def normalize_text(text):
    value = unicodedata.normalize("NFC", str(text))
    return re.sub(r"\s+", " ", value).casefold().strip()


def write_text_atomic(path, content):
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, path)


def is_valid_conversation_name(name):
    visible_chars = [
        char
        for char in name
        if not char.isspace()
    ]

    return bool(visible_chars) and not all(
        unicodedata.category(char) == "Co"
        for char in visible_chars
    )


class ZaloCleaner:

    def __init__(self, root):
        first_run = not DATA_FILE.is_file()
        self.root = root

        self.root.title(f"Zalo Stranger Cleaner v{APP_VERSION}")
        self.root.geometry("600x750")
        self.root.minsize(450, 500)

        self.root.option_add(
            "*Entry*font",
            ("Arial", 11)
        )

        self.items = []
        self.normalized_items = []
        self.items_by_key = {}
        self.filtered_items = []
        self.filtered_display_items = []
        self.selected_keys = set()
        self.search_job = None
        self.smooth_scroll_job = None
        self.scroll_offset = 0.0
        self.target_scroll_offset = 0.0
        self.hover_index = None
        self.is_deleting = False
        self.is_scanning = False
        self.scan_process = None
        self.scan_thread = None
        self.scan_result = None
        self.scan_log_handle = None
        self.delete_queue = None
        self.delete_thread = None
        self.delete_results = []
        self.delete_error = None
        self.delete_total = 0
        self.row_font = tkfont.Font(family="Segoe UI", size=10)

        self.build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close_window)
        if first_run:
            self.filter_items()
        else:
            self.load_data()

        self.root.bind_all(
            "<MouseWheel>",
            self.on_mousewheel
        )

        if first_run:
            self.root.after(100, self.start_scan)

    # --------------------------------------------------
    # GIAO DIỆN
    # --------------------------------------------------

    def build_ui(self):

        header = ttk.Frame(
            self.root,
            padding=12
        )
        header.pack(fill="x")

        ttk.Label(
            header,
            text="Zalo Stranger Cleaner",
            font=("Arial", 17, "bold")
        ).pack(anchor="w")

        self.count_label = ttk.Label(
            header,
            text="Đã chọn: 0 / 0"
        )
        self.count_label.pack(
            anchor="w",
            pady=8
        )

        self.scan_status_label = ttk.Label(
            header,
            text=""
        )
        self.scan_status_label.pack(anchor="w")

        search_frame = ttk.Frame(
            self.root,
            padding=(12, 0)
        )
        search_frame.pack(fill="x")

        ttk.Label(
            search_frame,
            text="Tìm kiếm:"
        ).pack(side="left")

        self.search_var = tk.StringVar()

        self.search_entry = tk.Entry(
            search_frame,
            textvariable=self.search_var,
            font=("Arial", 11),
            relief="solid",
            bd=1,
            insertwidth=2
        )

        self.search_entry.pack(
            side="left",
            fill="x",
            expand=True,
            padx=8
        )

        self.search_var.trace_add(
            "write",
            self.schedule_filter
        )

        actions = ttk.Frame(
            self.root,
            padding=12
        )
        actions.pack(fill="x")

        self.select_all_button = ttk.Button(
            actions,
            text="Chọn tất cả",
            command=self.select_all
        )
        self.select_all_button.pack(
            side="left",
            padx=3
        )

        self.deselect_all_button = ttk.Button(
            actions,
            text="Bỏ chọn tất cả",
            command=self.deselect_all
        )
        self.deselect_all_button.pack(
            side="left",
            padx=3
        )

        self.scan_button = ttk.Button(
            actions,
            text="Quét lại",
            command=self.start_scan
        )
        self.scan_button.pack(
            side="left",
            padx=3
        )

        # Danh sách hội thoại (virtualized Canvas: cuộn mượt 60fps, không nháy/lag).
        container = ttk.Frame(
            self.root,
            padding=(12, 0)
        )
        container.pack(
            fill="both",
            expand=True
        )

        self.canvas = tk.Canvas(
            container,
            background="#FFFFFF",
            highlightthickness=1,
            highlightbackground="#D1D5DB",
            cursor="arrow"
        )

        self.scrollbar = ttk.Scrollbar(
            container,
            orient="vertical",
            command=self.scroll_canvas
        )

        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Motion>", self.on_canvas_motion)
        self.canvas.bind("<Leave>", self.on_canvas_leave)

        self.canvas.pack(
            side="left",
            fill="both",
            expand=True
        )

        self.scrollbar.pack(
            side="right",
            fill="y"
        )

        # Footer.
        footer = ttk.Frame(
            self.root,
            padding=12
        )
        footer.pack(fill="x")

        self.export_button = ttk.Button(
            footer,
            text="Xuất danh sách đã chọn",
            command=self.export_selected
        )
        self.export_button.pack(
            fill="x",
            ipady=6
        )

        self.delete_button = ttk.Button(
            footer,
            text="Xóa hội thoại đã chọn",
            command=self.start_safe_delete
        )

        self.delete_button.pack(
            fill="x",
            ipady=6,
            pady=(8, 0)
        )

    # --------------------------------------------------
    # CUỘN & HIỂN THỊ DANH SÁCH (VIRTUALIZED CANVAS)
    # --------------------------------------------------

    def get_total_height(self):
        return len(self.filtered_display_items) * ROW_HEIGHT

    def get_max_scroll(self):
        view_height = max(1, self.canvas.winfo_height())
        return max(0.0, float(self.get_total_height() - view_height))

    def clamp_scroll(self, value):
        return max(0.0, min(self.get_max_scroll(), float(value)))

    def cancel_smooth_scroll(self):
        if self.smooth_scroll_job is not None:
            try:
                self.root.after_cancel(self.smooth_scroll_job)
            except tk.TclError:
                pass
            self.smooth_scroll_job = None

    def set_scroll_offset(self, offset):
        self.scroll_offset = self.clamp_scroll(offset)
        self.update_scrollbar()
        self.render_visible_rows()

    def update_scrollbar(self):
        total = self.get_total_height()
        view_height = max(1, self.canvas.winfo_height())
        if total <= view_height:
            self.scrollbar.set(0.0, 1.0)
            return
        first = self.scroll_offset / total
        last = min(1.0, (self.scroll_offset + view_height) / total)
        self.scrollbar.set(first, last)

    def on_canvas_configure(self, _event=None):
        self.target_scroll_offset = self.clamp_scroll(self.target_scroll_offset)
        self.set_scroll_offset(self.scroll_offset)

    def scroll_canvas(self, command, *args):
        self.cancel_smooth_scroll()
        total = self.get_total_height()
        view_height = max(1, self.canvas.winfo_height())

        if command == "moveto" and args:
            fraction = float(args[0])
            new_offset = fraction * total
        elif command == "scroll" and len(args) >= 2:
            amount = float(args[0])
            what = args[1]
            if what == "pages":
                new_offset = self.scroll_offset + amount * max(ROW_HEIGHT, view_height - ROW_HEIGHT)
            else:
                new_offset = self.scroll_offset + amount * ROW_HEIGHT
        else:
            return

        self.target_scroll_offset = self.clamp_scroll(new_offset)
        self.set_scroll_offset(self.target_scroll_offset)

    def on_mousewheel(self, event):
        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()

        left = self.canvas.winfo_rootx()
        right = left + self.canvas.winfo_width()
        top = self.canvas.winfo_rooty()
        bottom = top + self.canvas.winfo_height()

        if not (left <= x <= right and top <= y <= bottom):
            return

        max_scroll = self.get_max_scroll()
        if max_scroll <= 0 or not event.delta:
            return

        delta_pixels = -(event.delta / 120.0) * SCROLL_PIXELS_PER_NOTCH
        self.target_scroll_offset = self.clamp_scroll(
            self.target_scroll_offset + delta_pixels
        )

        if self.smooth_scroll_job is None:
            self.animate_scroll()

    def animate_scroll(self):
        self.smooth_scroll_job = None
        diff = self.target_scroll_offset - self.scroll_offset

        if abs(diff) < 0.8:
            self.set_scroll_offset(self.target_scroll_offset)
            return

        self.set_scroll_offset(self.scroll_offset + diff * SMOOTH_EASING)
        self.smooth_scroll_job = self.root.after(
            SMOOTH_STEP_MS,
            self.animate_scroll
        )

    def row_index_at_y(self, y):
        if not self.filtered_display_items:
            return None
        index = int((y + self.scroll_offset) // ROW_HEIGHT)
        if 0 <= index < len(self.filtered_display_items):
            return index
        return None

    def on_canvas_click(self, event):
        if self.is_deleting or self.is_scanning:
            return
        index = self.row_index_at_y(event.y)
        if index is None:
            return
        _, key = self.filtered_display_items[index]
        if key in self.selected_keys:
            self.selected_keys.remove(key)
        else:
            self.selected_keys.add(key)
        self.render_visible_rows()
        self.update_count()

    def on_canvas_motion(self, event):
        new_hover = self.row_index_at_y(event.y)
        if new_hover != self.hover_index:
            self.hover_index = new_hover
            self.canvas.configure(
                cursor="hand2" if new_hover is not None else "arrow"
            )
            self.render_visible_rows()

    def on_canvas_leave(self, _event=None):
        if self.hover_index is not None:
            self.hover_index = None
            self.canvas.configure(cursor="arrow")
            self.render_visible_rows()

    def truncate_label(self, text, max_width):
        if max_width <= 20:
            return ""
        if self.row_font.measure(text) <= max_width:
            return text
        ellipsis = "…"
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if self.row_font.measure(text[:mid] + ellipsis) <= max_width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + ellipsis

    def render_visible_rows(self):
        self.canvas.delete("all")
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())

        if not self.filtered_display_items:
            message = (
                "Chưa có hội thoại nào."
                if not self.items
                else "Không có hội thoại phù hợp."
            )
            self.canvas.create_text(
                width / 2,
                height / 2,
                text=message,
                fill="#6B7280",
                font=self.row_font
            )
            return

        start_index = max(0, int(self.scroll_offset // ROW_HEIGHT))
        end_index = min(
            len(self.filtered_display_items),
            int((self.scroll_offset + height) // ROW_HEIGHT) + 2
        )
        max_label_width = max(40, width - LABEL_LEFT - 12)

        for index in range(start_index, end_index):
            name, key = self.filtered_display_items[index]
            y_top = index * ROW_HEIGHT - self.scroll_offset
            y_mid = y_top + ROW_HEIGHT / 2
            checked = key in self.selected_keys
            hovered = index == self.hover_index

            if hovered:
                bg = "#E5EFFF" if checked else "#F3F4F6"
            elif checked:
                bg = "#EFF6FF"
            else:
                bg = ""

            if bg:
                self.canvas.create_rectangle(
                    0, y_top, width, y_top + ROW_HEIGHT,
                    fill=bg, outline=""
                )

            # Đường phân cách mảnh giữa các dòng.
            self.canvas.create_line(
                LABEL_LEFT, y_top + ROW_HEIGHT - 1,
                width - 8, y_top + ROW_HEIGHT - 1,
                fill="#F0F1F3"
            )

            bx1 = CHECKBOX_LEFT
            by1 = y_mid - CHECKBOX_SIZE / 2
            bx2 = bx1 + CHECKBOX_SIZE
            by2 = by1 + CHECKBOX_SIZE

            if checked:
                self.canvas.create_rectangle(
                    bx1, by1, bx2, by2,
                    fill="#0068FF", outline="#0068FF", width=1
                )
                self.canvas.create_line(
                    bx1 + 3.5, y_mid + 0.5,
                    bx1 + 6.5, by2 - 3.5,
                    bx2 - 3, by1 + 4,
                    fill="#FFFFFF", width=2, capstyle=tk.ROUND, joinstyle=tk.ROUND
                )
            else:
                self.canvas.create_rectangle(
                    bx1, by1, bx2, by2,
                    fill="#FFFFFF", outline="#8A94A6", width=1
                )

            label = self.truncate_label(name, max_label_width)
            self.canvas.create_text(
                LABEL_LEFT,
                y_mid,
                anchor="w",
                text=label,
                fill="#111827",
                font=self.row_font
            )

    # --------------------------------------------------
    # ĐỌC DANH SÁCH
    # --------------------------------------------------

    def set_controls_state(self, state):
        self.scan_button.config(state=state)
        self.delete_button.config(state=state)
        self.select_all_button.config(state=state)
        self.deselect_all_button.config(state=state)
        self.export_button.config(state=state)

    def load_data(self):

        if not DATA_FILE.exists():
            messagebox.showerror(
                "Lỗi",
                "Không tìm thấy conversations.txt"
            )
            return

        selected_names = set(self.selected_keys)

        names = []
        normalized_items = []
        items_by_key = {}
        seen = set()
        discarded_invalid_names = False

        for line in DATA_FILE.read_text(encoding="utf-8").splitlines():
            name = line.strip()
            key = normalize_text(name)

            if not name:
                continue

            if not is_valid_conversation_name(name):
                discarded_invalid_names = True
                continue

            if key not in seen:
                names.append(name)
                normalized_items.append(key)
                items_by_key[key] = name
                seen.add(key)

        if discarded_invalid_names:
            try:
                write_text_atomic(
                    DATA_FILE,
                    "\n".join(names) + ("\n" if names else "")
                )
            except OSError as error:
                messagebox.showerror(
                    "Không thể làm sạch danh sách",
                    f"Đã bỏ tên không hợp lệ khỏi giao diện nhưng "
                    f"không lưu được {DATA_FILE}:\n{error}",
                    parent=self.root
                )

        self.items = names
        self.normalized_items = normalized_items
        self.items_by_key = items_by_key
        self.selected_keys = selected_names & seen

        self.filter_items()

    def start_scan(self):
        if self.is_scanning or self.is_deleting:
            return

        confirmed = messagebox.askokcancel(
            "Xác nhận bộ lọc trước khi quét",
            "Trước khi quét, hãy mở tab Tin nhắn trong Zalo, chọn "
            "Phân loại > Tin nhắn từ người lạ và kiểm tra bộ lọc "
            "đang hiện nhãn “Người lạ”.\n\n"
            "Quét ở bộ lọc khác có thể lấy cả hội thoại bình thường. "
            "Chỉ bấm OK sau khi đã chọn đúng; nếu chưa, bấm Hủy.",
            parent=self.root,
            default="cancel",
            icon="warning"
        )
        if not confirmed:
            return

        self.is_scanning = True
        self.set_controls_state("disabled")
        self.scan_status_label.config(
            text="Đang quét... Hãy giữ Zalo ở bộ lọc Người lạ và không thao tác."
        )

        if getattr(sys, "frozen", False):
            self.scan_result = None
            self.scan_thread = threading.Thread(
                target=self.run_frozen_scan,
                daemon=True
            )
            self.scan_thread.start()
            self.root.after(200, self.check_frozen_scan)
            return

        scanner = BASE_DIR / "conversation_scanner.py"
        venv_python = BASE_DIR / "Scripts" / "python.exe"
        python = venv_python if venv_python.exists() else Path(sys.executable)

        try:
            self.scan_log_handle = SCAN_LOG_FILE.open(
                "w",
                encoding="utf-8"
            )
            self.scan_log_handle.write("Bắt đầu quét danh sách Người lạ.\n")
            self.scan_log_handle.flush()
            scan_environment = os.environ.copy()
            scan_environment["PYTHONIOENCODING"] = "utf-8"

            self.scan_process = subprocess.Popen(
                [str(python), str(scanner)],
                cwd=str(BASE_DIR),
                stdout=self.scan_log_handle,
                stderr=subprocess.STDOUT,
                env=scan_environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        except OSError as error:
            self.finish_scan(error)
            return

        self.root.after(200, self.check_scan)

    def run_frozen_scan(self):
        log_file = None
        try:
            pythoncom = None
            try:
                import pythoncom as com
                pythoncom = com
                pythoncom.CoInitialize()
            except ImportError:
                pythoncom = None

            log_file = SCAN_LOG_FILE.open("w", encoding="utf-8")
            log_file.write("Bắt đầu quét danh sách Người lạ.\n")
            log_file.flush()

            from conversation_scanner import scan
            with redirect_stdout(log_file), redirect_stderr(log_file):
                scan()
            self.scan_result = None
        except BaseException as error:
            if log_file is not None:
                try:
                    log_file.write(f"\nLỗi khi quét: {error}\n")
                    log_file.flush()
                except OSError:
                    pass
            self.scan_result = error
        finally:
            if log_file is not None:
                try:
                    log_file.close()
                except OSError:
                    pass
            if pythoncom is not None:
                pythoncom.CoUninitialize()

    def check_frozen_scan(self):
        if self.scan_thread is not None and self.scan_thread.is_alive():
            self.root.after(200, self.check_frozen_scan)
            return

        self.scan_thread = None
        error = self.scan_result
        self.scan_result = None
        self.finish_scan(error)

    def check_scan(self):
        if self.scan_process is None:
            return

        if self.scan_process.poll() is None:
            self.root.after(200, self.check_scan)
            return

        error = None
        return_code = self.scan_process.returncode

        self.scan_process = None
        self.close_scan_log()

        if return_code != 0:
            error = RuntimeError(
                f"Scanner kết thúc với mã lỗi {return_code}."
            )

        self.finish_scan(error)

    def close_scan_log(self):
        if self.scan_log_handle is not None:
            self.scan_log_handle.close()
            self.scan_log_handle = None

    def finish_scan(self, error=None):
        self.close_scan_log()
        self.is_scanning = False
        self.set_controls_state("normal")

        if error is not None:
            self.scan_status_label.config(text="Quét thất bại; vẫn giữ danh sách cũ.")
            messagebox.showerror(
                "Không thể quét danh sách Người lạ",
                f"{error}\n\n"
                f"Log chi tiết: {SCAN_LOG_FILE}\n\n"
                "Hãy mở Zalo, chọn tab Người lạ rồi thử Quét lại.",
                parent=self.root
            )
            return

        self.load_data()
        self.scan_status_label.config(
            text=f"Đã quét xong: {len(self.items)} hội thoại."
        )

    # --------------------------------------------------
    # TÌM KIẾM
    # --------------------------------------------------

    def schedule_filter(self, *_):

        if self.search_job:
            self.root.after_cancel(
                self.search_job
            )

        self.search_job = self.root.after(
            250,
            self.filter_items
        )

    def filter_items(self, *_, reset_scroll=True):

        self.search_job = None

        keyword = normalize_text(
            self.search_var.get()
        )

        self.filtered_display_items = [
            (name, key)
            for name, key in zip(self.items, self.normalized_items)
            if keyword in key
        ]
        self.filtered_items = [key for _, key in self.filtered_display_items]
        self.hover_index = None

        if reset_scroll:
            self.cancel_smooth_scroll()
            self.scroll_offset = 0.0
            self.target_scroll_offset = 0.0
        else:
            self.target_scroll_offset = self.clamp_scroll(self.target_scroll_offset)
            self.scroll_offset = self.clamp_scroll(self.scroll_offset)

        self.update_scrollbar()
        self.render_visible_rows()
        self.update_count()

    # --------------------------------------------------
    # CHỌN HỘI THOẠI
    # --------------------------------------------------

    def select_all(self):
        self.selected_keys.update(self.filtered_items)
        self.render_visible_rows()
        self.update_count()

    def deselect_all(self):
        self.selected_keys.difference_update(self.filtered_items)
        self.render_visible_rows()
        self.update_count()

    def update_count(self):
        selected = len(self.selected_keys)
        self.count_label.config(
            text=f"Đã chọn: {selected} / {len(self.items)}"
        )

    def get_selected(self):
        return [
            name
            for name, key in zip(self.items, self.normalized_items)
            if key in self.selected_keys
        ]

    def remove_conversation(self, name):
        target = normalize_text(name)
        if target not in self.items_by_key:
            return

        self.items_by_key.pop(target, None)
        self.selected_keys.discard(target)

        kept_items = []
        kept_keys = []
        for item, key in zip(self.items, self.normalized_items):
            if key == target:
                continue
            kept_items.append(item)
            kept_keys.append(key)

        self.items = kept_items
        self.normalized_items = kept_keys
        self.filtered_display_items = [
            (item, key)
            for item, key in self.filtered_display_items
            if key != target
        ]
        self.filtered_items = [key for _, key in self.filtered_display_items]
        self.hover_index = None

        try:
            write_text_atomic(
                DATA_FILE,
                "\n".join(self.items) + ("\n" if self.items else "")
            )
        except OSError as error:
            messagebox.showerror(
                "Không thể cập nhật danh sách",
                f"Đã gỡ tên khỏi giao diện nhưng không lưu được "
                f"{DATA_FILE}:\n{error}",
                parent=self.root
            )

        self.target_scroll_offset = self.clamp_scroll(self.target_scroll_offset)
        self.set_scroll_offset(self.scroll_offset)
        self.update_count()

    # --------------------------------------------------
    # XUẤT DANH SÁCH
    # --------------------------------------------------

    def export_selected(self):

        selected = self.get_selected()

        if not selected:
            messagebox.showwarning(
                "Thông báo",
                "Bạn chưa chọn hội thoại nào."
            )
            return

        output = BASE_DIR / "selected_conversations.txt"

        write_text_atomic(
            output,
            "\n".join(selected) + "\n"
        )

        messagebox.showinfo(
            "Thành công",
            f"Đã xuất {len(selected)} hội thoại:\n{output}"
        )

    # --------------------------------------------------
    # CHẤP THUẬN XÓA SAU KHI XÁC MINH TỪNG HỘI THOẠI
    # --------------------------------------------------

    def approve_verified_deletion(self, _name):
        return True

    # --------------------------------------------------
    # XÓA AN TOÀN
    # --------------------------------------------------

    def close_window(self):
        if self.is_deleting:
            messagebox.showwarning(
                "Đang xử lý",
                "Hãy chờ lượt xóa hoàn tất trước khi đóng ứng dụng.",
                parent=self.root
            )
            return

        if self.search_job is not None:
            try:
                self.root.after_cancel(self.search_job)
            except Exception:
                pass
            self.search_job = None
        self.cancel_smooth_scroll()

        if self.scan_process is not None and self.scan_process.poll() is None:
            try:
                self.scan_process.terminate()
                self.scan_process.wait(timeout=2)
            except Exception:
                pass
            self.scan_process = None
        self.close_scan_log()

        self.root.destroy()

    def start_safe_delete(self):

        if self.is_deleting or self.is_scanning:
            return

        selected = self.get_selected()

        if not selected:
            messagebox.showwarning(
                "Thông báo",
                "Bạn chưa chọn hội thoại nào."
            )
            return

        approved = messagebox.askyesno(
            "Xác nhận bắt đầu",
            f"Bạn đã chọn {len(selected)} hội thoại.\n\n"
            "Bạn xác nhận một lần cho cả lượt.\n"
            "Tool vẫn xác minh đúng tên và nhãn NGƯỜI LẠ "
            "trước từng lần xóa.\n"
            "Nếu không xác minh được, hội thoại sẽ bị bỏ qua.\n\n"
            "Chỉ tiếp tục nếu bạn đồng ý xóa mọi hội thoại "
            "được xác minh thành công.\n\n"
            "Hãy mở Zalo và chọn tab Người lạ.\n\n"
            "Bạn muốn tiếp tục?",
            parent=self.root
        )

        if not approved:
            return

        self.is_deleting = True
        self.set_controls_state("disabled")
        self.scan_status_label.config(text="Đang chuẩn bị xóa...")
        self.delete_results = []
        self.delete_error = None
        self.delete_total = len(selected)
        self.delete_queue = queue.Queue()
        self.delete_thread = threading.Thread(
            target=self.run_delete_batch,
            args=(selected, self.delete_queue),
            daemon=True
        )
        self.delete_thread.start()
        self.root.after(100, self.check_delete_batch)

    def run_delete_batch(self, selected, result_queue):
        pythoncom = None
        initialized_com = False

        try:
            import pythoncom as com
            pythoncom = com
            pythoncom.CoInitialize()
            initialized_com = True

            from safe_deleter import SafeZaloDeleter

            deleter = SafeZaloDeleter()

            for index, name in enumerate(selected, start=1):
                result_queue.put(("progress", index, len(selected), name))

                try:
                    status, detail = deleter.delete_one(
                        name,
                        self.approve_verified_deletion
                    )
                except Exception as error:
                    status = "ERROR"
                    detail = str(error)

                result_queue.put(("result", name, status, detail))
                if status == "FATAL":
                    break

        except Exception as error:
            result_queue.put(("fatal", error))
        finally:
            if initialized_com:
                try:
                    pythoncom.CoUninitialize()
                except Exception as error:
                    result_queue.put(("fatal", error))
            result_queue.put(("done",))

    def check_delete_batch(self):
        if self.delete_queue is None:
            return

        finished = False
        while True:
            try:
                event = self.delete_queue.get_nowait()
            except queue.Empty:
                break

            if event[0] == "progress":
                _, idx, total, current_name = event
                self.count_label.config(
                    text=f"Đang xử lý: {idx}/{total}"
                )
                self.scan_status_label.config(
                    text=f"Đang xử lý ({idx}/{total}): {current_name}"
                )
            elif event[0] == "result":
                _, name, status, detail = event
                self.delete_results.append((name, status, detail))
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                try:
                    with LOG_FILE.open("a", encoding="utf-8") as file:
                        file.write(f"[{timestamp}] {name} | {status} | {detail}\n")
                except OSError as error:
                    self.delete_error = (
                        f"Không ghi được nhật ký {LOG_FILE}: {error}"
                    )

                if status == "FATAL":
                    self.delete_error = detail

                if status == "PROCESSED":
                    self.remove_conversation(name)
            elif event[0] == "fatal":
                self.delete_error = event[1]
            elif event[0] == "done":
                finished = True

        if not finished:
            self.root.after(100, self.check_delete_batch)
            return

        self.delete_queue = None
        self.delete_thread = None
        self.is_deleting = False
        self.set_controls_state("normal")
        self.update_count()

        results = self.delete_results
        if (
            isinstance(self.delete_error, ModuleNotFoundError)
            and self.delete_error.name == "pywinauto"
        ):
            self.scan_status_label.config(text="Thiếu thư viện pywinauto.")
            messagebox.showerror(
                "Thiếu thư viện pywinauto",
                "Bạn đang chạy Python không dùng virtualenv của project.\n\n"
                "Hãy chạy:\n"
                r".\Scripts\python.exe .\main.py",
                parent=self.root
            )
            return

        if isinstance(self.delete_error, Exception) and not results:
            self.scan_status_label.config(text="Không thể bắt đầu xử lý.")
            messagebox.showerror(
                "Không thể bắt đầu xử lý",
                str(self.delete_error),
                parent=self.root
            )
            return

        processed = sum(
            status == "PROCESSED"
            for _, status, _ in results
        )

        skipped = sum(
            status in ("SKIPPED", "CANCELLED")
            for _, status, _ in results
        )

        errors = sum(
            status in ("ERROR", "UNCERTAIN", "FATAL")
            for _, status, _ in results
        )

        self.scan_status_label.config(
            text=(
                f"Xong: đã xóa {processed} | "
                f"bỏ qua {skipped} | lỗi {errors}."
            )
        )

        summary = (
            f"Tổng số đã chọn: {self.delete_total}\n"
            f"Đã có kết quả: {len(results)}\n"
            f"Đã xác minh khỏi danh sách: {processed}\n"
            f"Bỏ qua: {skipped}\n"
            f"Lỗi hoặc chưa xác minh: {errors}\n"
            f"Chưa xử lý: {self.delete_total - len(results)}\n\n"
            f"Nhật ký:\n{LOG_FILE}"
        )

        if self.delete_error is not None:
            summary += f"\n\nCảnh báo: {self.delete_error}"
            messagebox.showwarning(
                "Xử lý chưa hoàn tất",
                summary,
                parent=self.root
            )
        else:
            messagebox.showinfo(
                "Hoàn thành",
                summary,
                parent=self.root
            )


if __name__ == "__main__":
    APP_MUTEX = ctypes.windll.kernel32.CreateMutexW(
        None,
        True,
        "Local\\ZaloStrangerCleanerSingleton"
    )
    already_running = ctypes.windll.kernel32.GetLastError() == 183

    if already_running:
        raise SystemExit(0)

    root = tk.Tk()
    app = ZaloCleaner(root)
    root.mainloop()
