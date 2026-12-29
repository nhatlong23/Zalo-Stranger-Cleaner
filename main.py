
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
from pathlib import Path
import os
import queue
import re
import subprocess
import sys
import threading
import unicodedata


BASE_DIR = Path(__file__).parent
DATA_FILE = BASE_DIR / "conversations.txt"
LOG_FILE = BASE_DIR / "delete_log.txt"
SCAN_LOG_FILE = BASE_DIR / "scan_log.txt"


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

        self.root.title("Zalo Stranger Cleaner")
        self.root.geometry("600x750")
        self.root.minsize(450, 500)

        self.root.option_add(
            "*Entry*font",
            ("Arial", 11)
        )

        self.items = []
        self.filtered_items = []
        self.vars = {}
        self.search_job = None
        self.is_deleting = False
        self.is_scanning = False
        self.scan_process = None
        self.scan_log_handle = None
        self.normalized_items = []
        self.item_rows = {}
        self.delete_queue = None
        self.delete_thread = None
        self.delete_results = []
        self.delete_error = None
        self.delete_total = 0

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

        # Danh sách hội thoại.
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
            highlightthickness=0
        )

        self.scrollbar = ttk.Scrollbar(
            container,
            orient="vertical",
            command=self.canvas.yview
        )

        self.list_frame = ttk.Frame(
            self.canvas
        )

        self.canvas_window = self.canvas.create_window(
            (0, 0),
            window=self.list_frame,
            anchor="nw"
        )

        self.canvas.configure(
            yscrollcommand=self.scrollbar.set
        )

        self.list_frame.bind(
            "<Configure>",
            self.update_scroll_region
        )

        self.canvas.bind(
            "<Configure>",
            self.resize_list
        )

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
    # CUỘN DANH SÁCH
    # --------------------------------------------------

    def update_scroll_region(self, event=None):
        self.canvas.configure(
            scrollregion=self.canvas.bbox("all")
        )

    def resize_list(self, event):
        self.canvas.itemconfigure(
            self.canvas_window,
            width=event.width
        )

    def on_mousewheel(self, event):

        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()

        left = self.canvas.winfo_rootx()
        right = left + self.canvas.winfo_width()

        top = self.canvas.winfo_rooty()
        bottom = top + self.canvas.winfo_height()

        if not (
            left <= x <= right
            and top <= y <= bottom
        ):
            return

        if self.canvas.yview() == (0.0, 1.0):
            return

        if event.delta:
            units = -int(event.delta / 120)

            if units == 0:
                units = -1 if event.delta > 0 else 1

            self.canvas.yview_scroll(
                units,
                "units"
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

        selected_names = {
            key
            for key, var in self.vars.items()
            if var.get()
        }

        names = []
        normalized_items = []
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

        self.vars = {
            key: tk.BooleanVar(value=key in selected_names)
            for key in self.normalized_items
        }

        self.build_item_rows()
        self.filter_items()

    def build_item_rows(self):
        for row in self.item_rows.values():
            row.destroy()

        self.item_rows = {}

        for name, key in zip(self.items, self.normalized_items):
            row = ttk.Frame(self.list_frame)
            ttk.Checkbutton(
                row,
                text=name,
                variable=self.vars[key],
                command=self.update_count
            ).pack(
                anchor="w",
                padx=8
            )
            self.item_rows[key] = row

    def start_scan(self):
        if self.is_scanning or self.is_deleting:
            return

        scanner = BASE_DIR / "conversation_scanner.py"
        venv_python = BASE_DIR / "Scripts" / "python.exe"
        python = venv_python if venv_python.exists() else Path(sys.executable)

        self.is_scanning = True
        self.set_controls_state("disabled")
        self.scan_status_label.config(
            text="Đang quét... Hãy mở Zalo ở tab Người lạ và không thao tác."
        )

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

        self.filtered_items = [
            key
            for key in self.normalized_items
            if keyword in key
        ]

        for row in self.item_rows.values():
            row.pack_forget()

        for key in self.filtered_items:
            self.item_rows[key].pack(fill="x", pady=2)

        if reset_scroll:
            self.canvas.yview_moveto(0)

        self.root.after_idle(
            self.update_scroll_region
        )

        self.update_count()

    # --------------------------------------------------
    # CHỌN HỘI THOẠI
    # --------------------------------------------------

    def select_all(self):

        for key in self.filtered_items:
            self.vars[key].set(True)

        self.update_count()

    def deselect_all(self):

        for key in self.filtered_items:
            self.vars[key].set(False)

        self.update_count()

    def update_count(self):

        selected = sum(
            var.get()
            for var in self.vars.values()
        )

        self.count_label.config(
            text=f"Đã chọn: {selected} / {len(self.items)}"
        )

    def get_selected(self):

        return [
            name
            for name, key in zip(self.items, self.normalized_items)
            if self.vars[key].get()
        ]

    def remove_conversation(self, name):
        target = normalize_text(name)
        if target not in self.item_rows:
            return

        # Gỡ trực tiếp widget của dòng đã xóa thay vì dựng lại toàn bộ danh sách.
        row = self.item_rows.pop(target)
        row.destroy()
        self.vars.pop(target, None)

        kept_items = []
        kept_keys = []
        for item, key in zip(self.items, self.normalized_items):
            if key == target:
                continue
            kept_items.append(item)
            kept_keys.append(key)

        self.items = kept_items
        self.normalized_items = kept_keys
        self.filtered_items = [
            key
            for key in self.filtered_items
            if key != target
        ]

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

        self.root.after_idle(self.update_scroll_region)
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

    root = tk.Tk()

    app = ZaloCleaner(root)

    root.mainloop()
