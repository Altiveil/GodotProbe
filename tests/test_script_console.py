import unittest
from script_console import instrument_body


class ScriptConsoleTests(unittest.TestCase):
    def test_capture_prints_preserves_members_literals_and_nested_arguments(self):
        result = instrument_body('print("print(x)", target.get("x"), [1, 2])\ntarget.print("keep") # print(3)')
        self.assertIn('__ge_print(["print(x)", target.get("x"), [1, 2]])', result)
        self.assertIn('target.print("keep") # print(3)', result)

    def test_strings_comments_and_multiline_returns(self):
        source = 'var text = "return await func" # return\nreturn (\n    [1, 2] # inside\n) # end'
        result = instrument_body(source)
        self.assertIn('"return await func" # return', result)
        self.assertIn('return __ge_finish( (\n    [1, 2] # inside\n) )# end', result)

    def test_branch_returns_and_empty_return(self):
        self.assertEqual(instrument_body('if true:\n    return 6\nreturn'), 'if true:\n    return __ge_finish( 6)\nreturn __ge_finish(null)')
        self.assertEqual(instrument_body('return;'), 'return __ge_finish(null);')

    def test_unsupported_async_and_local_functions(self):
        for source in ['await target.ready', 'var callback = func(): return 2', 'var __ge_completed = true']:
            with self.assertRaises(ValueError):
                instrument_body(source)
