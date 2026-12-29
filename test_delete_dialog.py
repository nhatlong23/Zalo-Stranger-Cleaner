
from pywinauto import Desktop
import time

desktop = Desktop(backend="uia")
zalo = desktop.window(title="Zalo")

print("1. Mở Zalo và chuyển sang tab Người lạ.")
print("2. Nhấn chuột phải vào MỘT hội thoại thử nghiệm.")
print("3. Chờ menu hiện ra...")
time.sleep(5)

items = [
    w for w in zalo.descendants()
    if w.window_text().strip() == "Xóa hội thoại"
]

if not items:
    print("KHÔNG tìm thấy mục Xóa hội thoại.")
    print("Hãy thử chạy lại và mở menu chuột phải.")
    raise SystemExit

print("Đã tìm thấy mục Xóa hội thoại.")

try:
    print("Đang mở hộp thoại xác nhận...")
    items[0].click_input()
except Exception as e:
    print("Không click được:", e)
    raise SystemExit

time.sleep(2)

print("\n===== THÔNG TIN SAU KHI CLICK =====")

for window in desktop.windows():
    try:
        if not window.is_visible():
            continue

        print("\nWINDOW:", window.window_text())

        for child in window.descendants():
            try:
                name = child.window_text().strip()
                if name:
                    print(
                        f"TYPE={child.element_info.control_type}"
                        f" | NAME={name}"
                        f" | RECT={child.rectangle()}"
                    )
            except Exception:
                pass

    except Exception:
        pass

print("\nĐÃ DỪNG. KHÔNG TỰ ĐỘNG XÁC NHẬN XÓA.")
