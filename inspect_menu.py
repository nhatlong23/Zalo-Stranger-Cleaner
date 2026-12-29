
from pywinauto import Desktop
import time

print("Đang kết nối Zalo...")
zalo = Desktop(backend="uia").window(title="Zalo")
zalo.set_focus()

print("Hãy nhấn chuột phải vào một hội thoại Người lạ.")
print("Chờ 5 giây để đọc menu...\n")

time.sleep(5)

for w in Desktop(backend="uia").windows():
    try:
        if w.is_visible():
            print(f"\nWINDOW: {w.window_text()}")
            for child in w.descendants():
                try:
                    text = child.window_text().strip()
                    if text:
                        print(
                            f"TYPE={child.element_info.control_type}"
                            f" | NAME={text}"
                            f" | RECT={child.rectangle()}"
                        )
                except Exception:
                    pass
    except Exception:
        pass
