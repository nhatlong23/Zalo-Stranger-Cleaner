
import pyautogui
from pathlib import Path

output = Path.home() / "Desktop" / "zalo_screen.png"

image = pyautogui.screenshot()
image.save(output)

print(f"Screenshot saved: {output}")
print(f"Resolution: {image.size}")
