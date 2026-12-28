import unittest

from App.theme import (
    DARK,
    DEFAULT_THEME,
    LIGHT,
    PALETTES,
    STYLESHEET_PATH,
    TOKEN_PATTERN,
    load_stylesheet,
    toggle_label,
)


class ThemeStylesheetTests(unittest.TestCase):
    def test_every_token_is_filled_in_both_themes(self):
        tokens = set(TOKEN_PATTERN.findall(STYLESHEET_PATH.read_text(encoding="utf-8")))
        self.assertTrue(tokens)
        self.assertEqual(tokens, set(LIGHT))
        self.assertEqual(tokens, set(DARK))
        for theme in PALETTES:
            css = load_stylesheet(theme)
            self.assertNotIn("{{", css)
            self.assertIn(PALETTES[theme]["bg"], css)

    def test_themes_look_different(self):
        self.assertNotEqual(load_stylesheet("light"), load_stylesheet("dark"))
        self.assertNotEqual(LIGHT["bg"], DARK["bg"])
        self.assertNotEqual(LIGHT["surface"], DARK["surface"])

    def test_unknown_theme_falls_back_to_light(self):
        self.assertEqual(load_stylesheet("neon"), load_stylesheet(DEFAULT_THEME))
        self.assertEqual(load_stylesheet(), load_stylesheet("light"))

    def test_toggle_label(self):
        self.assertEqual(toggle_label("light"), "Dark mode")
        self.assertEqual(toggle_label("dark"), "Light mode")


if __name__ == "__main__":
    unittest.main()
