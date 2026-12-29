
from pywinauto import Desktop
from pathlib import Path

output = []

print("=== ZALO UI INSPECTOR ===")

desktop = Desktop(backend="uia")

for win in desktop.windows():
    title = win.window_text()

    if "zalo" not in title.lower():
        continue

    print(f"\nFound window: {title}")
    rect = win.rectangle()

    output.append(f"WINDOW: {title}")
    output.append(f"SIZE: {rect}")

    try:
        for control in win.descendants():
            try:
                if not control.is_visible():
                    continue

                r = control.rectangle()

                if r.left > rect.left + 550:
                    continue

                name = control.window_text().strip()
                ctype = control.element_info.control_type
                auto_id = control.element_info.automation_id

                if name or ctype:
                    output.append(
                        f"TYPE={ctype} | NAME={name} | "
                        f"AUTO_ID={auto_id} | RECT={r}"
                    )

            except Exception:
                continue

    except Exception as e:
        output.append(f"ERROR: {e}")

path = Path.home() / "Desktop" / "zalo_ui.txt"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text("\n".join(output), encoding="utf-8")

print(f"\nSaved report: {path}")
print(f"Total controls: {len(output)}")
