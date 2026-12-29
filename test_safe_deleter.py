import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from comtypes import COMError
from safe_deleter import SafeZaloDeleter, UIATimeoutError


class FakeText:
    def __init__(self, value):
        self.value = value

    def window_text(self):
        return self.value

    def is_visible(self):
        return True


class FakeRect:
    left = 0
    top = 0
    right = 400
    bottom = 700

    def height(self):
        return self.bottom - self.top


class FakeRow:
    def __init__(self, name, text_values=None):
        self.name = name
        self.text_values = text_values or ([name] if name else [])
        self.scroll_pattern = Mock()
        self.click_input = Mock()

    def descendants(self, control_type=None):
        if control_type == "Text":
            return [FakeText(text) for text in self.text_values]
        return []

    def rectangle(self):
        return FakeRect()

    def window_text(self):
        return ""

    @property
    def iface_scroll_item(self):
        return self.scroll_pattern


class FakeGrid:
    def __init__(self, groups=(), item=None):
        self.groups = groups
        self.get_item = Mock(return_value=item)

    def descendants(self, control_type=None):
        return list(self.groups)

    def rectangle(self):
        return FakeRect()


class FakeDialog:
    def __init__(self):
        self.visible = True
        self.confirmation_message = True
        self.close = Mock(side_effect=self.close_dialog)

    def close_dialog(self):
        self.visible = False
        self.confirmation_message = False

    def is_visible(self):
        return self.visible

    def descendants(self):
        if self.confirmation_message:
            return [
                FakeText(
                    "Toàn bộ nội dung trò chuyện sẽ bị xóa vĩnh viễn."
                )
            ]
        return []


class FakeButton:
    def __init__(self, click_action=None, control_type="Button"):
        self.element_info = SimpleNamespace(control_type=control_type)
        self.click_action = click_action
        self.invoke = Mock(side_effect=self.invoke_action)
        self.click_input = Mock(side_effect=self.invoke_action)

    def invoke_action(self):
        if self.click_action:
            self.click_action()

    def is_visible(self):
        return True

    def is_enabled(self):
        return True


class FindConversationTests(unittest.TestCase):
    def make_deleter(self, grid, visible_results):
        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.get_conversation_grid = Mock(return_value=grid)
        deleter.find_visible_conversation = Mock(
            side_effect=visible_results
        )
        return deleter

    def test_visible_match_uses_same_name_extraction_as_scanner(self):
        row = FakeRow("Mun", ["🔥", "Mun"])
        grid = FakeGrid(groups=[row])
        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.window = Mock()
        deleter.window.rectangle.return_value = FakeRect()

        items = deleter.get_visible_conversations(grid)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "Mun")
        self.assertEqual(items[0]["normalized"], "mun")
        self.assertIs(items[0]["control"], row)

    def test_scrolls_exact_offscreen_match_into_view(self):
        row = FakeRow("Nhi Nhi")
        grid = FakeGrid(item=row)
        deleter = self.make_deleter(
            grid,
            [
                (None, "not visible"),
                (None, "not visible"),
                (row, None),
            ]
        )

        with patch(
            "safe_deleter.wait_until",
            side_effect=lambda timeout, interval, function, **kwargs: function()
        ):
            control, error = deleter.find_conversation("Nhi Nhi")

        self.assertIs(control, row)
        self.assertIsNone(error)
        row.scroll_pattern.ScrollIntoView.assert_called_once()

    def test_refuses_duplicate_names_in_the_list(self):
        grid = FakeGrid(groups=[FakeRow("Lan"), FakeRow("Lan")])
        deleter = self.make_deleter(grid, [(None, "not visible")])

        control, error = deleter.find_conversation("Lan")

        self.assertIsNone(control)
        self.assertEqual(
            error,
            "Có nhiều hội thoại trùng tên, không thể xác định."
        )
        grid.get_item.assert_not_called()

    def test_refuses_unverified_item_name(self):
        row = FakeRow("Other")
        grid = FakeGrid(item=row)
        deleter = self.make_deleter(grid, [(None, "not visible")])
        deleter.scroll_find_conversation = Mock(
            return_value=(None, "not found")
        )

        control, error = deleter.find_conversation("Lan")

        self.assertIsNone(control)
        self.assertEqual(error, "not found")
        row.scroll_pattern.ScrollIntoView.assert_not_called()
        deleter.scroll_find_conversation.assert_called_once_with(
            "Lan",
            grid
        )

    def test_handles_pywinauto_timeout_while_scrolling(self):
        row = FakeRow("Lan")
        grid = FakeGrid(item=row)
        deleter = self.make_deleter(
            grid,
            [
                (None, "not visible"),
                (None, "not visible"),
            ]
        )
        deleter.scroll_find_conversation = Mock(
            return_value=(None, "not found")
        )

        with patch(
            "safe_deleter.wait_until",
            side_effect=UIATimeoutError("timed out")
        ):
            control, error = deleter.find_conversation("Lan")

        self.assertIsNone(control)
        self.assertEqual(error, "not found")
        deleter.scroll_find_conversation.assert_called_once_with(
            "Lan",
            grid
        )

    def test_scroll_search_finds_target_after_initial_view(self):
        row = FakeRow("Lan")
        grid = FakeGrid()
        deleter = self.make_deleter(
            grid,
            [(None, "not visible")]
        )
        deleter.window = Mock()
        deleter.window.rectangle.return_value = FakeRect()
        deleter.get_visible_conversations = Mock(
            side_effect=[
                [],
                [{"normalized": "lan", "control": row}],
            ]
        )

        def fake_wait_until(timeout, interval, function, **kwargs):
            result = function()
            if kwargs["op"](result, kwargs["value"]):
                return result

            error = UIATimeoutError("timed out")
            error.function_value = result
            raise error

        with patch("safe_deleter.scroll") as mock_scroll:
            with patch(
                "safe_deleter.wait_until",
                side_effect=fake_wait_until
            ):
                control, error = deleter.find_conversation("Lan")

        self.assertIs(control, row)
        self.assertIsNone(error)
        mock_scroll.assert_called_once_with(
            coords=(200, 350),
            wheel_dist=-5
        )

    def test_header_wait_timeout_is_reported_as_unverified(self):
        row = FakeRow("Lan")
        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.refresh_window = Mock()
        deleter.window = Mock()
        deleter.find_conversation = Mock(return_value=(row, None))
        deleter.verify_stranger_header = Mock()
        timeout = UIATimeoutError("timed out")
        timeout.function_value = (False, "Không tìm thấy tên trong tiêu đề.")

        with patch("safe_deleter.wait_until", side_effect=timeout):
            status, detail = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "SKIPPED")
        self.assertEqual(detail, "Không tìm thấy tên trong tiêu đề.")

    def make_delete_deleter(self, confirmation_closes):
        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        row = FakeRow("Lan")
        dialog = FakeDialog()
        cancel_button = FakeButton(click_action=dialog.close)
        confirm_button = FakeButton(
            click_action=dialog.close if confirmation_closes else None
        )
        delete_item = FakeRow("Xóa hội thoại")
        deleter.refresh_window = Mock()
        deleter.window = Mock()
        deleter.find_conversation = Mock(return_value=(row, None))
        deleter.verify_stranger_header = Mock(
            return_value=(True, "verified")
        )
        deleter.find_visible_conversation = Mock(
            side_effect=[(row, None), (None, "not visible")]
        )
        deleter.find_context_delete_item = Mock(return_value=delete_item)
        deleter.get_confirmation_dialog = Mock(return_value=dialog)
        deleter.get_dialog_buttons = Mock(
            return_value=(cancel_button, confirm_button)
        )
        return deleter, dialog, cancel_button, confirm_button

    def test_confirm_clicks_exact_labeled_control_when_not_exposed_as_button(self):
        deleter, _, _, confirm_control = self.make_delete_deleter(True)
        confirm_control.element_info.control_type = "Text"

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, _ = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "PROCESSED")
        confirm_control.click_input.assert_called_once()
        confirm_control.invoke.assert_not_called()

    def test_custom_confirm_control_failure_closes_dialog_without_success(self):
        deleter, dialog, cancel_button, confirm_control = (
            self.make_delete_deleter(False)
        )
        confirm_control.element_info.control_type = "Text"

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, detail = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "ERROR")
        self.assertIn("không đóng hộp thoại", detail)
        self.assertFalse(dialog.is_visible())
        confirm_control.click_input.assert_called_once()
        cancel_button.invoke.assert_called_once()

    def test_waits_for_embedded_dialog_to_disappear_without_closing_zalo(self):
        deleter, dialog, _, confirm_button = self.make_delete_deleter(True)
        confirm_button.click_action = lambda: setattr(
            dialog,
            "confirmation_message",
            False
        )

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, _ = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "PROCESSED")
        self.assertTrue(dialog.is_visible())
        dialog.close.assert_not_called()

    def test_never_closes_zalo_window_when_cancel_control_is_missing(self):
        deleter, dialog, _, _ = self.make_delete_deleter(False)
        deleter.get_dialog_buttons.return_value = (None, None)

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            closed = deleter.close_confirmation_safely(dialog)

        self.assertFalse(closed)
        self.assertTrue(dialog.is_visible())
        dialog.close.assert_not_called()

    def wait_once(self, timeout, interval, function, value=True, op=None):
        result = function()
        is_complete = op(result, value) if op else result == value
        if is_complete:
            return result

        error = UIATimeoutError("timed out")
        error.function_value = result
        raise error

    def test_confirm_invokes_exact_button_and_waits_for_dialog_close(self):
        deleter, _, _, confirm_button = self.make_delete_deleter(True)

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, _ = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "PROCESSED")
        confirm_button.invoke.assert_called_once()
        confirm_button.click_input.assert_not_called()

    def test_failed_confirm_closes_dialog_without_reporting_success(self):
        deleter, dialog, cancel_button, confirm_button = (
            self.make_delete_deleter(False)
        )

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, detail = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "ERROR")
        self.assertIn("không đóng hộp thoại", detail)
        self.assertFalse(dialog.is_visible())
        cancel_button.invoke.assert_called_once()
        confirm_button.invoke.assert_called_once()

    def test_batch_is_fatal_if_confirm_dialog_cannot_be_closed(self):
        deleter, dialog, cancel_button, confirm_button = (
            self.make_delete_deleter(False)
        )
        cancel_button.click_action = None

        with patch(
            "safe_deleter.wait_until",
            side_effect=self.wait_once
        ):
            status, detail = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "FATAL")
        self.assertIn("Không thể đóng hộp thoại", detail)
        self.assertTrue(dialog.is_visible())
        cancel_button.invoke.assert_called_once()
        confirm_button.invoke.assert_called_once()

    def test_visible_bounds_clips_to_parent_viewport_when_grid_is_scrolled(self):
        class Rect:
            def __init__(self, left, top, right, bottom):
                self.left = left
                self.top = top
                self.right = right
                self.bottom = bottom

            def height(self):
                return self.bottom - self.top

        hidden_row = Mock()
        hidden_row.element_info = SimpleNamespace(control_type="Group")
        hidden_row.rectangle.return_value = Rect(631, 51, 1042, 139)
        visible_row = Mock()
        visible_row.element_info = SimpleNamespace(control_type="Group")
        visible_row.rectangle.return_value = Rect(631, 246, 1042, 334)
        text_hidden = FakeText("HiddenRow")
        text_visible = FakeText("VisibleRow")
        hidden_row.descendants.return_value = [text_hidden]
        visible_row.descendants.return_value = [text_visible]

        parent = Mock()
        parent.rectangle.return_value = Rect(621, 194, 1052, 1119)

        grid = Mock()
        grid.rectangle.return_value = Rect(621, -6681, 1052, 3849)
        grid.parent.return_value = parent
        grid.children.return_value = [hidden_row, visible_row]

        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.window = Mock()
        deleter.window.rectangle.return_value = Rect(525, 34, 2054, 1128)

        items = deleter.get_visible_conversations(grid)

        self.assertEqual([item["name"] for item in items], ["VisibleRow"])

    def test_verify_header_handles_nbsp_and_nfd_accents(self):
        class Rect:
            def __init__(self, left, top, right, bottom):
                self.left = left
                self.top = top
                self.right = right
                self.bottom = bottom

            def width(self):
                return self.right - self.left

            def height(self):
                return self.bottom - self.top

        name_ctrl = Mock()
        name_ctrl.window_text.return_value = "Pha\u0301t\xa0Sang\xa0Trọng"
        name_ctrl.rectangle.return_value = Rect(1147, 87, 1320, 118)

        stranger_ctrl = Mock()
        stranger_ctrl.window_text.return_value = "NGƯỜI LẠ"
        stranger_ctrl.rectangle.return_value = Rect(1153, 125, 1214, 142)

        header = Mock()
        header.descendants.return_value = [name_ctrl, stranger_ctrl]

        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.window = Mock()

        with patch("safe_deleter.find_by_automation_id", return_value=header):
            ok, reason = deleter.verify_stranger_header("Phát Sang Trọng")

        self.assertTrue(ok, reason)

    def test_verify_header_rejects_distant_horizontal_match(self):
        class Rect:
            def __init__(self, left, top, right, bottom):
                self.left = left
                self.top = top
                self.right = right
                self.bottom = bottom

            def width(self):
                return self.right - self.left

            def height(self):
                return self.bottom - self.top

        name_ctrl = Mock()
        name_ctrl.window_text.return_value = "Long"
        name_ctrl.rectangle.return_value = Rect(1675, 125, 1713, 147)

        stranger_ctrl = Mock()
        stranger_ctrl.window_text.return_value = "NGƯỜI LẠ"
        stranger_ctrl.rectangle.return_value = Rect(1153, 125, 1214, 142)

        header = Mock()
        header.descendants.return_value = [name_ctrl, stranger_ctrl]

        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)
        deleter.window = Mock()

        with patch("safe_deleter.find_by_automation_id", return_value=header):
            ok, _ = deleter.verify_stranger_header("Long")

        self.assertFalse(ok)

    def test_detached_dialog_com_error_counts_as_closed(self):
        dialog = Mock()
        dialog.is_visible.side_effect = COMError(-2147220991, "detached", (None,) * 5)

        deleter = SafeZaloDeleter.__new__(SafeZaloDeleter)

        self.assertFalse(deleter.is_confirmation_dialog_open(dialog))

    def test_confirm_falls_back_to_click_input_when_invoke_is_noop(self):
        deleter, dialog, _, confirm_button = self.make_delete_deleter(False)
        confirm_button.invoke = Mock()
        confirm_button.click_input = Mock(side_effect=dialog.close)

        with patch("safe_deleter.wait_until", side_effect=self.wait_once):
            status, _ = deleter.delete_one("Lan", lambda _name: True)

        self.assertEqual(status, "PROCESSED")
        confirm_button.invoke.assert_called_once()
        confirm_button.click_input.assert_called_once()

    def test_scroll_into_view_com_error_falls_back_to_scroll_search(self):
        row = FakeRow("Lan")
        row.scroll_pattern.ScrollIntoView.side_effect = COMError(
            -2147220991,
            "cannot scroll",
            (None,) * 5
        )
        grid = FakeGrid(item=row)
        deleter = self.make_deleter(grid, [(None, "not visible"), (None, "not visible")])
        deleter.scroll_find_conversation = Mock(return_value=(row, None))

        control, error = deleter.find_conversation("Lan")

        self.assertIs(control, row)
        self.assertIsNone(error)
        deleter.scroll_find_conversation.assert_called_once_with("Lan", grid)


if __name__ == "__main__":
    unittest.main()
