import sys
import unittest

if sys.platform == "win32":
    from game_pane import GamePane
    from threading import Event, Lock
    from unittest.mock import Mock


@unittest.skipUnless(sys.platform == "win32", "Windows embedded game window")
class GamePaneTests(unittest.TestCase):
    def pane(self, mode):
        pane = GamePane.__new__(GamePane)
        pane._input_lock = Lock()
        pane._input_changed = Event()
        pane._mode = mode
        pane._place = Mock()
        return pane

    def test_inspector_mode_keeps_the_game_visible_on_resize(self):
        pane = self.pane("inspector")
        bounds = [0.2, 0.1, 0.8, 0.9]
        self.assertEqual(pane.update(bounds, True, move=True), "inspector")
        pane._place.assert_called_once_with(bounds, True)
        self.assertEqual(pane.update(bounds, True, move=False, input_action="toggle"), "game")
        self.assertTrue(pane._input_changed.is_set())

    def test_emergency_release_stays_hidden_on_resize(self):
        pane = self.pane("hidden")
        bounds = [0.2, 0.1, 0.8, 0.9]
        self.assertEqual(pane.update(bounds, True, move=True), "hidden")
        pane._place.assert_called_once_with(bounds, False)
