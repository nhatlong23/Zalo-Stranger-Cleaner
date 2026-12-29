
import os
import re
import time
import unicodedata
from pathlib import Path
import sys

from pywinauto import Desktop
from pywinauto.controls.uiawrapper import UIAWrapper
from pywinauto.mouse import scroll
from pywinauto.uia_defines import IUIA
from pywinauto.uia_element_info import UIAElementInfo

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

SCROLL_AMOUNT = -5
WAIT_AFTER_SCROLL = 1.0
POLL_INTERVAL = 0.1
MAX_IDLE_ROUNDS = 5
MAX_SCROLL_STEPS = 200
UIA_AUTOMATION_ID_PROPERTY = 30011
TREE_SCOPE_DESCENDANTS = 4


def normalize_name(name):
    value = unicodedata.normalize("NFC", str(name))
    return re.sub(r"\s+", " ", value).strip()


def normalize_key(name):
    return normalize_name(name).casefold()


def append_new_conversations(conversations, seen, visible):
    previous_count = len(conversations)

    for name in visible:
        cleaned = normalize_name(name)
        key = cleaned.casefold()
        if cleaned and key not in seen:
            conversations.append(cleaned)
            seen.add(key)

    return len(conversations) - previous_count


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


def get_conversation_name(texts):
    ignored = {"...", "🔥", "📌", "🚀"}

    for text in texts:
        name = normalize_name(text)
        if name and name not in ignored and is_valid_conversation_name(name):
            return name

    return None


def find_by_automation_id(root, auto_id):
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


def get_zalo_window():
    windows = Desktop(backend="uia").windows(title_re=".*Zalo.*")

    for window in windows:
        try:
            if (
                window.is_visible()
                and window.window_text().strip().casefold() == "zalo"
            ):
                return window
        except Exception:
            continue

    raise RuntimeError("Không tìm thấy cửa sổ Zalo")


def get_conversation_grid(window):
    grid = find_by_automation_id(window, "conversationList")
    if grid is not None:
        return grid

    for control in window.descendants(control_type="DataGrid"):
        if control.element_info.automation_id == "conversationList":
            return control

    raise RuntimeError("Không tìm thấy conversationList trong cửa sổ Zalo.")


def get_visible_grid_bounds(window, grid):
    grid_rect = grid.rectangle()
    window_rect = window.rectangle()

    left = max(grid_rect.left, window_rect.left)
    top = max(grid_rect.top, window_rect.top)
    right = min(grid_rect.right, window_rect.right)
    bottom = min(grid_rect.bottom, window_rect.bottom)

    # Trong Zalo Electron, parent conversationListId là khung hiển thị thực tế.
    parent_fn = getattr(grid, "parent", None)
    if callable(parent_fn):
        try:
            parent = parent_fn()
            if parent is not None:
                p_rect = parent.rectangle()
                if p_rect.right > p_rect.left and p_rect.bottom > p_rect.top:
                    left = max(left, p_rect.left)
                    top = max(top, p_rect.top)
                    right = min(right, p_rect.right)
                    bottom = min(bottom, p_rect.bottom)
        except Exception:
            pass

    if right <= left or bottom <= top:
        raise RuntimeError("conversationList nằm ngoài vùng cửa sổ Zalo.")

    return (left, top, right, bottom)


def get_grid_rows(grid):
    children_fn = getattr(grid, "children", None)
    if callable(children_fn):
        try:
            rows = [
                item
                for item in children_fn()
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


def read_visible_conversations(window, grid=None):
    result = []
    if grid is None:
        grid = get_conversation_grid(window)

    left, top, right, bottom = get_visible_grid_bounds(window, grid)

    for group in get_grid_rows(grid):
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

            texts = []

            for item in group.descendants(control_type="Text"):
                name = normalize_name(item.window_text())

                if name:
                    texts.append(name)

            name = get_conversation_name(texts)

            if name:
                result.append(name)
        except Exception:
            continue

    return result


def wait_for_list_change(window, grid, previous_signature, timeout=WAIT_AFTER_SCROLL):
    deadline = time.monotonic() + timeout
    current = previous_signature

    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL)
        current = tuple(read_visible_conversations(window, grid))
        if current != previous_signature:
            return current

    return current


def scroll_to_top(window, grid):
    left, top, right, bottom = get_visible_grid_bounds(window, grid)
    coords = (int((left + right) / 2), int((top + bottom) / 2))
    previous = tuple(read_visible_conversations(window, grid))
    idle_steps = 0

    for _ in range(MAX_SCROLL_STEPS):
        scroll(coords=coords, wheel_dist=-SCROLL_AMOUNT)
        current = wait_for_list_change(window, grid, previous, timeout=1.0)

        if current == previous:
            idle_steps += 1
        else:
            idle_steps = 0

        if idle_steps >= 2:
            return

        previous = current

    raise RuntimeError("Không thể đưa danh sách hội thoại về đầu danh sách.")


def write_text_atomic(path, content):
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, path)


def scan():
    window = get_zalo_window()
    try:
        if window.is_minimized():
            window.restore()
    except Exception:
        pass
    window.set_focus()
    grid = get_conversation_grid(window)
    scroll_to_top(window, grid)

    conversations = []
    seen = set()
    idle_rounds = 0
    previous_signature = None

    print("Bắt đầu quét danh sách Người lạ...")
    print("Không thao tác chuột hoặc bàn phím trong lúc quét.\n")

    visible = read_visible_conversations(window, grid)

    while idle_rounds < MAX_IDLE_ROUNDS:
        new_count = append_new_conversations(
            conversations,
            seen,
            visible
        )

        print(
            f"Đang đọc: {len(visible)} | "
            f"Mới: {new_count} | "
            f"Tổng: {len(conversations)}"
        )

        signature = tuple(visible)
        if signature == previous_signature:
            idle_rounds += 1
        else:
            idle_rounds = 0
        previous_signature = signature

        if idle_rounds >= MAX_IDLE_ROUNDS:
            break

        left, top, right, bottom = get_visible_grid_bounds(window, grid)
        scroll(
            coords=(int((left + right) / 2), int((top + bottom) / 2)),
            wheel_dist=SCROLL_AMOUNT
        )
        visible = list(
            wait_for_list_change(window, grid, signature, timeout=WAIT_AFTER_SCROLL)
        )

    scroll_to_top(window, grid)
    output_file = BASE_DIR / "conversations.txt"
    content = "\n".join(conversations) + ("\n" if conversations else "")
    write_text_atomic(output_file, content)

    print("\nHoàn thành!")
    print(f"Tổng số tên thu thập: {len(conversations)}")
    print(f"Đã lưu: {output_file}")


if __name__ == "__main__":
    scan()
