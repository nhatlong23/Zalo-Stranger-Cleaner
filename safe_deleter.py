
import re
import unicodedata

from pywinauto import Desktop
from pywinauto.controls.uiawrapper import UIAWrapper
from pywinauto.mouse import scroll
from pywinauto.timings import TimeoutError as UIATimeoutError
from pywinauto.timings import wait_until
from pywinauto.uia_defines import IUIA, NoPatternInterfaceError
from pywinauto.uia_element_info import UIAElementInfo
from comtypes import COMError

from conversation_scanner import get_conversation_name

SCROLL_STEP = 5
SCROLL_WAIT = 0.6
MAX_SCROLL_STEPS = 200
UIA_AUTOMATION_ID_PROPERTY = 30011
TREE_SCOPE_DESCENDANTS = 4

CONFIRM_TEXTS = (
    "Toàn bộ nội dung trò chuyện sẽ bị xóa vĩnh viễn.",
    "Bạn có chắc chắn muốn xóa?",
)


def normalize(value):
    value = unicodedata.normalize("NFC", str(value))
    return re.sub(r"\s+", " ", value).casefold().strip()


def get_control_text(item):
    try:
        text = (item.window_text() or "").strip()
    except Exception:
        text = ""
    if not text:
        try:
            text = (item.element_info.name or "").strip()
        except Exception:
            text = ""
    return text


def has_visible_rect(item):
    rect_fn = getattr(item, "rectangle", None)
    if rect_fn is None:
        return True
    try:
        rect = rect_fn()
        return rect.right > rect.left and rect.bottom > rect.top
    except Exception:
        return False


def find_by_automation_id(root, auto_id):
    """Tìm nhanh control theo AutomationId bằng UIA FindFirst."""
    element_info = getattr(root, "element_info", None)
    raw_element = getattr(element_info, "element", None)
    if raw_element is None:
        return None
    try:
        cond = IUIA().iuia.CreatePropertyCondition(
            UIA_AUTOMATION_ID_PROPERTY,
            auto_id
        )
        found = raw_element.FindFirst(TREE_SCOPE_DESCENDANTS, cond)
        if not found:
            return None
        return UIAWrapper(UIAElementInfo(found))
    except Exception:
        return None


def intersect_rects(a, b):
    return (
        max(a[0], b[0]),
        max(a[1], b[1]),
        min(a[2], b[2]),
        min(a[3], b[3]),
    )


def rect_to_tuple(rect):
    return (rect.left, rect.top, rect.right, rect.bottom)


class SafeZaloDeleter:

    def __init__(self):
        self.desktop = Desktop(backend="uia")
        self.window = self.get_zalo_window()

    # --------------------------------------------------
    # TÌM CỬA SỔ ZALO
    # --------------------------------------------------

    def get_zalo_window(self):
        windows = self.desktop.windows(title_re=".*Zalo.*")

        for window in windows:
            try:
                if (
                    window.is_visible()
                    and window.window_text().strip().casefold() == "zalo"
                ):
                    return window
            except Exception:
                continue

        raise RuntimeError("Không tìm thấy cửa sổ Zalo.")

    def refresh_window(self):
        self.window = self.get_zalo_window()

    def iter_zalo_windows(self):
        """Chỉ duyệt cửa sổ Zalo chính và các cửa sổ con cùng PID."""
        yielded = set()

        def window_key(win):
            try:
                return win.handle
            except Exception:
                return id(win)

        zalo_pid = None
        try:
            zalo_pid = self.window.process_id()
        except Exception:
            pass

        yielded.add(window_key(self.window))
        yield self.window

        if zalo_pid is None:
            return

        try:
            windows = self.desktop.windows()
        except Exception:
            return

        for top in windows:
            try:
                key = window_key(top)
                if key in yielded:
                    continue
                if top.is_visible() and top.process_id() == zalo_pid:
                    yielded.add(key)
                    yield top
            except Exception:
                continue

    # --------------------------------------------------
    # DANH SÁCH HỘI THOẠI
    # --------------------------------------------------

    def get_conversation_grid(self):
        grid = find_by_automation_id(self.window, "conversationList")
        if grid is not None:
            return grid

        grids = [
            item
            for item in self.window.descendants(
                control_type="DataGrid"
            )
            if item.element_info.automation_id == "conversationList"
        ]

        if not grids:
            raise RuntimeError(
                "Không tìm thấy danh sách hội thoại conversationList."
            )

        return grids[0]

    def get_visible_grid_bounds(self, grid):
        bounds = intersect_rects(
            rect_to_tuple(grid.rectangle()),
            rect_to_tuple(self.window.rectangle())
        )

        # Trong Zalo Electron, conversationList có rect ảo vượt ra ngoài
        # viewport (vd: top = -6681). Parent conversationListId mới là khung
        # hiển thị thực tế.
        parent_fn = getattr(grid, "parent", None)
        if callable(parent_fn):
            try:
                parent = parent_fn()
                if parent is not None:
                    parent_rect = rect_to_tuple(parent.rectangle())
                    if (
                        parent_rect[2] > parent_rect[0]
                        and parent_rect[3] > parent_rect[1]
                    ):
                        bounds = intersect_rects(bounds, parent_rect)
            except Exception:
                pass

        return bounds

    def get_grid_rows(self, grid):
        children_fn = getattr(grid, "children", None)
        if callable(children_fn):
            try:
                children = list(children_fn())
                rows = [
                    item
                    for item in children
                    if getattr(
                        getattr(item, "element_info", None),
                        "control_type",
                        "Group"
                    ) == "Group"
                ]
                if rows:
                    return rows
            except Exception:
                pass

        return list(grid.descendants(control_type="Group"))

    def extract_row_name(self, group):
        texts = []
        for item in group.descendants(control_type="Text"):
            try:
                text = item.window_text()
            except Exception:
                continue
            if text and text.strip():
                texts.append(text.strip())
        return get_conversation_name(texts)

    def get_visible_conversations(self, grid=None):
        if grid is None:
            grid = self.get_conversation_grid()

        result = []
        left, top, right, bottom = self.get_visible_grid_bounds(grid)

        for group in self.get_grid_rows(grid):
            try:
                rect = group.rectangle()

                if not (
                    rect.left >= left - 2
                    and rect.right <= right + 2
                    and rect.top >= top - 2
                    and rect.bottom <= bottom + 2
                    and rect.height() >= 30
                ):
                    continue

                name = self.extract_row_name(group)

                if name:
                    result.append({
                        "name": name,
                        "normalized": normalize(name),
                        "control": group,
                    })

            except Exception:
                continue

        return result

    def find_conversation_in_items(self, target_name, conversations):
        target = normalize(target_name)

        matches = [
            item
            for item in conversations
            if item["normalized"] == target
        ]

        if len(matches) == 0:
            return (
                None,
                "Hội thoại không nằm trong vùng danh sách đang hiển thị. "
                "Hãy cuộn đến hội thoại rồi thử lại."
            )

        if len(matches) > 1:
            return None, "Có nhiều hội thoại trùng tên, không thể xác định."

        return matches[0]["control"], None

    def find_visible_conversation(self, target_name):
        return self.find_conversation_in_items(
            target_name,
            self.get_visible_conversations()
        )

    def scroll_find_conversation(self, target_name, grid):
        left, top, right, bottom = self.get_visible_grid_bounds(grid)

        if right <= left or bottom <= top:
            return None, "conversationList nằm ngoài vùng cửa sổ Zalo."

        coords = (int((left + right) / 2), int((top + bottom) / 2))
        conversations = self.get_visible_conversations(grid)
        control, error = self.find_conversation_in_items(
            target_name,
            conversations
        )
        if control is not None or error == (
            "Có nhiều hội thoại trùng tên, không thể xác định."
        ):
            return control, error

        for direction in ("down", "up"):
            previous_signature = tuple(
                item["normalized"] for item in conversations
            )
            idle_steps = 0

            for _ in range(MAX_SCROLL_STEPS):
                wheel_dist = -SCROLL_STEP if direction == "down" else SCROLL_STEP
                scroll(coords=coords, wheel_dist=wheel_dist)

                try:
                    conversations = wait_until(
                        SCROLL_WAIT,
                        0.1,
                        lambda: self.get_visible_conversations(grid),
                        value=previous_signature,
                        op=lambda items, expected: tuple(
                            item["normalized"] for item in items
                        ) != expected
                    )
                except UIATimeoutError as timeout:
                    conversations = timeout.function_value

                control, error = self.find_conversation_in_items(
                    target_name,
                    conversations
                )
                if control is not None or error == (
                    "Có nhiều hội thoại trùng tên, không thể xác định."
                ):
                    return control, error

                signature = tuple(
                    item["normalized"] for item in conversations
                )
                if signature == previous_signature:
                    idle_steps += 1
                else:
                    idle_steps = 0

                if idle_steps >= 2:
                    break

                previous_signature = signature

        return (
            None,
            "Không tìm thấy hội thoại sau khi cuộn danh sách. "
            "Hãy quét lại danh sách và thử lại."
        )

    def _scroll_candidate_into_view(self, candidate):
        # Lưu ý: iface_scroll_item là @lazy_property trong pywinauto,
        # không được gọi như hàm iface_scroll_item().
        candidate.iface_scroll_item.ScrollIntoView()

    def find_conversation(self, target_name):
        target = normalize(target_name)
        control, error = self.find_visible_conversation(target_name)

        if error == "Có nhiều hội thoại trùng tên, không thể xác định.":
            return None, error

        grid = self.get_conversation_grid()
        matches = []

        for group in self.get_grid_rows(grid):
            try:
                name = self.extract_row_name(group)
                if name and normalize(name) == target:
                    matches.append(group)
            except Exception:
                continue

        if len(matches) > 1:
            return None, "Có nhiều hội thoại trùng tên, không thể xác định."

        if control is not None:
            return control, None

        if matches:
            candidate = matches[0]
        else:
            try:
                candidate = grid.get_item(target_name)
            except (
                NoPatternInterfaceError,
                UIATimeoutError,
                ValueError,
                IndexError,
                COMError
            ):
                return self.scroll_find_conversation(target_name, grid)

        if candidate is None:
            return self.scroll_find_conversation(target_name, grid)

        try:
            candidate_name = self.extract_row_name(candidate)
            if not candidate_name:
                raw_name = (candidate.window_text() or "").strip()
                if raw_name:
                    candidate_name = get_conversation_name([raw_name])
        except Exception as error:
            return None, f"Không đọc được tên mục trong danh sách: {error}"

        if not candidate_name or normalize(candidate_name) != target:
            return self.scroll_find_conversation(target_name, grid)

        control, error = self.find_visible_conversation(target_name)
        if control is not None:
            return control, None
        if error == "Có nhiều hội thoại trùng tên, không thể xác định.":
            return None, error

        try:
            self._scroll_candidate_into_view(candidate)
        except (NoPatternInterfaceError, AttributeError, COMError):
            return self.scroll_find_conversation(target_name, grid)

        try:
            control, error = wait_until(
                3,
                0.1,
                lambda: self.find_visible_conversation(target_name),
                value=True,
                op=lambda result, expected: (
                    result[0] is not None
                    or result[1] == (
                        "Có nhiều hội thoại trùng tên, không thể xác định."
                    )
                )
            )
        except UIATimeoutError:
            return self.scroll_find_conversation(target_name, grid)

        if control is None:
            return None, error

        return control, error

    # --------------------------------------------------
    # XÁC MINH TIÊU ĐỀ HỘI THOẠI
    # --------------------------------------------------

    def get_header_controls(self, target_name):
        """
        Tìm trực tiếp hai nhãn cần xác minh trong vùng tiêu đề hội thoại.
        Dùng normalize() để xử lý non-breaking space (\\xa0) và NFC/NFD.
        """
        expected_targets = {
            normalize(target_name),
            normalize("NGƯỜI LẠ"),
        }
        result = []

        header = find_by_automation_id(self.window, "header")
        if header is not None:
            for item in header.descendants(control_type="Text"):
                try:
                    name = (item.window_text() or "").strip()
                    norm = normalize(name)
                    if not name or norm not in expected_targets:
                        continue
                    rect = item.rectangle()
                    if rect.width() > 0 and rect.height() > 0:
                        result.append({
                            "name": name,
                            "normalized": norm,
                            "rect": rect,
                            "control": item,
                        })
                except Exception:
                    continue
            return result

        # Fallback nếu Zalo đổi automation_id='header'
        grid = self.get_conversation_grid()
        _, grid_top, grid_right, _ = self.get_visible_grid_bounds(grid)
        window_rect = self.window.rectangle()

        for item in self.window.descendants(control_type="Text"):
            try:
                name = (item.window_text() or "").strip()
                norm = normalize(name)
                if not name or norm not in expected_targets:
                    continue
                rect = item.rectangle()
                if (
                    rect.left >= grid_right - 20
                    and rect.right <= window_rect.right + 10
                    and rect.top >= window_rect.top - 5
                    and rect.top <= grid_top + 40
                    and rect.width() > 0
                    and rect.height() > 0
                ):
                    result.append({
                        "name": name,
                        "normalized": norm,
                        "rect": rect,
                        "control": item,
                    })
            except Exception:
                continue

        return result

    def verify_stranger_header(self, target_name):
        controls = self.get_header_controls(target_name)

        target = normalize(target_name)

        name_controls = [
            item
            for item in controls
            if item["normalized"] == target
        ]

        stranger_controls = [
            item
            for item in controls
            if item["normalized"] == normalize("NGƯỜI LẠ")
        ]

        if not name_controls:
            return False, "Không tìm thấy tên trong tiêu đề hội thoại."

        if not stranger_controls:
            return False, "Không tìm thấy nhãn NGƯỜI LẠ trong tiêu đề."

        # Hai thành phần phải nằm gần nhau cả chiều dọc lẫn chiều ngang
        # trong cùng vùng tiêu đề.
        for name_item in name_controls:
            name_rect = name_item["rect"]
            for stranger_item in stranger_controls:
                stranger_rect = stranger_item["rect"]
                if (
                    abs(name_rect.top - stranger_rect.top) <= 100
                    and abs(name_rect.left - stranger_rect.left) <= 180
                ):
                    return True, "Đã xác minh tên và nhãn NGƯỜI LẠ."

        return False, "Tên và nhãn NGƯỜI LẠ không cùng vùng tiêu đề."

    # --------------------------------------------------
    # TÌM CONTROL CHÍNH XÁC
    # --------------------------------------------------

    def find_exact_text(self, name, root=None):
        if root is None:
            root = self.window

        expected = normalize(name)

        for item in root.descendants():
            try:
                # Kiểm tra text trước để tránh gọi COM is_visible/is_enabled/rectangle trên mọi control.
                if normalize(get_control_text(item)) != expected:
                    continue
                if (
                    item.is_visible()
                    and item.is_enabled()
                    and has_visible_rect(item)
                ):
                    return item

            except Exception:
                continue

        return None

    def find_context_delete_item(self):
        """
        Tìm đúng mục Xóa hội thoại trong menu chuột phải của Zalo.
        """
        for top in self.iter_zalo_windows():
            try:
                item = self.find_exact_text(
                    "Xóa hội thoại",
                    root=top
                )

                if item:
                    return item

            except Exception:
                continue

        return None

    # --------------------------------------------------
    # HỘP THOẠI XÁC NHẬN
    # --------------------------------------------------

    def _find_dialog_container(self, msg_item, window_root):
        """Leo ngược lên từ text xác nhận để lấy đúng modal dialog chứa cả 2 nút."""
        normalized_confirms = tuple(normalize(t) for t in CONFIRM_TEXTS)
        current = msg_item
        parent_fn = getattr(current, "parent", None)
        if not callable(parent_fn):
            return window_root

        for _ in range(8):
            try:
                parent = current.parent()
            except Exception:
                break
            if parent is None:
                break

            try:
                texts = []
                available_buttons = set()
                for child in parent.descendants():
                    try:
                        text = normalize(get_control_text(child))
                        if not text:
                            continue
                        if not child.is_visible() or not has_visible_rect(child):
                            continue
                        texts.append(text)
                        if text in ("xóa", "không") and child.is_enabled():
                            available_buttons.add(text)
                    except Exception:
                        continue

                joined = " ".join(texts)
                if (
                    any(req in joined for req in normalized_confirms)
                    and {"xóa", "không"}.issubset(available_buttons)
                ):
                    return parent
            except Exception:
                pass

            current = parent

        return window_root

    def get_confirmation_dialog(self):
        """
        Tìm đúng hộp thoại xác nhận xóa trong cửa sổ Zalo.
        Thu hẹp phạm vi về modal container thay vì toàn bộ cửa sổ Zalo.
        """
        normalized_confirms = tuple(normalize(t) for t in CONFIRM_TEXTS)

        for top in self.iter_zalo_windows():
            try:
                texts = []
                available_buttons = set()
                confirm_item = None

                for item in top.descendants():
                    try:
                        # Đọc text trước khi gọi is_visible/rectangle để giảm số lệnh COM.
                        text = normalize(get_control_text(item))
                        if not text:
                            continue

                        is_confirm_text = any(
                            req in text for req in normalized_confirms
                        )
                        is_action_btn = text in ("xóa", "không")
                        if not is_confirm_text and not is_action_btn:
                            continue

                        if not item.is_visible() or not has_visible_rect(item):
                            continue

                        texts.append(text)
                        if confirm_item is None and is_confirm_text:
                            confirm_item = item
                        if is_action_btn and item.is_enabled():
                            available_buttons.add(text)
                    except Exception:
                        continue

                dialog_text = " ".join(texts)
                has_confirmation_message = any(
                    req in dialog_text
                    for req in normalized_confirms
                )

                if (
                    has_confirmation_message
                    and {"xóa", "không"}.issubset(available_buttons)
                ):
                    if confirm_item is not None:
                        return self._find_dialog_container(confirm_item, top)
                    return top

            except Exception:
                continue

        return None

    def confirmation_message_present(self, dialog):
        texts = []

        for item in dialog.descendants():
            try:
                if not item.is_visible():
                    continue

                text = get_control_text(item)
                if text:
                    texts.append(normalize(text))
            except Exception:
                continue

        dialog_text = " ".join(texts)
        return any(
            normalize(required) in dialog_text
            for required in CONFIRM_TEXTS
        )

    def is_confirmation_dialog_open(self, dialog):
        try:
            return (
                dialog.is_visible()
                and self.confirmation_message_present(dialog)
            )
        except (COMError, AttributeError, RuntimeError):
            # Modal DOM đã bị gỡ khỏi cây UIA -> hộp thoại đã đóng.
            return False

    def get_dialog_buttons(self, dialog):
        buttons = {}

        for item in dialog.descendants():
            try:
                name = normalize(get_control_text(item))
                if (
                    name in ("không", "xóa")
                    and item.is_visible()
                    and item.is_enabled()
                    and has_visible_rect(item)
                ):
                    is_button = (
                        item.element_info.control_type == "Button"
                    )
                    current = buttons.get(name)

                    if current is None or (
                        is_button
                        and current.element_info.control_type != "Button"
                    ):
                        buttons[name] = item
            except Exception:
                continue

        return buttons.get("không"), buttons.get("xóa")

    def activate_confirm_button(self, button):
        if button.element_info.control_type != "Button":
            button.click_input()
            return False

        try:
            button.invoke()
            return True
        except (NoPatternInterfaceError, COMError):
            button.click_input()
            return False

    def close_confirmation_safely(self, dialog):
        cancel_button, _ = self.get_dialog_buttons(dialog)

        if cancel_button is None:
            return False

        used_invoke = self.activate_confirm_button(cancel_button)

        try:
            wait_until(
                2,
                0.1,
                lambda: not self.is_confirmation_dialog_open(dialog)
            )
            return True
        except UIATimeoutError:
            pass

        # Trong Electron, Invoke() đôi khi không kích hoạt React onClick.
        if used_invoke:
            try:
                if self.is_confirmation_dialog_open(dialog):
                    cancel_button.click_input()
                    wait_until(
                        2,
                        0.1,
                        lambda: not self.is_confirmation_dialog_open(dialog)
                    )
                    return True
            except (UIATimeoutError, COMError, RuntimeError):
                return not self.is_confirmation_dialog_open(dialog)

        return False

    # --------------------------------------------------
    # XÓA MỘT HỘI THOẠI
    # --------------------------------------------------

    def delete_one(self, target_name, ask_confirmation):
        stage = "kết nối cửa sổ Zalo"
        dialog = None
        try:
            self.refresh_window()
            try:
                if self.window.is_minimized():
                    self.window.restore()
            except Exception:
                pass
            self.window.set_focus()

            stage = "tìm và cuộn đến hội thoại đã chọn"
            group, error = self.find_conversation(
                target_name
            )

            if group is None:
                return "SKIPPED", error

            stage = "mở hội thoại"
            group.click_input()

            stage = "xác minh tên và nhãn NGƯỜI LẠ"
            try:
                valid, reason = wait_until(
                    3,
                    0.1,
                    lambda: self.verify_stranger_header(target_name),
                    value=True,
                    op=lambda result, expected: result[0]
                )
            except UIATimeoutError as error:
                valid, reason = getattr(
                    error,
                    "function_value",
                    (False, "Hết thời gian chờ xác minh tiêu đề hội thoại.")
                )

            if not valid:
                return "SKIPPED", reason

            stage = "tìm lại hội thoại trước khi mở menu"
            group, error = self.find_visible_conversation(
                target_name
            )

            if group is None:
                return "SKIPPED", error

            stage = "mở menu chuột phải"
            group.click_input(button="right")

            stage = "tìm mục Xóa hội thoại trong menu"
            try:
                delete_item = wait_until(
                    3.5,
                    0.1,
                    self.find_context_delete_item,
                    op=lambda item, expected: item is not None
                )
            except UIATimeoutError:
                return "ERROR", "Không tìm thấy mục Xóa hội thoại."

            stage = "mở mục Xóa hội thoại"
            delete_item.click_input()

            stage = "xác minh hộp thoại xác nhận"
            try:
                dialog = wait_until(
                    3.5,
                    0.1,
                    self.get_confirmation_dialog,
                    op=lambda item, expected: item is not None
                )
            except UIATimeoutError:
                return (
                    "ERROR",
                    "Không xác minh được hộp thoại xác nhận."
                )

            stage = "kiểm tra nút Không và Xóa"
            cancel_button, confirm_button = (
                self.get_dialog_buttons(dialog)
            )

            if cancel_button is None or confirm_button is None:
                closed_safely = self.close_confirmation_safely(dialog)
                if not closed_safely:
                    return (
                        "FATAL",
                        "Không tìm thấy đủ hai nút Không và Xóa, "
                        "đồng thời không thể đóng hộp thoại."
                    )
                return (
                    "ERROR",
                    "Không tìm thấy đủ hai nút Không và Xóa."
                )

            stage = "chờ xác nhận của người dùng"
            approved = ask_confirmation(target_name)

            if not approved:
                if not self.close_confirmation_safely(dialog):
                    return (
                        "FATAL",
                        "Không thể đóng hộp thoại xác nhận sau khi hủy."
                    )

                return (
                    "CANCELLED",
                    "Người dùng không đồng ý xóa."
                )

            stage = "kiểm tra hộp thoại trước khi xác nhận xóa"
            if not (
                dialog.is_visible()
                and confirm_button.is_visible()
                and confirm_button.is_enabled()
            ):
                return (
                    "ERROR",
                    "Hộp thoại xác nhận đã biến mất hoặc nút Xóa không còn khả dụng."
                )

            stage = "gửi xác nhận xóa"
            used_invoke = self.activate_confirm_button(confirm_button)

            stage = "chờ hộp thoại xác nhận đóng"
            closed = False
            try:
                wait_until(
                    2,
                    0.1,
                    lambda: not self.is_confirmation_dialog_open(dialog)
                )
                closed = True
            except UIATimeoutError:
                closed = False

            # Trong Electron, Invoke() đôi khi không kích hoạt sự kiện click.
            if not closed and used_invoke:
                try:
                    if (
                        self.is_confirmation_dialog_open(dialog)
                        and confirm_button.is_visible()
                        and confirm_button.is_enabled()
                    ):
                        confirm_button.click_input()
                        wait_until(
                            2,
                            0.1,
                            lambda: not self.is_confirmation_dialog_open(dialog)
                        )
                        closed = True
                except (UIATimeoutError, COMError, RuntimeError):
                    closed = not self.is_confirmation_dialog_open(dialog)

            if not closed:
                closed_safely = self.close_confirmation_safely(dialog)
                detail = (
                    "Nút Xóa không đóng hộp thoại xác nhận."
                )
                if not closed_safely:
                    detail += " Không thể đóng hộp thoại bằng nút Không."
                    return "FATAL", detail
                return "ERROR", detail

            stage = "chờ Zalo cập nhật danh sách"
            try:
                wait_until(
                    4,
                    0.1,
                    lambda: self.find_visible_conversation(target_name)[0] is None
                )
            except UIATimeoutError:
                return (
                    "UNCERTAIN",
                    "Hội thoại vẫn xuất hiện hoặc Zalo chưa cập nhật."
                )

            return (
                "PROCESSED",
                "Hội thoại không còn trong vùng danh sách hiển thị. "
                "Cần kiểm tra lại trên Zalo để xác nhận."
            )

        except Exception as error:
            cleanup_detail = ""
            cleanup_failed = False
            if dialog is not None:
                try:
                    if (
                        self.is_confirmation_dialog_open(dialog)
                        and not self.close_confirmation_safely(dialog)
                    ):
                        cleanup_failed = True
                        cleanup_detail = (
                            " Không thể đóng hộp thoại xác nhận đang mở."
                        )
                except Exception as cleanup_error:
                    cleanup_failed = True
                    cleanup_detail = (
                        " Lỗi khi đóng hộp thoại xác nhận: "
                        f"{cleanup_error}"
                    )

            return (
                "FATAL" if cleanup_failed else "ERROR",
                f"Lỗi khi {stage}: {type(error).__name__}: {error}"
                f"{cleanup_detail}"
            )
