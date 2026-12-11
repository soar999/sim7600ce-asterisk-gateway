#!/usr/bin/env python3
"""Offline generation checks against exported V716 functions; no real Docker calls."""
import ast, re, subprocess, unittest
from pathlib import Path
from unittest.mock import patch
SOURCE = Path(__file__).resolve().parents[1] / 'stk/sim7600-stk-v716.py'

class StkTests(unittest.TestCase):
    def setUp(self):
        self.ns={'subprocess':subprocess,'re':re,'SIM':'sim7600ce-asterisk'}
        exec(compile(ast.Module(body=[n for n in ast.parse(SOURCE.read_text()).body if isinstance(n, ast.FunctionDef) and n.name in ("container_generation", "require_generation")], type_ignores=[]), str(SOURCE), "exec"), self.ns)
    def test_unchanged(self):
        with patch('subprocess.check_output',return_value='a'*64+'|start1|123|true'):
            g=self.ns['container_generation'](); self.ns['require_generation'](g)
    def test_restart_same_id(self):
        with patch('subprocess.check_output',side_effect=['a'*64+'|start1|123|true','a'*64+'|start2|456|true']):
            g=self.ns['container_generation'](); self.assertRaisesRegex(RuntimeError,'GENERATION_CHANGED',self.ns['require_generation'],g)
    def test_recreated(self):
        with patch('subprocess.check_output',side_effect=['a'*64+'|start1|123|true','b'*64+'|start1|123|true']):
            g=self.ns['container_generation'](); self.assertRaisesRegex(RuntimeError,'GENERATION_CHANGED',self.ns['require_generation'],g)
    def test_stopped(self):
        with patch('subprocess.check_output',return_value='a'*64+'|start1|0|false'):
            self.assertRaisesRegex(RuntimeError,'NOT_READY',self.ns['container_generation'])
    def test_inspect_failure(self):
        with patch('subprocess.check_output',side_effect=subprocess.TimeoutExpired('docker',5)):
            self.assertRaises(subprocess.TimeoutExpired,self.ns['container_generation'])

if __name__ == "__main__": unittest.main(verbosity=2)
