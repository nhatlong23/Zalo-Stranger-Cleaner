import time
from pywinauto import Desktop

desktop = Desktop(backend="uia")
zalo = desktop.window(title="Zalo")

print("Đang kiểm tra hộp thoại xác nhận...")

# Chỉ kiểm tra nội dung trong cửa sổ Zalo
for item in zalo.descendants():
    try:
        name = item.window_text().strip()

        if name in [
            "Xác nhận",
            "Toàn bộ nội dung trò chuyện sẽ bị xóa vĩnh viễn.",
            "Bạn có chắc chắn muốn xóa?",
            "Không",
            "Xóa"
        ]:
            print(
                f"NAME={name!r} "
                f"TYPE={item.element_info.control_type} "
                f"RECT={item.rectangle()}"
            )

    except Exception:
        pass

print("\nHoàn tất kiểm tra.")